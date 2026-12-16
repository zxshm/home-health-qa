const app = getApp();

const PRESET_TYPES = [
  { id: 'heartRate', name: '心率', unit: 'bpm', icon: '❤️', color: '#ef4444' },
  { id: 'systolicBP', name: '收缩压', unit: 'mmHg', icon: '🩸', color: '#f97316' },
  { id: 'diastolicBP', name: '舒张压', unit: 'mmHg', icon: '🩸', color: '#eab308' },
  { id: 'bloodSugar', name: '血糖', unit: 'mmol/L', icon: '🧪', color: '#8b5cf6' },
  { id: 'sleepDuration', name: '睡眠时长', unit: '小时', icon: '😴', color: '#3b82f6' }
];

Page({
  data: {
    activeTab: 'data',
    showMenu: false,
    showCustomTypeModal: false,
    genderOptions: ['男', '女'],
    iconOptions: ['🩸', '🫀', '💪', '🩺', '📊', '⚖️', '💓', '🧪', '🔥'],

    presetTypes: PRESET_TYPES,

    healthData: {
      basic: {
        age: '',
        genderIndex: -1,
        height: '',
        weight: ''
      },
      customTypes: []
    },

    todayData: {},
    healthHistory: [],

    allChartsData: [],
    selectedChart: null,

    healthReport: null,
    reportDate: '',
    reportHistory: [],
    isGenerating: false,

    chatMessages: [],
    chatInput: '',
    canSend: false,
    isThinking: false,
    lastMsgId: '',
    chatInitialized: false,

    newCustomType: {
      name: '',
      unit: '',
      icon: '🩸'
    }
  },

  onLoad() {
    this.loadData();
    this.updateAllChartsData();
  },

  loadData() {
    try {
      let healthData = wx.getStorageSync('healthData');
      let healthHistory = wx.getStorageSync('healthHistory');
      let reportHistory = wx.getStorageSync('healthReportHistory');

      if (!healthData || typeof healthData !== 'object') {
        healthData = {
          basic: {
            age: '',
            genderIndex: -1,
            height: '',
            weight: ''
          },
          customTypes: []
        };
      }

      if (!Array.isArray(healthHistory)) {
        healthHistory = [];
      }

      if (!Array.isArray(reportHistory)) {
        reportHistory = [];
      }

      this.setData({ healthData, healthHistory, reportHistory });

      const today = this.formatDate(new Date());
      const todayRecord = healthHistory.find(r => r.date === today);
      if (todayRecord) {
        const todayData = {};
        if (todayRecord.values && Array.isArray(todayRecord.values)) {
          todayRecord.values.forEach(v => {
            todayData[v.type] = v.value;
          });
        }
        this.setData({ todayData });
      }
    } catch (e) {
      console.error('加载数据失败');
    }
  },

  saveToStorage() {
    try {
      wx.setStorageSync('healthData', this.data.healthData);
      wx.setStorageSync('healthHistory', this.data.healthHistory);
      wx.setStorageSync('healthReportHistory', this.data.reportHistory);
    } catch (e) {
      console.error('保存数据失败');
    }
  },

  checkWeightData() {
    const { healthHistory, healthData } = this.data;
    const hasWeight = healthData.basic.weight;
    let hasHistoryWeight = false;
    if (healthHistory.length > 0) {
      hasHistoryWeight = healthHistory.some(r => r.values && r.values.some(v => v.type === 'weight'));
    }
  },

  updateAllChartsData() {
    const { healthHistory, healthData, presetTypes } = this.data;
    const allChartsData = [];

    const allTypes = [];

    if (healthData.basic.weight) {
      allTypes.push({ id: 'weight', name: '体重', unit: 'kg', icon: '⚖️', color: '#10b981' });
    }

    presetTypes.forEach(t => {
      const hasData = healthHistory.some(r => r.values && r.values.some(v => v.type === t.id));
      if (hasData) {
        allTypes.push(t);
      }
    });

    if (healthData.customTypes && healthData.customTypes.length > 0) {
      healthData.customTypes.forEach(t => {
        const hasData = healthHistory.some(r => r.values && r.values.some(v => v.type === t.id));
        if (hasData) {
          allTypes.push({ ...t, color: '#8b5cf6' });
        }
      });
    }

    allTypes.forEach(type => {
      const values = [];
      if (healthHistory.length > 0) {
        const sortedHistory = [...healthHistory].reverse();
        sortedHistory.forEach(record => {
          if (record.values && Array.isArray(record.values)) {
            const value = record.values.find(v => v.type === type.id);
            if (value) {
              values.push({
                date: record.date,
                shortDate: record.date.slice(5),
                value: parseFloat(value.value)
              });
            }
          }
        });
      }

      if (values.length >= 2) {
        const max = Math.max(...values.map(v => v.value));
        const min = Math.min(...values.map(v => v.value));
        const avg = (values.reduce((sum, v) => sum + v.value, 0) / values.length).toFixed(1);

        const chartData = values.map(v => ({
          ...v,
          percent: ((v.value - min) / (max - min || 1)) * 80 + 20
        }));

        allChartsData.push({
          id: type.id,
          name: type.name,
          unit: type.unit,
          icon: type.icon || '📊',
          color: type.color || '#4f46e5',
          data: chartData,
          stats: { max, min, avg }
        });
      }
    });

    this.setData({
      allChartsData,
      selectedChart: allChartsData.length > 0 ? allChartsData[0].id : null
    });
  },

  switchTab(e) {
    const tab = e.currentTarget.dataset.tab;
    this.setData({ activeTab: tab });

    if (tab === 'chart') {
      this.updateAllChartsData();
    }

    if (tab === 'chat' && !this.data.chatInitialized) {
      this.initChatWithWelcome();
    }
  },

  selectChart(e) {
    const id = e.currentTarget.dataset.id;
    this.setData({ selectedChart: id });
  },

  updateBasicInfo(e) {
    const field = e.currentTarget.dataset.field;
    const value = e.detail.value;
    const key = `healthData.basic.${field}`;
    this.setData({ [key]: value });
    this.saveToStorage();
  },

  updateGender(e) {
    const index = e.detail.value;
    this.setData({ 'healthData.basic.genderIndex': parseInt(index) });
    this.saveToStorage();
  },

  showCustomDataType() {
    this.setData({
      showCustomTypeModal: true,
      newCustomType: {
        name: '',
        unit: '',
        icon: '🩸'
      }
    });
  },

  hideCustomTypeModal() {
    this.setData({ showCustomTypeModal: false });
  },

  updateNewCustomType(e) {
    const field = e.currentTarget.dataset.field;
    const value = e.detail.value;
    const key = `newCustomType.${field}`;
    this.setData({ [key]: value });
  },

  selectIcon(e) {
    const icon = e.currentTarget.dataset.icon;
    this.setData({ 'newCustomType.icon': icon });
  },

  addCustomType() {
    const { newCustomType, healthData } = this.data;

    if (!newCustomType.name.trim()) {
      wx.showToast({ title: '请输入数据名称', icon: 'none' });
      return;
    }

    if (!newCustomType.unit.trim()) {
      wx.showToast({ title: '请输入单位', icon: 'none' });
      return;
    }

    const newType = {
      id: Date.now().toString(),
      name: newCustomType.name,
      unit: newCustomType.unit,
      icon: newCustomType.icon
    };

    this.setData({
      'healthData.customTypes': [...healthData.customTypes, newType],
      showCustomTypeModal: false
    });

    this.saveToStorage();
    wx.showToast({ title: '添加成功', icon: 'success' });
  },

  deleteCustomType(e) {
    const id = e.currentTarget.dataset.id;
    const types = this.data.healthData.customTypes.filter(t => t.id !== id);
    this.setData({ 'healthData.customTypes': types });
    this.saveToStorage();
  },

  updateTodayData(e) {
    const type = e.currentTarget.dataset.type;
    const value = e.detail.value;
    const key = `todayData.${type}`;
    this.setData({ [key]: value });
  },

  saveTodayData() {
    const { todayData, healthData, healthHistory, presetTypes } = this.data;
    const today = this.formatDate(new Date());

    const values = [];

    if (healthData.basic.weight) {
      const weight = todayData.weight || healthData.basic.weight;
      values.push({
        type: 'weight',
        name: '体重',
        value: weight,
        unit: 'kg'
      });
    }

    presetTypes.forEach(type => {
      const value = todayData[type.id];
      if (value) {
        values.push({
          type: type.id,
          name: type.name,
          value: value,
          unit: type.unit
        });
      }
    });

    healthData.customTypes.forEach(type => {
      const value = todayData[type.id];
      if (value) {
        values.push({
          type: type.id,
          name: type.name,
          value: value,
          unit: type.unit
        });
      }
    });

    if (values.length === 0) {
      wx.showToast({ title: '请输入至少一项数据', icon: 'none' });
      return;
    }

    const existingIndex = healthHistory.findIndex(r => r.date === today);
    const record = { date: today, values };

    let newHistory;
    if (existingIndex >= 0) {
      newHistory = [...healthHistory];
      newHistory[existingIndex] = record;
    } else {
      newHistory = [record, ...healthHistory];
    }

    this.setData({ healthHistory: newHistory });
    this.saveToStorage();
    this.updateAllChartsData();

    wx.showToast({ title: '保存成功', icon: 'success' });
  },

  generateReport() {
    const { healthData, healthHistory, isGenerating } = this.data;
    if (isGenerating) return;

    if (!healthData.basic.age || healthData.basic.genderIndex < 0) {
      wx.showToast({ title: '请先完善基础信息', icon: 'none' });
      return;
    }

    this.setData({ isGenerating: true });

    const systemInfo = `你是一个专业的健康管理助手。请根据以下用户数据生成一份结构化的健康分析报告。

用户基本信息：
- 年龄：${healthData.basic.age}岁
- 性别：${this.data.genderOptions[healthData.basic.genderIndex]}
- 身高：${healthData.basic.height || '未填写'}cm
- 体重：${healthData.basic.weight || '未填写'}kg
${healthData.basic.height && healthData.basic.weight ? `- BMI：${(parseFloat(healthData.basic.weight) / Math.pow(parseFloat(healthData.basic.height) / 100, 2)).toFixed(1)}` : ''}

历史数据记录：${healthHistory.length}条
${healthHistory.slice(0, 5).map(r => `${r.date}: ${r.values.map(v => `${v.name}=${v.value}${v.unit}`).join(', ')}`).join('\n')}

请以JSON格式返回报告，包含以下字段：
- basicAnalysis: 基本信息分析（50-100字）
- trendAnalysis: 健康趋势分析（80-150字）
- advice: 健康建议（100-200字）
- warnings: 注意事项（50-100字）`;

    wx.request({
      url: app.globalData.baseUrl + '/api/chat',
      method: 'POST',
      header: {
        'Content-Type': 'application/json'
      },
      data: {
        message: systemInfo + '\n\n请生成健康分析报告',
        mode: 'health'
      },
      success: (res) => {
        try {
          let report;
          const content = res.data.response;

          if (!content) {
            report = {
              basicAnalysis: '正在分析您的基本健康状况...',
              trendAnalysis: '正在评估您的健康趋势...',
              advice: '建议保持规律作息，健康饮食，适量运动。',
              warnings: '请关注身体异常变化，必要时就医。'
            };
          } else {
            const jsonMatch = content.match(/\{[\s\S]*\}/);
            if (jsonMatch) {
              try {
                report = JSON.parse(jsonMatch[0]);
              } catch {
                report = {
                  basicAnalysis: content.slice(0, 100),
                  trendAnalysis: content.slice(0, 150),
                  advice: content,
                  warnings: '请咨询医生获得专业建议。'
                };
              }
            } else {
              report = {
                basicAnalysis: content.slice(0, 100),
                trendAnalysis: content.slice(0, 150),
                advice: content,
                warnings: '请咨询医生获得专业建议。'
              };
            }
          }

          const reportDate = this.formatDate(new Date());
          const newHistoryItem = {
            date: reportDate,
            preview: report.basicAnalysis ? report.basicAnalysis.slice(0, 30) + '...' : '健康报告',
            ...report
          };

          // 切换到AI咨询标签页
          const welcomeMsgId = Date.now().toString();
          const welcomeContent = `健康报告已生成！\n\n📋 ${report.basicAnalysis || '报告内容'}\n\n如果您有任何健康相关问题，欢迎继续咨询我。`;
          const welcomeMessage = {
            id: welcomeMsgId,
            role: 'assistant',
            content: welcomeContent,
            formatted: this.formatMessageForDisplay(welcomeContent)
          };

          this.setData({
            healthReport: report,
            reportDate,
            reportHistory: [newHistoryItem, ...this.data.reportHistory],
            isGenerating: false,
            activeTab: 'chat',
            chatMessages: [welcomeMessage],
            lastMsgId: 'msg-' + welcomeMsgId
          });

          this.saveToStorage();
          wx.showToast({ title: '报告生成成功', icon: 'success' });
        } catch (e) {
          console.error('解析报告失败');
          this.setData({ isGenerating: false });
          wx.showToast({ title: '生成失败，请重试', icon: 'none' });
        }
      },
      fail: (err) => {
        console.error('生成报告失败');
        this.setData({ isGenerating: false });
        wx.showToast({ title: '网络错误，请重试', icon: 'none' });
      }
    });
  },

  loadHistoryReport(e) {
    const report = e.currentTarget.dataset.report;
    this.setData({
      healthReport: report,
      reportDate: report.date
    });
  },

  switchToChat() {
    this.setData({ activeTab: 'chat' });
    if (!this.data.chatInitialized) {
      this.initChatWithWelcome();
    }
  },

  switchToData() {
    this.setData({ activeTab: 'data' });
  },

  initChatWithWelcome() {
    const welcomeMsgId = Date.now().toString();
    const welcomeContent = '您好！我是您的健康管理AI助手。\n\n我可以帮助您：\n\n1. 📊 **分析健康数据** — 基于您记录的身体指标提供专业分析\n2. 💡 **给出健康建议** — 根据您的健康状况提供个性化建议\n3. ❓ **解答健康疑问** — 回答关于饮食、运动、作息等方面的问题\n\n请告诉我您想了解什么，或者直接开始记录健康数据吧！';
    const welcomeMessage = {
      id: welcomeMsgId,
      role: 'assistant',
      content: welcomeContent,
      formatted: this.formatMessageForDisplay(welcomeContent)
    };

    this.setData({
      chatMessages: [welcomeMessage],
      lastMsgId: 'msg-' + welcomeMsgId,
      chatInitialized: true
    });
  },

  onChatInput(e) {
    const value = e.detail.value;
    this.setData({
      chatInput: value,
      canSend: value.trim().length > 0
    });
  },

  sendChatMessage() {
    const { chatInput, chatMessages, isThinking, canSend, healthData, healthHistory } = this.data;
    const input = chatInput.trim();

    if (!canSend || isThinking) return;

    const userMsgId = Date.now().toString();
    const userMessage = {
      id: userMsgId,
      role: 'user',
      content: input
    };

    const newMessages = [...chatMessages, userMessage];
    this.setData({
      chatMessages: newMessages,
      chatInput: '',
      canSend: false,
      isThinking: true,
      lastMsgId: 'msg-' + userMsgId
    });


    const context = `用户健康数据：
年龄：${healthData.basic.age || '未填写'}
性别：${healthData.basic.genderIndex >= 0 ? this.data.genderOptions[healthData.basic.genderIndex] : '未填写'}
身高：${healthData.basic.height || '未填写'}cm
体重：${healthData.basic.weight || '未填写'}kg
历史记录：${healthHistory.length}条

请回答用户的健康相关问题。`;

    wx.request({
      url: app.globalData.baseUrl + '/api/chat',
      method: 'POST',
      header: {
        'Content-Type': 'application/json'
      },
      data: {
        message: context + '\n\n用户问题：' + input,
        mode: 'health'
      },
      success: (res) => {
        const assistantMsgId = (Date.now() + 1).toString();
        const responseContent = res.data && res.data.response ? res.data.response : '抱歉，我现在无法回答，请稍后再试。';
        const assistantMessage = {
          id: assistantMsgId,
          role: 'assistant',
          content: responseContent,
          formatted: this.formatMessageForDisplay(responseContent)
        };

        this.setData({
          chatMessages: [...newMessages, assistantMessage],
          isThinking: false,
          lastMsgId: 'msg-' + assistantMsgId
        });
      },
      fail: (err) => {
        console.error('发送消息失败');
        const assistantMsgId = (Date.now() + 1).toString();
        const errorContent = '抱歉，网络连接失败，请稍后再试。错误：' + (err.errMsg || '未知错误');
        const assistantMessage = {
          id: assistantMsgId,
          role: 'assistant',
          content: errorContent,
          formatted: this.formatMessageForDisplay(errorContent)
        };

        this.setData({
          chatMessages: [...newMessages, assistantMessage],
          isThinking: false,
          lastMsgId: 'msg-' + assistantMsgId
        });
      }
    });
  },

  toggleMenu() {
    this.setData({ showMenu: true });
  },

  closeMenu() {
    this.setData({ showMenu: false });
  },

  switchToFunction(e) {
    const targetMode = e.currentTarget.dataset.mode;
    const modeConfig = app.globalData.modeConfigs[targetMode];

    this.closeMenu();

    if (targetMode === 'health') {
      return;
    }

    if (targetMode === 'medicine') {
      wx.reLaunch({
        url: '/pages/medication/medication'
      });
      return;
    }

    wx.reLaunch({
      url: `/pages/chat/chat?mode=${targetMode}&name=${encodeURIComponent(modeConfig.name)}`
    });
  },

  goToHome() {
    wx.reLaunch({ url: '/pages/index/index' });
  },

  formatDate(date) {
    const d = new Date(date);
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  },

  parseMarkdown(text) {
    if (!text) return [];

    const blocks = [];
    const lines = text.split('\n');

    let currentText = '';
    let inCodeBlock = false;
    let codeContent = '';

    for (let i = 0; i < lines.length; i++) {
      let line = lines[i];

      if (line.trim().startsWith('```')) {
        if (inCodeBlock) {
          if (codeContent.trim()) {
            blocks.push({ type: 'code', content: codeContent.trim() });
          }
          codeContent = '';
          inCodeBlock = false;
        } else {
          if (currentText.trim()) {
            blocks.push({ type: 'text', content: currentText.trim() });
            currentText = '';
          }
          inCodeBlock = true;
        }
        continue;
      }

      if (inCodeBlock) {
        codeContent += line + '\n';
        continue;
      }

      const headingMatch = line.match(/^(#{1,3})\s+(.*)$/);
      if (headingMatch) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        const level = headingMatch[1].length;
        let content = headingMatch[2].trim();
        content = content.replace(/\*\*([^*]+?)\*\*/g, '$1');
        content = content.replace(/__([^_]+?)__/g, '$1');
        content = content.replace(/\*([^*]+?)\*/g, '$1');
        content = content.replace(/_([^_]+?)_/g, '$1');
        content = content.replace(/`([^`]+?)`/g, '$1');
        blocks.push({ type: 'heading', level: level, content: content });
        continue;
      }

      const quoteMatch = line.match(/^>\s*(.*)$/);
      if (quoteMatch) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        const content = quoteMatch[1].trim();
        blocks.push({ type: 'quote', content: content });
        continue;
      }

      const listMatch = line.match(/^\s*([\*\-\+])\s+(.*)$/);
      const numListMatch = line.match(/^\s*(\d+)\.\s+(.*)$/);
      if (listMatch || numListMatch) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        const content = listMatch ? listMatch[2] : numListMatch[2];
        const marker = listMatch ? '•' : (numListMatch[1] + '.');
        blocks.push({ type: 'list', content: content.trim(), marker: marker });
        continue;
      }

      if (!line.trim()) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        continue;
      }

      if (currentText) {
        currentText += '\n' + line;
      } else {
        currentText = line;
      }
    }

    if (currentText.trim()) {
      blocks.push({ type: 'text', content: currentText.trim() });
    }
    if (inCodeBlock && codeContent.trim()) {
      blocks.push({ type: 'code', content: codeContent.trim() });
    }

    const processedBlocks = [];
    blocks.forEach(block => {
      if (block.type === 'text' || block.type === 'list' || block.type === 'quote') {
        let content = block.content;
        let parts = [];
        let markers = [];

        const boldRegex = /\*\*([^*]+?)\*\*/g;
        let match;
        while ((match = boldRegex.exec(content)) !== null) {
          markers.push({
            start: match.index,
            end: match.index + match[0].length,
            type: 'strong',
            content: match[1]
          });
        }

        const emRegex = /\*([^*]+?)\*/g;
        while ((match = emRegex.exec(content)) !== null) {
          let insideBold = false;
          for (let m of markers) {
            if (match.index >= m.start && match.index + match[0].length <= m.end) {
              insideBold = true;
              break;
            }
          }
          if (!insideBold) {
            markers.push({
              start: match.index,
              end: match.index + match[0].length,
              type: 'em',
              content: match[1]
            });
          }
        }

        const codeRegex = /`([^`]+?)`/g;
        while ((match = codeRegex.exec(content)) !== null) {
          let insideOther = false;
          for (let m of markers) {
            if (match.index >= m.start && match.index + match[0].length <= m.end) {
              insideOther = true;
              break;
            }
          }
          if (!insideOther) {
            markers.push({
              start: match.index,
              end: match.index + match[0].length,
              type: 'code',
              content: match[1]
            });
          }
        }

        markers.sort((a, b) => a.start - b.start);

        let lastIndex = 0;
        for (let m of markers) {
          if (m.start > lastIndex) {
            parts.push({ type: 'text', content: content.substring(lastIndex, m.start) });
          }
          parts.push({ type: m.type, content: m.content });
          lastIndex = m.end;
        }

        if (lastIndex < content.length) {
          parts.push({ type: 'text', content: content.substring(lastIndex) });
        }

        if (parts.length > 0) {
          processedBlocks.push({ ...block, parts: parts });
        } else {
          processedBlocks.push(block);
        }
      } else {
        processedBlocks.push(block);
      }
    });

    return processedBlocks;
  },

  formatMessageForDisplay(content) {
    if (!content) return [];
    return this.parseMarkdown(content);
  }
});
