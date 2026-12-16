const app = getApp();

Page({
  data: { statusText: '正在连接服务', connected: false, engine: '' },

  onShow() {
    // 页面显示时检查服务状态
    this.checkService();
  },

  /**
   * 检查后端服务状态
   */
  checkService() {
    const api = require('../../utils/api.js');
    api.healthCheck().then(res => {
      this.setData({
        connected: true,
        statusText: res.model_configured ? '模型已配置' : '模型未配置',
        engine: res.rag_enabled ? res.rag_status.index_type || '本地检索' : '检索已关闭'
      });
    }).catch(() => {
      this.setData({ statusText: '后端连接失败', connected: false, engine: '' });
    });
  },

  /**
   * 跳转到功能页面
   */
  goToChat(e) {
    const mode = e.currentTarget.dataset.mode;
    const modeConfig = app.globalData.modeConfigs[mode];

    // 根据mode配置的page属性决定跳转到哪个页面
    const page = modeConfig.page || mode; // 默认使用mode作为页面名

    if (page === 'medication') {
      // 用药建议和提醒使用独立页面
      wx.navigateTo({
        url: `/pages/medication/medication`
      });
    } else if (page === 'health') {
      // 健康管理使用独立页面
      wx.navigateTo({
        url: `/pages/health/health`
      });
    } else {
      // 其他功能：如果有独立页面就跳转到独立页面，否则跳转到聊天页面
      wx.navigateTo({
        url: `/pages/chat/chat?mode=${mode}&name=${encodeURIComponent(modeConfig.name)}`
      });
    }
  }
})
