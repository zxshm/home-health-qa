const app = getApp();
const api = require('../../utils/api.js');
const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const ask = (title, content) => new Promise(resolve => wx.showModal({
  title, content, success: res => resolve(res.confirm), fail: () => resolve(false)
}));

Page({
  data: {
    unlocked: false, busy: false, name: '', password: '', error: '', catalog: [], labels: [],
    day: today, today, report: '', pending: [], editing: '', confirmed: false, reviewHint: '',
    records: [], selected: [], groups: [], group: 0, bars: [], change: '', imageEnabled: false
  },

  async task(fn) {
    if (this.data.busy) return;
    this.setData({ busy: true, error: '' });
    try { await fn(); }
    catch (err) {
      if (err.data && err.data.error && err.data.error.includes('解锁个人档案')) this.reset();
      this.setData({ error: err.data && err.data.error || err.message || '请求未完成，请检查后端连接。' });
    } finally { this.setData({ busy: false }); }
  },

  reset() {
    this.setData({ unlocked: false, name: '', password: '', day: today, report: '', pending: [], confirmed: false,
      editing: '', records: [], selected: [], groups: [], bars: [], change: '', reviewHint: '' });
  },

  onShow() {
    return this.task(async () => {
      const profile = await api.request({ url: '/api/profile' });
      if (!profile.unlocked || this.version !== app.globalData.sessionVersion) this.reset();
      this.version = app.globalData.sessionVersion;
      this.setData({ unlocked: profile.unlocked, catalog: profile.catalog,
        labels: profile.catalog.map(x => x.name + ' · ' + x.code) });
      if (profile.unlocked) await this.refresh();
      const status = await api.healthCheck();
      this.setData({ imageEnabled: !!(status.ocr_status && status.ocr_status.is_ready) });
    });
  },

  field(e) {
    const key = e.currentTarget.dataset.key;
    this.setData({ [key]: e.detail.value });
  },

  auth(e) {
    return this.task(async () => {
      const action = e.currentTarget.dataset.action;
      if (action === 'create' && !await ask('新建加密档案', '请确保已记住独立口令，丢失后无法恢复。')) return;
      const data = { action };
      if (action !== 'lock') Object.assign(data, { name: this.data.name, password: this.data.password });
      this.setData({ password: '' });
      const result = await api.request({ url: '/api/profile', method: 'POST', data });
      this.reset();
      this.version = app.globalData.sessionVersion;
      this.setData({ unlocked: result.unlocked });
      if (result.unlocked) await this.refresh();
    });
  },

  async refresh() {
    const res = await api.request({ url: '/api/records' });
    const records = res.records.map(r => ({ ...r, label: this.data.catalog.find(c => c.code === r.code).name,
      group: r.code + ' · ' + r.unit, checked: false }));
    this.setData({ records, selected: [], groups: [...new Set(records.map(r => r.group))] });
    this.trend(0);
  },

  trend(i) {
    const group = this.data.groups[i];
    const rows = this.data.records.filter(r => r.group === group).slice(0, 10);
    const max = Math.max(1, ...rows.map(r => Number(r.value)));
    this.setData({ group: i, bars: rows.map(r => ({ ...r, width: (Number(r.value) / max * 100).toFixed(2) })),
      change: rows.length > 1 && rows[0].date !== rows[1].date ?
        '最近两次变化 ' + Number((rows[0].value - rows[1].value).toFixed(5)) +
          (rows[0].unit === '%' ? ' 个百分点' : ' ' + rows[0].unit) : '' });
  },

  groupChanged(e) { this.trend(Number(e.detail.value)); },

  row(data) {
    const item = this.data.catalog.find(c => c.code === data.code) || this.data.catalog[0];
    return { value: '', reference: '', date: this.data.day, ...data,
      code: item.code, label: item.name, units: item.units, unit: data.unit || item.units[0] };
  },

  manual() {
    if (this.data.editing) return;
    this.setData({ pending: [...this.data.pending, this.row({})], confirmed: false });
  },

  async parse(text, confidence = []) {
    if (this.data.pending.length && !await ask('重新提取', '替换尚未保存的草稿？')) return;
    const res = await api.request({ url: '/api/report/preview', method: 'POST', data: { text } });
    if (!res.rows.length) throw new Error('请按每行一个项目填写数值与单位，或手动添加。');
    const pending = res.rows.map(r => this.row({ ...r, hint: '原文第 ' + r.line + ' 行' +
      (confidence[r.line-1] == null ? '' : ' · 最低识别置信度 ' + Math.round(100 * confidence[r.line-1]) + '%') }));
    this.setData({ pending, confirmed: false, editing: '', report: text,
      reviewHint: res.skipped.length ? '未提取第 ' + res.skipped.join('、') + ' 行，请核对。' : '' });
  },

  preview() { return this.task(() => this.parse(this.data.report)); },

  scan() {
    wx.chooseImage({ count: 1, success: result => this.task(async () => {
      const data = await new Promise((resolve, reject) => app.backendRequest({
        url: app.globalData.baseUrl + '/api/ocr',
        name: 'image', filePath: result.tempFilePaths[0],
        success: r => { try { resolve(JSON.parse(r.data)); } catch { reject(new Error('图片处理失败')); } },
        fail: () => reject(new Error('图片上传失败'))
      }, true));
      if (!data.success) throw new Error(data.error || '图片识别失败');
      await this.parse(data.text, data.line_confidence || []);
    }) });
  },

  change(e) {
    const { index, key } = e.currentTarget.dataset;
    const rows = this.data.pending.slice();
    const value = e.detail.value;
    const row = rows[index];
    if (key === 'code') {
      const item = this.data.catalog[Number(value)];
      Object.assign(row, { code: item.code, label: item.name, units: item.units, unit: item.units[0] });
    } else row[key] = key === 'unit' ? row.units[Number(value)] : value;
    this.setData({ pending: rows, confirmed: false });
  },

  remove(e) {
    const rows = this.data.pending.filter((_, i) => i !== Number(e.currentTarget.dataset.index));
    this.setData({ pending: rows, confirmed: false, editing: rows.length ? this.data.editing : '' });
  },

  confirm(e) { this.setData({confirmed: e.detail.value.length > 0}); },

  save() {
    return this.task(async () => {
      if (!this.data.confirmed) throw new Error('请先核对每一条记录并确认。');
      const id = this.data.editing;
      const rows = this.data.pending.map(({ code, unit, value, date, reference }) => ({ code, unit, value, date, reference }));
      await api.request({ url: '/api/records' + (id ? '/' + id : ''), method: id ? 'PUT' : 'POST',
        data: id ? { confirmed: true, record: rows[0] } : { confirmed: true, records: rows } });
      this.setData({ pending: [], report: '', editing: '', confirmed: false, reviewHint: '' });
      await this.refresh();
      wx.showToast({ title: '已保存' });
    });
  },

  edit(e) {
    const item = this.data.records[e.currentTarget.dataset.index];
    if (this.data.pending.length) return wx.showToast({ title: '请先完成当前草稿', icon: 'none' });
    this.setData({ pending: [this.row(item)], editing: item.id, confirmed: false });
    wx.pageScrollTo({ scrollTop: 0 });
  },

  erase(e) {
    return this.task(async () => {
      const item = this.data.records[e.currentTarget.dataset.index];
      if (!await ask('确认删除', '删除 ' + item.date + ' 的' + item.label + '记录？删除后无法恢复。')) return;
      await api.request({ url: '/api/records/' + item.id, method: 'DELETE', data: {confirmed:true} });
      if (this.data.editing === item.id) this.setData({ editing: '', pending: [], confirmed: false });
      await this.refresh();
    });
  },

  select(e) {
    const item = this.data.records[e.currentTarget.dataset.index];
    const first = this.data.selected[0];
    if (!item.checked && (this.data.selected.length >= 2 || (first && (first.group !== item.group || first.date === item.date)))) {
      return wx.showToast({ title: '请选择同项目同单位的两天', icon: 'none' });
    }
    item.checked = !item.checked;
    this.setData({ records: this.data.records, selected: this.data.records.filter(r => r.checked) });
  },

  sendDraft() {
    return this.task(async () => {
      const data = await api.request({ url: '/api/records/draft', method: 'POST',
        data: { ids: this.data.selected.map(r => r.id) } });
      app.globalData.pendingComparison = data.draft;
      wx.navigateTo({ url: '/pages/chat/chat?mode=agent',
        fail: () => { app.globalData.pendingComparison = ''; wx.showToast({ title: '未能打开对话', icon: 'none' }); }
      });
    });
  }
});
