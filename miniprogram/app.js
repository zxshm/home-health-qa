App({
  onLaunch() {
    // 小程序启动时执行

    // 检查更新
    if (wx.canIUse('getUpdateManager')) {
      const updateManager = wx.getUpdateManager();
      updateManager.onCheckForUpdate(function (res) {
        if (res.hasUpdate) {
          updateManager.onUpdateReady(function () {
            wx.showModal({
              title: '更新提示',
              content: '新版本已经准备好，是否重启应用？',
              success(res) {
                if (res.confirm) {
                  updateManager.applyUpdate();
                }
              }
            });
          });
          updateManager.onUpdateFailed(function () {
            wx.showModal({
              title: '更新失败',
              content: '新版本下载失败，请检查网络',
              showCancel: false
            });
          });
        }
      });
    }
  },

  globalData: {
    userInfo: null,
    sessionToken: '',
    sessionVersion: 0,
    pendingComparison: '',
    baseUrl: 'http://127.0.0.1:5000',
    sessionId: null,
    modeConfigs: {
      agent: { name: '健康智能体', icon: '✦', color: '#4f46e5', page: 'chat' },
      triage: { name: '智能预问诊', icon: '🤒', color: '#4f46e5', page: 'triage' },
      qa: { name: '医学科普', icon: '📚', color: '#10b981', page: 'qa' },
      report: { name: '检查报告', icon: '📋', color: '#f59e0b', page: 'report' },
      medicine: { name: '用药建议和提醒', icon: '💊', color: '#ef4444', page: 'medication' },
      hospital: { name: '医院咨询', icon: '🏥', color: '#6366f1', page: 'hospital' },
      health: { name: '健康管理', icon: '📊', color: '#06b6d4', page: 'health' }
    }
  },

  sessionHeaders() {
    const token = this.globalData.sessionToken;
    return token ? { 'X-Health-Client': 'mini', 'X-Health-Session': token } : { 'X-Health-Client': 'mini' };
  },

  // 上传和普通请求共用会话。切换档案后，丢弃还在途中的旧响应。
  backendRequest(options, upload = false) {
    const sentToken = this.globalData.sessionToken;
    const request = {
      ...options,
      header: { ...options.header, ...this.sessionHeaders() },
      success: res => {
        if (this.globalData.sessionToken !== sentToken) {
          if (options.fail) options.fail({ errMsg: '会话已更换，请重试' });
          return;
        }
        this.acceptSession(res.header, sentToken);
        options.success(res);
      }
    };
    return upload ? wx.uploadFile(request) : wx.request(request);
  },

  acceptSession(headers, sentToken) {
    const key = Object.keys(headers || {}).find(k => k.toLowerCase() === 'x-health-session');
    if (!key || (this.globalData.sessionToken || '') !== (sentToken || '')) return;
    this.globalData.sessionToken = headers[key];
    if (sentToken) {
      this.globalData.sessionVersion++;
      this.globalData.sessionId = null;
      this.globalData.pendingComparison = '';
    }
  },

  setSessionId(mode, id) {
    if (!this.globalData.sessionId) {
      this.globalData.sessionId = {};
    }
    this.globalData.sessionId[mode] = id;
  },

  getSessionId(mode) {
    if (this.globalData.sessionId && this.globalData.sessionId[mode]) {
      return this.globalData.sessionId[mode];
    }
    return null;
  }
})
