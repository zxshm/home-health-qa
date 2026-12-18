const app = getApp();
const api = require('../../utils/api.js');
const fields = [
  ['basic','个人背景'],['habit','日常习惯'],['history','既往病史'],['allergy','过敏史'],
  ['drug','在用药物'],['preference','偏好与限制'],['goal','健康目标'],['past','以往咨询'],
  ['plan','行动计划'],['records','测量记录']
].map(([id,name]) => ({id,name}));
const phoneMetrics = [
  {id:'sleepDuration', code:'SLEEP', name:'睡眠', pattern:/睡|熬夜|困|累|疲劳|作息|乏力|咖啡/},
  {id:'weight', code:'WEIGHT', name:'体重', pattern:/体重|减脂|减重|运动|减肥|增肌/},
  {id:'heartRate', code:'HEART_RATE', name:'心率', pattern:/心率|心跳/},
  {id:'bloodSugar', code:'GLU', name:'血糖', pattern:/血糖|葡萄糖/},
  {id:'systolicBP', code:'SBP', name:'收缩压', pattern:/血压|收缩压|高压/},
  {id:'diastolicBP', code:'DBP', name:'舒张压', pattern:/血压|舒张压|低压/}
];


const PRESET_TYPES = [
  { id: 'heartRate', name: '心率', unit: 'bpm', icon: '❤️', color: '#ef4444' },
  { id: 'systolicBP', name: '收缩压', unit: 'mmHg', icon: '🩸', color: '#f97316' },
  { id: 'diastolicBP', name: '舒张压', unit: 'mmHg', icon: '🩸', color: '#eab308' },
  { id: 'bloodSugar', name: '血糖', unit: 'mmol/L', icon: '🧪', color: '#8b5cf6' },
  { id: 'sleepDuration', name: '睡眠时长', unit: '小时', icon: '😴', color: '#3b82f6' }
];

