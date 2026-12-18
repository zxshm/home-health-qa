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
  }
})
