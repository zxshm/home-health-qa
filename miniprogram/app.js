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