Page({
  data: {
    assistantMode:'temporary', modeIndex:0, modeNames:['临时咨询','结合档案','仅本机服务'],
    learn:false, follow:false, host:'', dueText:'',
    activeTab: 'data', personalId:'', personalScope:[], phoneType:'', previousQuestions:[],
    optIn:false, pendingCount:0, reviewIndex:-1, reviewNote:'', reviewChoice:0,
    outcomes:['请选择变化情况','有所改善','没有明显变化','情况变差','还不确定'],
    opened:false, profileOpen:false, promptHint:'', notes:[], editing:'', saving:false, noteKind:0, noteText:'',
    fields, noteLabels:fields.slice(0,-1).map(x => x.name),
    metrics:phoneMetrics.map(x => ({id:x.id, name:x.name})),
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

  onLoad(options = {}) {
    this.resetConsultation();
    if (options.consult === '1') this.switchToChat();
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

    app.backendRequest({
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
          const content = res.data && res.data.response;
          if (!res.data || !res.data.success || !content || ['invalid', 'urgent'].includes(res.data.evidence)) {
            this.setData({ isGenerating: false });
            wx.showModal({ title: '未生成报告', showCancel: false,
              content: content || (res.data && res.data.error) || '模型未返回有效结果，请重试。' });
            return;
          }
          const jsonMatch = content.match(/\{[\s\S]*\}/);
          if (!jsonMatch) throw new Error('缺少结构化报告');
          const parsed = JSON.parse(jsonMatch[0]);
          const report = {};
          for (const field of ['basicAnalysis', 'trendAnalysis', 'advice', 'warnings']) {
            if (typeof parsed[field] !== 'string' || !parsed[field].trim()) throw new Error('报告字段不完整');
            report[field] = parsed[field];
          }

          const reportDate = this.formatDate(new Date());
          const newHistoryItem = {
            date: reportDate,
            preview: report.basicAnalysis ? report.basicAnalysis.slice(0, 30) + '...' : '健康报告',
            ...report
          };

          this.setData({
            healthReport: report,
            reportDate,
            reportHistory: [newHistoryItem, ...this.data.reportHistory],
            isGenerating: false,
            activeTab: 'report'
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
    const welcomeContent = '最近身体感觉怎么样？可以问我睡眠、饮食、运动或用药核对。点上方选择使用方式，保存偏好后按需查阅。';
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

  onHide() {
    this.resetConsultation();
  },

  onUnload() {
    this.resetConsultation();
  },

  resetConsultation() {
    this.generation = (this.generation || 0) + 1;
    const sid = this.data.personalId;
    if (sid && this.version === app.globalData.sessionVersion) {
      api.request({url:'/api/personal/chat/' + sid, method:'DELETE'}).catch(() => {});
    }
    this.version = app.globalData.sessionVersion;
    this.setData({personalId:'', personalScope:[], phoneType:'', chatMessages:[], chatInput:'',
      chatInitialized:false, canSend:false, isThinking:false, opened:false, notes:[], noteText:'',
      editing:'', saving:false, promptHint:'', previousQuestions:[], optIn:false,
      pendingCount:0, reviewIndex:-1, reviewNote:'', reviewChoice:0,
      assistantMode:'temporary',modeIndex:0,learn:false,follow:false,host:'',dueText:''});
    if (this.data.activeTab === 'chat') this.initChatWithWelcome();
  },

  async preferences(generation) {
    const data = await api.request({url:'/api/personal/settings'});
    if (generation !== this.generation) return;
    const modeIndex = ['temporary','private','local'].indexOf(data.mode);
    this.setData({assistantMode:data.mode,modeIndex,learn:data.learn,follow:data.follow,host:data.host});
    if (modeIndex && !this.data.phoneType && !this.data.personalScope.length) {
      const result = await api.request({url:'/api/personal/due'});
      if (generation === this.generation) this.setData({dueText:result.due.map(d => d.topic + ' · ' + d.question).join('\\n'),pendingCount:result.due.length});
    } else this.setData({dueText:''});
  },
  chooseMode(e) { this.setData({modeIndex:Number(e.detail.value)}); },
  setLearn(e) { this.setData({learn:e.detail.value}); },
  setFollow(e) { this.setData({follow:e.detail.value}); },
  async saveMode() {
    const generation = this.generation;
    this.setData({saving:true});
    try {
      const mode = ['temporary','private','local'][this.data.modeIndex];
      await api.request({url:'/api/personal/settings',method:'POST',data:{
        mode,confirmed:true,learn:this.data.learn,follow:this.data.follow}});
      if (generation !== this.generation) return;
      const {chatInput,canSend} = this.data;
      this.resetConsultation();
      this.setData({chatInput,canSend});
      await this.preferences(this.generation);
    } catch { wx.showToast({title:'请重新打开档案',icon:'none'}); }
    finally { this.setData({saving:false}); }
  },

  async openPersonal() {
    if (this.data.isThinking || this.data.saving) return;
    if (this.data.opened) return this.setData({opened:false});
    const generation = this.generation;
    try {
      const profile = await api.request({url:'/api/profile'});
      await this.preferences(generation);
      const result = profile.unlocked ? await api.request({url:'/api/personal/memory'}) : {items:[]};
      if (generation !== this.generation) return;
      if (this.version !== app.globalData.sessionVersion) this.resetConsultation();
      this.setData({opened:true, profileOpen:profile.unlocked, notes:result.items,
        pendingCount:result.items.filter(item => item.pending).length,
        fields:fields.map(x => ({...x, checked:this.data.personalScope.includes(x.id)}))});
    } catch (error) {
      this.resetConsultation();
      wx.showToast({title:'请重新打开档案',icon:'none'});
    }
  },

  setScope(e) {
    const phoneType = this.data.phoneType;
    this.changePermission(e.detail.value, phoneType);
  },

  setPhone(e) {
    this.changePermission(this.data.personalScope, e.detail.value);
  },

  changePermission(personalScope, phoneType) {
    const {notes, chatInput, canSend, pendingCount} = this.data;
    this.resetConsultation();
    this.setData({personalScope, phoneType, notes, chatInput, canSend, pendingCount, opened:true,
      fields:fields.map(x => ({...x, checked:personalScope.includes(x.id)}))});
  },

  setOptIn(e) { this.setData({optIn:e.detail.value}); },
  typeReview(e) { this.setData({reviewNote:e.detail.value}); },
  selectReview(e) { this.setData({reviewChoice:Number(e.detail.value)}); },
  beginReview(e) {
    this.setData({reviewIndex:Number(e.currentTarget.dataset.index), reviewNote:'', reviewChoice:0});
  },
  scheduleReview(e) {
    const item = this.data.notes[e.currentTarget.dataset.index];
    if (!item || !item.dueEpoch || !wx.canIUse('addPhoneCalendar')) {
      return wx.showToast({title:'当前无法添加日历',icon:'none'});
    }
    wx.showModal({title:'添加日历提醒？',content:item.due.replace('T',' ') + ' 提醒“健康回顾”，不包含健康内容。取消后需另行删除日历。',
      success: result => {
        if (!result.confirm || this.version !== app.globalData.sessionVersion) return;
        wx.addPhoneCalendar({title:'健康回顾', startTime:item.dueEpoch, endTime:item.dueEpoch+600, alarm:true, alarmOffset:0,
          success:() => wx.showToast({title:'已添加提醒'}),
          fail:() => wx.showToast({title:'未添加提醒',icon:'none'})});
      }});
  },
  typeNote(e) { this.setData({noteText:e.detail.value}); },
  chooseKind(e) { this.setData({noteKind:Number(e.detail.value)}); },

  editNote(e) {
    const item = this.data.notes[e.currentTarget.dataset.index];
    this.setData({noteText:item.text, editing:item.id, noteKind:fields.findIndex(x => x.id === item.kind)});
  },

  async remember(e) {
    const index = e.currentTarget.dataset.index;
    const item = this.data.chatMessages[index];
    const next = this.data.chatMessages[index + 1];
    const draft = item.role === 'user' && next && next.draft;
    await this.openPersonal();
    if (this.data.opened && this.data.profileOpen && item) {
      this.setData({editing:'', noteText:draft ? draft.text : item.content.slice(0,400),
        noteKind:fields.findIndex(x => x.id === (draft ? draft.kind : item.role === 'user' ? 'past' : 'plan'))});
    }
  },

  async saveNote(e) {
    if (this.data.saving) return;
    const {method, index, action} = e.currentTarget.dataset;
    const outcome = ['', 'better', 'same', 'worse', 'unsure'][this.data.reviewChoice];
    if (action === 'review' && !outcome) return wx.showToast({title:'请选择变化情况',icon:'none'});
    const item = this.data.notes[index];
    const id = item ? item.id : this.data.editing;
    const generation = this.generation;
    this.setData({saving:true});
    try {
      const ok = await new Promise(resolve => wx.showModal({title:'确认更新档案？',
        content:(action === 'schedule' ? '同意三天后随访一次。' : action === 'cancel' ? '停止随访，已添加的系统日历要另行删除。' : '') +
          '修改计划将保留打卡和反馈。',success:r => resolve(r.confirm),fail:() => resolve(false)}));
      if (!ok || generation !== this.generation) return;
      const data = item ? {confirmed:true, done:!item.today} :
        {confirmed:true, kind:fields[this.data.noteKind].id, text:this.data.noteText};
      if (action) {
        data.action = action;
        data.cycle = item.cycle;
        if (action === 'review') Object.assign(data, {outcome, note:this.data.reviewNote});
      }
      if (action === 'schedule' || (!id && data.kind === 'plan' && this.data.optIn)) {
        data.schedule = {consent:true,afterDays:3,repeat:0};
      }
      const updated = await api.request({url:'/api/personal/memory' + (id ? '/' + id : ''),
        method:method || (id ? 'PUT' : 'POST'), data});
      if (generation !== this.generation) return;
      if (this.data.phoneType) this.resetConsultation();
      this.setData({saving:false,opened:false,noteText:'',editing:'',reviewIndex:-1,reviewNote:'',optIn:false});
      await this.openPersonal();
      if (updated.notice) wx.showModal({title:'随访反馈',content:updated.notice,showCancel:false});
    } catch (error) {
      wx.showToast({title:error.data && error.data.error || '更新失败',icon:'none'});
    } finally { this.setData({saving:false}); }
  },

  phoneRows(question) {
    const type = this.data.phoneType;
    const config = phoneMetrics.find(x => x.id === type);
    if (!config || !config.pattern.test([...this.data.previousQuestions,question].join(' '))) return [];
    const rows = [];
    for (const day of this.data.healthHistory) {
      const row = (day.values || []).find(v => v.type === type);
      if (row) rows.push({date:day.date, code:config.code, value:row.value, unit:row.unit});
    }
    return rows.sort((a,b) => b.date.localeCompare(a.date)).slice(0,7);
  },

  async sendChatMessage() {
    const {chatInput, chatMessages, isThinking, canSend, personalId, personalScope, phoneType} = this.data;
    const question = chatInput.trim();
    if (!question || !canSend || isThinking || this.data.opened) return;
    if (this.version !== app.globalData.sessionVersion) return this.resetConsultation();
    const generation = this.generation;
    const id = String(Date.now());
    const messages = [...chatMessages, {id, role:'user', content:question}];
    this.setData({chatMessages:messages, chatInput:'', canSend:false, isThinking:true, lastMsgId:'msg-' + id});
    try {
      if (!phoneType && !personalId) await this.preferences(generation);
      if (generation !== this.generation) return;
      const result = await api.request({url:'/api/personal/chat',method:'POST',data:{
        assistant:!phoneType,mode:this.data.assistantMode,
        question,session_id:personalId,scope:phoneType ? [...personalScope,'phone'] : personalScope,
        phone:this.phoneRows(question)
      }});
      if (generation !== this.generation) return;
      if (this.version !== app.globalData.sessionVersion) return this.resetConsultation();
      const p = result.proposal;
      const extra = (result.changes || []).map(x => x.label + ' ' + (x.text || ''));
      if (p) extra.push((({plan:'下一步',reminder:'核对任务',operation:'计划操作',adjust:'修改计划',measurement:'核对测量'})[p.kind] || '核对记忆') + ' · ' + p.text +
        (p.follow ? ' 采纳后 ' + p.days + ' 天回访。' : '') + ' 确认请回复“好”。');
      if (result.refresh) await this.preferences(generation).catch(() => {});
      if (generation !== this.generation) return;
      const answer = {id:id+'a', role:'assistant', content:[result.answer,...extra].join('\\n'), mode:result.mode,
        trace:result.trace.join(' → '), facts:result.facts, references:result.references,
        draft:result.draft || null, savable:result.mode === '模型咨询'};
      this.setData({personalId:result.session_id, promptHint:result.followup || '', chatMessages:[...messages,answer].slice(-30),
        isThinking:false,previousQuestions:result.draft ? this.data.previousQuestions : [...this.data.previousQuestions,question].slice(-4),
        lastMsgId:'msg-' + answer.id});
    } catch (error) {
      if (generation !== this.generation) return;
      if (this.version !== app.globalData.sessionVersion) this.resetConsultation();
      else this.setData({chatInput:question, canSend:true, isThinking:false, chatMessages});
      wx.showModal({title:'未完成咨询',content:error.data && error.data.error || '请检查网络或新建咨询。',showCancel:false});
    }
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
