const app = getApp();
const api = require('../../utils/api.js');

Page({
  data: {
    mode: 'triage',
    modeConfig: {},
    formConfig: {},
    chatStarted: false,
    isLoading: false,
    inputText: '',
    messages: [],
    scrollToView: '',
    sessionId: null,
    formData: {},
    selectedTags: {},
    reportType: 'lab',
    reportImage: '',
    showMenu: false,
    ocrLoading: false,
    medicineFunction: 'query',
    showMedicationPlan: false,
    medicationPlans: [],
    newPlan: {
      name: '',
      dose: '',
      cycle: '',
      times: ['早餐后']
    }
  },

  onShow() {
    if (this.version !== app.globalData.sessionVersion) {
      this.version = app.globalData.sessionVersion;
      this.setData({ chatStarted: false, sessionId: null, messages: [], formData: {}, selectedTags: {},
        inputText: '', matches: [], reportImage: '', formConfig: this.getFormConfig(this.data.mode) });
    }
  },

  onLoad(options) {
    this.version = app.globalData.sessionVersion;
    const mode = options.mode || 'triage';
    const modeConfig = app.globalData.modeConfigs[mode];
    const formConfig = this.getFormConfig(mode);

    this.setData({
      mode: mode,
      modeConfig: modeConfig,
      formConfig: formConfig,
      sessionId: app.getSessionId(mode)
    });

    wx.setNavigationBarTitle({
      title: modeConfig.name
    });

    if (mode === 'agent' && app.globalData.pendingComparison) {
      this.setData({ 'formData.question': app.globalData.pendingComparison, sessionId: null,
        'formConfig.subtitle': '仅已预填选定的记录，点击开始任务才会提交到模型。' });
      app.globalData.pendingComparison = '';
    } else if (this.data.sessionId) this.loadHistory();
  },

  getFormConfig(mode) {
    const configs = {
      agent: {
          title: '✦ 健康智能体',
          subtitle: '根据问题选择工具，完成后显示工具记录。请使用虚构数据，回答仅供科普。',
          fields: [{
              label: '你想完成什么任务？',
              type: 'textarea', id: 'question',
              placeholder: '可同时计算 BMI、对比指标或检索资料。生成提醒请写明当地时间 YYYY-MM-DD HH:MM。',
              quickTags: ['身高 180 cm，体重从 85 kg 变为 81 kg，算一下 BMI 和变化量。', '请查本地知识库，什么是睡眠节律？']
          }],
          submitText: '开始任务'
      },
      triage: {
        title: '🤒 智能预问诊',
        subtitle: '描述您的症状，AI将为您分析并提供建议',
        fields: [
          {
            label: '请描述您的症状',
            type: 'textarea',
            id: 'symptoms',
            placeholder: '例如：最近三天持续头痛，伴有轻度发热，体温在37.5-38度之间...',
            quickTags: ['头痛', '发热', '咳嗽', '腹痛', '胸闷', '乏力', '恶心呕吐', '腹泻', '头晕', '失眠']
          },
          {
            label: '持续时间',
            type: 'select',
            id: 'duration',
            options: ['', '今天刚开始', '1-3天', '3-7天', '1周以上', '1个月以上']
          },
          {
            label: '既往病史（可选）',
            type: 'input',
            id: 'history',
            placeholder: '如高血压、糖尿病等'
          }
        ],
        submitText: '🔍 开始分析'
      },
      qa: {
        title: '📚 医学科普',
        subtitle: '了解医学知识，掌握健康之道',
        fields: [
          {
            label: '请输入您想了解的医学知识',
            type: 'textarea',
            id: 'question',
            placeholder: '例如：什么是高血压？如何预防糖尿病？',
            quickTags: ['什么是高血压？', '如何预防感冒？', '体检报告怎么看？', '糖尿病饮食注意什么？', '如何提高免疫力？']
          }
        ],
        submitText: '📚 查询'
      },
      report: {
        title: '📋 检查报告解读',
        subtitle: '上传或粘贴检查报告，AI将为您解读',
        fields: [
          {
            label: '选择报告类型',
            type: 'reportType',
            options: [
              { value: 'lab', label: '检验报告', icon: '🧪', desc: '血常规、尿常规、生化等' },
              { value: 'imaging', label: '影像报告', icon: '🩻', desc: 'CT、MRI、X光、B超等' }
            ]
          },
          {
            label: '上传报告图片（可选）',
            type: 'imageUpload',
            id: 'report-image',
            placeholder: '支持拍照或从相册选择，自动识别报告内容'
          },
          {
            label: '报告内容',
            type: 'textarea',
            id: 'lab-content',
            placeholder: '可手动粘贴报告内容，或上传图片自动识别',
            quickTags: ['血常规模板', '尿常规模板', '生化全套模板', '甲状腺功能模板'],
            showTemplates: true
          },
          {
            label: '影像检查类型',
            type: 'select',
            id: 'imaging-type',
            options: ['', 'CT', 'MRI', 'X光', 'B超', '其他'],
            style: 'display: none;'
          },
          {
            label: '影像描述',
            type: 'textarea',
            id: 'imaging-findings',
            placeholder: '描述影像中的异常发现...',
            style: 'display: none;'
          }
        ],
        submitText: '📖 解读报告'
      },
      medicine: {
        title: '💊 用药指导',
        subtitle: '药品查询、用药计划设置与提醒',
        fields: [
          {
            label: '药品名称',
            type: 'medicineSearch',
            id: 'medicine-name',
            placeholder: '输入药品名称或拍照识别'
          },
          {
            label: '选择功能',
            type: 'functionSelector',
            options: [
              { value: 'query', label: '药品查询', icon: '🔍', desc: '查看药品详细信息' },
              { value: 'plan', label: '用药计划', icon: '📅', desc: '设置提醒和计划' },
              { value: 'missed', label: '漏服建议', icon: '⚠️', desc: '获取漏服处理建议' }
            ]
          },
          {
            label: '您的问题（可选）',
            type: 'textarea',
            id: 'medicine-question',
            placeholder: '例如：这个药有什么副作用？能和感冒药一起吃吗？'
          }
        ],
        submitText: '💊 获取指导'
      },
      hospital: {
        title: '🏥 医院咨询',
        subtitle: '获取科室推荐和就医指引',
        fields: [
          {
            label: '您的症状或需求',
            type: 'textarea',
            id: 'hospital-symptoms',
            placeholder: '例如：持续性头痛3天，伴有轻度眩晕...',
            quickTags: ['头痛', '胸痛', '腹痛', '骨折', '孕检', '体检']
          },
          {
            label: '所在地区（可选）',
            type: 'input',
            id: 'hospital-location',
            placeholder: '如：北京市朝阳区'
          },
          {
            label: '紧急程度',
            type: 'select',
            id: 'hospital-urgent',
            options: ['', '普通', '较紧急', '紧急']
          }
        ],
        submitText: '🏥 获取就医指引'
      },
      health: {
        title: '📊 健康管理',
        subtitle: '生成个性化健康报告',
        fields: [
          {
            label: '基本信息',
            type: 'formRow',
            fields: [
              { label: '性别', type: 'select', id: 'health-gender', options: ['', '男', '女'] },
              { label: '年龄', type: 'input', id: 'health-age', placeholder: '岁' }
            ]
          },
          {
            label: '身高体重',
            type: 'formRow',
            fields: [
              { label: '身高(cm)', type: 'input', id: 'health-height', placeholder: '如：170' },
              { label: '体重(kg)', type: 'input', id: 'health-weight', placeholder: '如：65' }
            ]
          },
          {
            label: '生活习惯',
            type: 'textarea',
            id: 'health-lifestyle',
            placeholder: '描述您的生活习惯...',
            quickTags: ['不吸烟', '偶尔吸烟', '经常吸烟', '不饮酒', '偶尔饮酒', '经常饮酒', '规律运动', '久坐不动', '熬夜']
          },
          {
            label: '既往病史（可选）',
            type: 'input',
            id: 'health-history',
            placeholder: '如高血压、糖尿病等'
          }
        ],
        submitText: '📊 生成健康报告'
      }
    };
    return configs[mode] || configs.qa;
  },

  // 完全重写的markdown解析器 - 修复分段缩进问题
  parseMarkdown(text) {
    if (!text) return [];

    const blocks = [];
    const lines = text.split('\n');

    let currentText = '';
    let inCodeBlock = false;
    let codeContent = '';

    for (let i = 0; i < lines.length; i++) {
      let line = lines[i];

      // 处理代码块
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

      // 处理标题
      const headingMatch = line.match(/^(#{1,3})\s+(.*)$/);
      if (headingMatch) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        const level = headingMatch[1].length;
        // 清理标题中的markdown标记
        let content = headingMatch[2].trim();
        content = content.replace(/\*\*([^*]+?)\*\*/g, '$1'); // 移除**加粗**标记
        content = content.replace(/__([^_]+?)__/g, '$1'); // 移除__加粗__标记
        content = content.replace(/\*([^*]+?)\*/g, '$1'); // 移除*斜体*标记
        content = content.replace(/_([^_]+?)_/g, '$1'); // 移除_斜体_标记
        content = content.replace(/`([^`]+?)`/g, '$1'); // 移除代码标记
        blocks.push({ type: 'heading', level: level, content: content });
        continue;
      }

      // 处理引用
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

      // 处理列表 - 无序列表和有序列表
      const listMatch = line.match(/^\s*([\*\-\+])\s+(.*)$/);
      const numListMatch = line.match(/^\s*(\d+)\.\s+(.*)$/);
      if (listMatch || numListMatch) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }

        const content = listMatch ? listMatch[2] : numListMatch[2];
        // 无序列表使用圆点，有序列表使用数字
        const marker = listMatch ? '•' : (numListMatch[1] + '.');
        blocks.push({ type: 'list', content: content.trim(), marker: marker });
        continue;
      }

      // 处理空行 - 表示分段
      if (!line.trim()) {
        if (currentText.trim()) {
          blocks.push({ type: 'text', content: currentText.trim() });
          currentText = '';
        }
        continue;
      }

      // 正常内容 - 添加到当前文本段落
      if (currentText) {
        currentText += '\n' + line;
      } else {
        currentText = line;
      }
    }

    // 处理剩余的内容
    if (currentText.trim()) {
      blocks.push({ type: 'text', content: currentText.trim() });
    }
    if (inCodeBlock && codeContent.trim()) {
      blocks.push({ type: 'code', content: codeContent.trim() });
    }

    // 处理文本中的加粗、斜体标记
    const processedBlocks = [];
    blocks.forEach(block => {
      if (block.type === 'text' || block.type === 'list' || block.type === 'quote') {
        let content = block.content;
        let parts = [];
        let lastIndex = 0;

        // 按优先级处理：先处理加粗，再处理斜体，最后处理行内代码
        // 构建一个标记数组来记录所有的格式化标记
        let markers = [];

        // 查找加粗标记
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

        // 查找斜体标记（注意避开已经找到的加粗标记）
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

        // 查找行内代码标记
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

        // 按起始位置排序标记
        markers.sort((a, b) => a.start - b.start);

        // 根据标记分割内容
        lastIndex = 0;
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

  // 清理markdown标记的辅助函数
  cleanMarkdown(text) {
    if (!text) return text;

    let result = text;

    // 保留粗体标记，让样式生效
    // result = result.replace(/\*\*([^*]+)\*\*/g, '$1');
    // result = result.replace(/__([^_]+)__/g, '$1');

    // 移除斜体标记
    result = result.replace(/\*([^*]+)\*/g, '$1');
    result = result.replace(/_([^_]+)_/g, '$1');

    // 移除行内代码标记
    result = result.replace(/`([^`]+)`/g, '$1');

    // 移除链接标记
    result = result.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1');

    return result;
  },

  // 处理消息显示
  formatMessageForDisplay(content) {
    if (!content) return [];

    return this.parseMarkdown(content);
  },

  async loadHistory() {
    try {
      const res = await api.getHistory(this.data.sessionId);
      if (res.success && res.history && res.history.length > 0) {
        const formattedMessages = res.history.map(msg => ({
          role: msg.role,
          content: msg.content,
          steps: msg.steps || [],
          references: msg.references || [],
          evidence: msg.evidence,
          draft: msg.draft || '',
          formatted: this.formatMessageForDisplay(msg.content)
        }));

        this.setData({
          messages: formattedMessages,
          chatStarted: true
        });
      }
    } catch (e) {
      console.error('加载历史失败:');
    }
  },

  onFieldInput(e) {
    const fieldId = e.currentTarget.dataset.fieldId;
    const value = e.detail.value;

    this.setData({
      [`formData.${fieldId}`]: value
    });
  },

  onPickerChange(e) {
    const fieldId = e.currentTarget.dataset.fieldId;
    const formConfig = this.data.formConfig;

    let options = null;
    for (let field of formConfig.fields) {
      if (field.id === fieldId) {
        options = field.options;
        break;
      }
      if (field.fields) {
        for (let subField of field.fields) {
          if (subField.id === fieldId) {
            options = subField.options;
            break;
          }
        }
      }
    }

    const value = options ? options[e.detail.value] : '';

    this.setData({
      [`formData.${fieldId}`]: value
    });
  },

  selectTag(e) {
    const fieldId = e.currentTarget.dataset.fieldId;
    const tag = e.currentTarget.dataset.tag;

    let selectedTags = this.data.selectedTags;
    if (!selectedTags[fieldId]) {
      selectedTags[fieldId] = [];
    }

    const index = selectedTags[fieldId].indexOf(tag);
    if (index > -1) {
      selectedTags[fieldId].splice(index, 1);
    } else {
      selectedTags[fieldId].push(tag);
    }

    let currentValue = this.data.formData[fieldId] || '';
    if (index > -1) {
      currentValue = currentValue.replace('，' + tag, '').replace(tag, '');
    } else {
      currentValue = currentValue ? currentValue + '，' + tag : tag;
    }

    this.setData({
      selectedTags: selectedTags,
      [`formData.${fieldId}`]: currentValue
    });
  },

  selectReportType(e) {
    const type = e.currentTarget.dataset.type;
    this.setData({ reportType: type });
  },

  async lookupKnowledge() {
    const query = (this.data.formData.question || '').trim();
    if (!query) return wx.showToast({ title: '请输入关键词', icon: 'none' });
    this.setData({ searching: true, matches: [], lookupStatus: '正在查询…' });
    try {
      const res = await api.request({ url: '/api/rag/search', method: 'POST', data: { query, top_k: 3 } });
      this.setData({ matches: res.results, lookupStatus: res.total ? '检索到 ' + res.total + ' 条参考问答' : '没有匹配资料，请换个关键词' });
    } catch (e) {
      this.setData({ lookupStatus: (e.data && e.data.error) || '无法连接知识库' });
    } finally {
      this.setData({ searching: false });
    }
  },

  submitForm() {
    let message = '';
    const mode = this.data.mode;
    const formData = this.data.formData;

    if (mode === 'triage') {
      const symptoms = formData['symptoms'];
      const duration = formData['duration'];
      const history = formData['history'];
      if (!symptoms) {
        wx.showToast({ title: '请描述您的症状', icon: 'none' });
        return;
      }
      message = `症状：${symptoms}，持续时间：${duration || '未说明'}，既往病史：${history || '无'}`;
    } else if (mode === 'qa' || mode === 'agent') {
      const question = formData['question'];
      if (!question) {
        wx.showToast({ title: '请输入问题', icon: 'none' });
        return;
      }
      message = question;
    } else if (mode === 'report') {
      if (this.data.reportType === 'lab') {
        const content = formData['lab-content'];
        if (!content) {
          wx.showToast({ title: '请粘贴报告内容', icon: 'none' });
          return;
        }
        message = `请解读以下检验报告：\n${content}`;
      } else {
        const type = formData['imaging-type'];
        const findings = formData['imaging-findings'];
        if (!findings) {
          wx.showToast({ title: '请填写影像描述', icon: 'none' });
          return;
        }
        message = `影像检查类型：${type || '未说明'}，影像描述：${findings}`;
      }
    } else if (mode === 'medicine') {
      const name = formData['medicine-name'];
      const question = formData['medicine-question'];
      const func = this.data.medicineFunction;

      if (!name) {
        wx.showToast({ title: '请输入药品名称', icon: 'none' });
        return;
      }

      if (func === 'query') {
        message = `请详细介绍药品【${name}】，包括：适应症、用法用量、不良反应、禁忌症、注意事项、药物相互作用。\n\n${question ? '用户问题：' + question : ''}`;
      } else if (func === 'missed') {
        message = `患者漏服了药品【${name}】。请给出漏服处理建议，包括：是否需要补服、补服的时间和剂量、注意事项、什么情况下需要就医。\n\n${question ? '补充说明：' + question : ''}`;
      } else {
        message = `关于药品【${name}】的问题：${question || '请详细介绍药品信息'}`;
      }
    } else if (mode === 'hospital') {
      const symptoms = formData['hospital-symptoms'];
      const location = formData['hospital-location'];
      const urgent = formData['hospital-urgent'];
      if (!symptoms) {
        wx.showToast({ title: '请描述症状', icon: 'none' });
        return;
      }
      message = `症状：${symptoms}，所在地区：${location || '未说明'}，紧急程度：${urgent}`;
    } else if (mode === 'health') {
      const gender = formData['health-gender'];
      const age = formData['health-age'];
      const height = formData['health-height'];
      const weight = formData['health-weight'];
      const lifestyle = formData['health-lifestyle'];
      const history = formData['health-history'];

      if (!gender || !age || !height || !weight) {
        wx.showToast({ title: '请填写完整信息', icon: 'none' });
        return;
      }

      const bmi = (parseFloat(weight) / Math.pow(parseFloat(height) / 100, 2)).toFixed(1);
      message = `请根据以下信息生成健康报告：\n性别：${gender}，年龄：${age}岁，身高：${height}cm，体重：${weight}kg，BMI：${bmi}，生活习惯：${lifestyle || '未说明'}，既往病史：${history || '无'}`;
    }

    this.startChat(message);
  },

  async startChat(firstMessage) {
    const newSessionId = 'sess_' + this.data.mode + '_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);
    app.setSessionId(this.data.mode, newSessionId);

    this.setData({
      chatStarted: true,
      messages: [],
      sessionId: newSessionId,
      formData: {},
      selectedTags: {}
    });

    await this.sendMessageDirect(firstMessage);
  },

  switchToChat() {
    if (!this.data.chatStarted) {
      const welcomeMessages = {
        agent: '告诉我身高和两次体重，就能计算 BMI 和变化量。生成提醒请写明日期和时间。',
        triage: '欢迎使用智能预问诊！\n\n我可以帮助您：\n- 分析症状可能的原因\n- 建议应该挂号的科室\n- 判断是否需要紧急就医\n- 提供自我护理建议\n\n请描述您的症状，例如：头痛、发热、咳嗽等，我会为您分析。',
        qa: '欢迎使用医学科普！\n\n我可以为您讲解：\n- 常见疾病的预防和治疗知识\n- 健康生活方式指南\n- 医学常识和科普知识\n- 检查指标的含义\n\n有什么医学知识想了解，都可以问我，我会用通俗易懂的语言为您解答。',
        report: '欢迎使用检查报告解读！\n\n我可以帮您：\n- 解读血常规、尿常规、生化检查等检验报告\n- 分析CT、MRI、X光等影像报告\n- 解释各项指标的正常范围\n- 提示需要注意的异常项\n\n请直接粘贴您的报告内容，我会为您详细解读。',
        medicine: '欢迎使用用药指导！\n\n我可以为您解答：\n- 药品的作用和功效\n- 正确的服用方法（饭前/饭后）\n- 注意事项和副作用\n- 药物相互作用\n- 与食物的禁忌\n\n请告诉我药品名称和您的问题。',
        hospital: '欢迎使用医院咨询！\n\n我可以帮您：\n- 根据症状推荐就诊科室\n- 提供挂号建议\n- 告知就医流程\n- 判断是否需要急诊\n\n请描述您的症状或就医需求。',
        health: '欢迎使用健康管理！\n\n我可以帮您：\n- 根据身高体重计算BMI\n- 分析生活习惯对健康的影响\n- 提供个性化健康建议\n- 提醒定期体检\n\n请告诉我您的基本信息：性别、年龄、身高、体重、生活习惯等。'
      };

      this.setData({
        chatStarted: true,
        messages: [{
          role: 'assistant',
          content: welcomeMessages[this.data.mode] || '你好！请直接输入您的问题，我会为您解答。',
          formatted: this.formatMessageForDisplay(welcomeMessages[this.data.mode] || '你好！请直接输入您的问题，我会为您解答。')
        }]
      });
    }
  },

  switchToForm() {
    if (this.data.isLoading) return;
    this.setData({
      chatStarted: false,
      matches: [], lookupStatus: '',
      formData: {},
      selectedTags: {}
    });
  },

  onInput(e) {
    this.setData({
      inputText: e.detail.value
    });
  },

  async sendMessage() {
    const message = this.data.inputText.trim();
    if (!message || this.data.isLoading) {
      return;
    }

    this.setData({
      inputText: ''
    });

    await this.sendMessageDirect(message);
  },

  async sendMessageDirect(message) {
    const userMessage = {
      role: 'user',
      content: message,
      formatted: this.formatMessageForDisplay(message)
    };
    const messages = [...this.data.messages, userMessage];

    this.setData({
      messages: messages,
      isLoading: true
    });

    setTimeout(() => {
      this.setData({
        scrollToView: `msg-${messages.length - 1}`
      });
    }, 100);

    try {
      let sessionId = this.data.sessionId;
      if (!sessionId) {
        sessionId = 'sess_' + this.data.mode + '_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);
        app.setSessionId(this.data.mode, sessionId);
        this.setData({ sessionId: sessionId });
      }

      const res = await api.sendChatMessage(message, this.data.mode, sessionId);

      if (res.success) {
        const aiMessage = {
          role: 'assistant',
          content: res.response,
          steps: res.steps || [],
          references: res.references || [],
          evidence: res.evidence,
          draft: res.draft || '',
          formatted: this.formatMessageForDisplay(res.response)
        };
        const newMessages = [...this.data.messages, aiMessage];
        this.setData({
          messages: newMessages,
          isLoading: false
        });

        setTimeout(() => {
          this.setData({
            scrollToView: `msg-${newMessages.length - 1}`
          });
        }, 100);
      } else {
        wx.showToast({ title: res.error || '发送失败', icon: 'none' });
        this.setData({ isLoading: false });
      }
    } catch (e) {
      wx.showToast({ title: (e.data && e.data.error) || '网络错误，请重试', icon: 'none' });
      this.setData({ isLoading: false });
    }
  },

  copyReference(e) {
    const url = e.currentTarget.dataset.url;
    if (url && url.startsWith('https://')) wx.setClipboardData({ data: url });
  },

  confirmDraft(e) {
    const when = e.currentTarget.dataset.when;
    const date = new Date(when.replace(/-/g, '/'));
    if (!(date.getTime() > Date.now())) {
      wx.showToast({ title: '请选择未来的有效时间', icon: 'none' });
      return;
    }
    if (!wx.canIUse('addPhoneCalendar')) {
      wx.showToast({ title: '当前设备不支持日历', icon: 'none' });
      return;
    }
    wx.showModal({
      title: '确认写入日历',
      content: '按本机时间 ' + when + ' 添加“健康记录”提醒？',
      success: result => {
        if (!result.confirm) return;
        const startTime = Math.floor(date.getTime() / 1000);
        wx.addPhoneCalendar({
          title: '健康记录', startTime, endTime: startTime + 600, alarm: true, alarmOffset: 0,
          success: () => wx.showToast({ title: '已添加提醒' }),
          fail: () => wx.showToast({ title: '未能添加提醒', icon: 'none' })
        });
      }
    });
  },

  clearChat() {
    if (this.data.isLoading) return;
    wx.showModal({
      title: '确认清空',
      content: '确定要清空当前对话吗？',
      success: async (res) => {
        if (res.confirm) {
          try {
            if (this.data.sessionId) await api.clearSession(this.data.sessionId);
          } catch (err) {
            wx.showToast({ title: '服务端清除失败，请重试', icon: 'none' });
            return;
          }
          app.setSessionId(this.data.mode, null);
          this.setData({
            messages: [],
            matches: [], lookupStatus: '',
            chatStarted: false,
            formData: {},
            selectedTags: {},
            sessionId: null
          });
        }
      }
    });
  },


  // 报告模板数据
  reportTemplates: {
    '血常规模板': `【血常规检查报告】
白细胞(WBC): ____ 10^9/L (参考值: 4-10)
红细胞(RBC): ____ 10^12/L (参考值: 3.5-5.5)
血红蛋白(HGB): ____ g/L (参考值: 120-160)
血小板(PLT): ____ 10^9/L (参考值: 100-300)
中性粒细胞百分比(NEUT%): ____% (参考值: 50-70)
淋巴细胞百分比(LYM%): ____% (参考值: 20-40)
单核细胞百分比(MONO%): ____% (参考值: 3-10)
嗜酸性粒细胞百分比(EOS%): ____% (参考值: 0.5-5)
嗜碱性粒细胞百分比(BASO%): ____% (参考值: 0-1)`,

    '尿常规模板': `【尿常规检查报告】
尿蛋白(PRO): ____ (参考值: 阴性)
尿糖(GLU): ____ (参考值: 阴性)
尿潜血(BLD): ____ (参考值: 阴性)
尿白细胞(LEU): ____ (参考值: 阴性)
尿比重(SG): ____ (参考值: 1.005-1.030)
尿pH值: ____ (参考值: 5.0-8.0)
尿酮体(KET): ____ (参考值: 阴性)
尿胆红素(BIL): ____ (参考值: 阴性)
尿胆原(URO): ____ (参考值: 弱阳性)`,

    '生化全套模板': `【生化全套检查报告】
肝功能:
- 谷丙转氨酶(ALT): ____ U/L (参考值: 0-40)
- 谷草转氨酶(AST): ____ U/L (参考值: 0-40)
- 总胆红素(TBIL): ____ μmol/L (参考值: 3.4-17.1)
- 白蛋白(ALB): ____ g/L (参考值: 35-55)

肾功能:
- 尿素氮(BUN): ____ mmol/L (参考值: 2.9-8.2)
- 肌酐(Cr): ____ μmol/L (参考值: 44-133)
- 尿酸(UA): ____ μmol/L (参考值: 150-420)

血糖血脂:
- 空腹血糖(GLU): ____ mmol/L (参考值: 3.9-6.1)
- 总胆固醇(TC): ____ mmol/L (参考值: <5.18)
- 甘油三酯(TG): ____ mmol/L (参考值: <1.70)
- 高密度脂蛋白(HDL-C): ____ mmol/L (参考值: >1.04)
- 低密度脂蛋白(LDL-C): ____ mmol/L (参考值: <3.37)`,

    '甲状腺功能模板': `【甲状腺功能检查报告】
促甲状腺激素(TSH): ____ mIU/L (参考值: 0.27-4.2)
游离甲状腺素(FT4): ____ pmol/L (参考值: 12-22)
游离三碘甲状腺原氨酸(FT3): ____ pmol/L (参考值: 3.1-6.8)
甲状腺过氧化物酶抗体(TPOAb): ____ IU/mL (参考值: <34)
甲状腺球蛋白抗体(TgAb): ____ IU/mL (参考值: <115)`
  },

  // 选择图片（拍照或相册）
  chooseImage(e) {
    const sourceType = e.currentTarget.dataset.source;
    const that = this;

    wx.chooseImage({
      count: 1,
      sizeType: ['compressed'],
      sourceType: [sourceType],
      success: (res) => {
        const tempFilePath = res.tempFilePaths[0];
        that.setData({
          reportImage: tempFilePath,
          ocrLoading: true
        });

        // 调用OCR识别
        that.recognizeReport(tempFilePath);
      },
      fail: (err) => {
      }
    });
  },

  // 移除图片
  removeImage() {
    this.setData({
      reportImage: ''
    });
  },

  // OCR识别报告内容
  recognizeReport(imagePath) {
    const that = this;

    // 使用微信OCR插件或上传到服务器识别
    // 这里使用上传到服务器的方式
    app.backendRequest({
      url: app.globalData.baseUrl + '/api/ocr',
      filePath: imagePath,
      name: 'image',
      success: (res) => {
        try {
          const data = JSON.parse(res.data);
          if (data.success && data.text) {
            // 填充到文本框
            that.setData({
              ['formData.lab-content']: data.text,
              ocrLoading: false
            });
            wx.showToast({
              title: '识别成功',
              icon: 'success'
            });
          } else {
            that.setData({ ocrLoading: false });
            wx.showToast({
              title: data.error || '识别失败',
              icon: 'none'
            });
          }
        } catch (e) {
          that.setData({ ocrLoading: false });
          wx.showToast({
            title: '识别失败，请手动输入',
            icon: 'none'
          });
        }
      },
      fail: (err) => {
        console.error('OCR请求失败:');
        that.setData({ ocrLoading: false });
        wx.showToast({
          title: '识别失败，请手动输入',
          icon: 'none'
        });
      }
    }, true);
  },

  // 应用模板或快速填充
  applyTemplate(e) {
    const templateName = e.currentTarget.dataset.template;
    const fieldId = e.currentTarget.dataset.fieldId;

    // 首先检查是否是报告模板
    const template = this.reportTemplates[templateName];
    if (template) {
      this.setData({
        ['formData.lab-content']: template
      });
      wx.showToast({
        title: '已填充模板',
        icon: 'success'
      });
      return;
    }

    // 否则作为快速填充内容处理
    if (fieldId) {
      this.setData({
        [`formData.${fieldId}`]: templateName
      });
    }
  },

  // 扫描药品
  scanMedicine() {
    const that = this;
    wx.chooseImage({
      count: 1,
      sizeType: ['compressed'],
      sourceType: ['camera', 'album'],
      success: (res) => {
        const tempFilePath = res.tempFilePaths[0];
        // 这里可以调用药品识别API或OCR识别
        wx.showToast({
          title: '药品识别功能开发中',
          icon: 'none'
        });
      }
    });
  },

  // 选择用药功能
  selectMedicineFunction(e) {
    const value = e.currentTarget.dataset.value;
    this.setData({
      medicineFunction: value
    });
  },

  // 显示用药计划弹窗
  showMedicationPlans() {
    this.loadMedicationPlans();
    this.setData({
      showMedicationPlan: true
    });
  },

  // 关闭用药计划弹窗
  closeMedicationPlan() {
    this.setData({
      showMedicationPlan: false
    });
  },

  // 加载用药计划（从本地存储）
  loadMedicationPlans() {
    const plans = wx.getStorageSync('medicationPlans') || [];
    this.setData({
      medicationPlans: plans
    });
  },

  // 保存用药计划到本地存储
  saveMedicationPlansToStorage(plans) {
    wx.setStorageSync('medicationPlans', plans);
  },

  // 新计划输入
  onNewPlanInput(e) {
    const field = e.currentTarget.dataset.field;
    this.setData({
      [`newPlan.${field}`]: e.detail.value
    });
  },

  // 切换服药时间
  togglePlanTime(e) {
    const time = e.currentTarget.dataset.time;
    let times = this.data.newPlan.times || [];

    const index = times.indexOf(time);
    if (index > -1) {
      times.splice(index, 1);
    } else {
      times.push(time);
    }

    this.setData({
      'newPlan.times': times
    });
  },

  // 保存用药计划
  saveMedicationPlan() {
    const newPlan = this.data.newPlan;

    if (!newPlan.name) {
      wx.showToast({
        title: '请输入药品名称',
        icon: 'none'
      });
      return;
    }

    if (!newPlan.dose) {
      wx.showToast({
        title: '请输入剂量',
        icon: 'none'
      });
      return;
    }

    if (!newPlan.times || newPlan.times.length === 0) {
      wx.showToast({
        title: '请选择服药时间',
        icon: 'none'
      });
      return;
    }

    const plan = {
      id: 'plan_' + Date.now(),
      name: newPlan.name,
      dose: newPlan.dose,
      cycle: newPlan.cycle || '长期',
      times: newPlan.times.join('、'),
      reminder: true,
      createdAt: new Date().toISOString()
    };

    const plans = [...this.data.medicationPlans, plan];
    this.setData({
      medicationPlans: plans,
      newPlan: {
        name: '',
        dose: '',
        cycle: '',
        times: ['早餐后']
      }
    });

    this.saveMedicationPlansToStorage(plans);

    wx.showToast({
      title: '添加成功',
      icon: 'success'
    });

    // 设置提醒
    this.setupReminder(plan);
  },

  // 删除用药计划
  deleteMedicationPlan(e) {
    const planId = e.currentTarget.dataset.id;
    const plans = this.data.medicationPlans.filter(p => p.id !== planId);

    this.setData({
      medicationPlans: plans
    });

    this.saveMedicationPlansToStorage(plans);

    wx.showToast({
      title: '已删除',
      icon: 'success'
    });
  },

  // 切换提醒开关
  togglePlanReminder(e) {
    const planId = e.currentTarget.dataset.id;
    const plans = this.data.medicationPlans.map(p => {
      if (p.id === planId) {
        return { ...p, reminder: !p.reminder };
      }
      return p;
    });

    this.setData({
      medicationPlans: plans
    });

    this.saveMedicationPlansToStorage(plans);
  },

  // 设置提醒
  setupReminder(plan) {
    // 使用微信小程序本地通知进行提醒
    // 由于微信小程序限制，这里使用后台运行的定时器或订阅消息
    // 实际项目中需要使用服务端推送或订阅消息

    const times = plan.times.split('、');
    const timeMap = {
      '早餐后': '08:00',
      '午餐后': '12:30',
      '晚餐后': '18:30',
      '睡前': '22:00',
      '空腹': '07:00'
    };

    times.forEach(time => {
      const reminderTime = timeMap[time];
      // 实际项目中可以调用 wx.requestSubscribeMessage 申请订阅消息
    });
  },

  // 返回首页
  goToHome() {
    wx.reLaunch({
      url: '/pages/index/index'
    });
  },

  // 切换菜单显示/隐藏
  toggleMenu() {
    this.setData({
      showMenu: !this.data.showMenu
    });
  },

  // 关闭菜单
  closeMenu() {
    this.setData({
      showMenu: false
    });
  },

  // 切换到其他功能
  switchToFunction(e) {
    const targetMode = e.currentTarget.dataset.mode;
    const app = getApp();
    const modeConfig = app.globalData.modeConfigs[targetMode];

    // 关闭菜单
    this.closeMenu();

    // 如果是当前模式，不做任何操作
    if (targetMode === this.data.mode) {
      return;
    }

    // 如果是用药建议和提醒，使用 reLaunch 跳转到独立页面
    if (targetMode === 'medicine') {
      wx.reLaunch({
        url: '/pages/medication/medication'
      });
      return;
    }

    // 如果是健康管理，使用 reLaunch 跳转到独立页面
    if (targetMode === 'health') {
      wx.reLaunch({
        url: '/pages/health/health'
      });
      return;
    }

    // 其他功能，使用 reLaunch 确保页面栈独立
    wx.reLaunch({
      url: `/pages/chat/chat?mode=${targetMode}&name=${encodeURIComponent(modeConfig.name)}`
    });
  },

  // 跳转到用药计划页面
  goToMedication() {
    wx.navigateTo({
      url: '/pages/medication/medication'
    });
  }
});
