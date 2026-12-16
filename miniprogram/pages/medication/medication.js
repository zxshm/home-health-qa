/**
 * 用药建议和提醒 - 页面逻辑
 */
const app = getApp();

Page({
  data: {
    currentTab: 'plans',
    showMenu: false,
    searchKeyword: '',
    searchLoading: false,
    hasSearched: false,
    medicineInfo: null,
    plans: [],
    todaySchedules: [],
    todayDate: '',
    takenCount: 0,
    missedCount: 0,
    showAddModal: false,
    editingPlan: null,
    newPlan: {
      name: '',
      dose: '',
      unit: '',
      cycleDays: '',
      startDate: '',
      selectedTimes: [],
      timeDetails: {},
      notes: '',
      alarmOffset: 0  // 提醒提前分钟数
    },
    timeOptions: [
      { value: 'morning', label: '早餐', icon: '🌅', time: '07:00-08:00' },
      { value: 'noon', label: '午餐', icon: '☀️', time: '12:00-13:00' },
      { value: 'evening', label: '晚餐', icon: '🌆', time: '18:00-19:00' },
      { value: 'beforeSleep', label: '睡前', icon: '🌙', time: '21:00-22:00' },
      { value: 'custom', label: '自定义', icon: '⏰', time: '自定义时间' }
    ],
    timeOptionsMap: {
      'morning': '早餐',
      'noon': '午餐',
      'evening': '晚餐',
      'beforeSleep': '睡前',
      'custom': '自定义'
    },
    unitList: ['片', '粒', 'ml', 'g', 'mg', '滴', '包', '支', '颗', '贴'],
    unitIndex: 0,
    cycleUnitList: ['天', '周', '月', '疗程'],
    cycleUnitIndex: 0,
    cyclePlaceholder: '输入天数',
    // 提醒提前时间选项
    alarmOffsetList: [
      { value: 0, label: '准时提醒' },
      { value: 5, label: '提前5分钟' },
      { value: 10, label: '提前10分钟' },
      { value: 15, label: '提前15分钟' },
      { value: 30, label: '提前30分钟' }
    ],
    alarmOffsetIndex: 0,
    today: '',
    selectedTimeDetails: [],
    notesCharCount: 0,
    isCustomSelected: false,
    // 日历添加确认弹窗相关数据
    showCalendarConfirm: false,
    calendarPlan: null,
    calendarTotalTimes: [],
    calendarStartDate: null,
    calendarRepeatEndDate: null,
    calendarAlarmOffset: 0,
    calendarIsIOS: false,
    calendarCycleDays: 0,
    calendarCurrentTimeIdx: 0,
    calendarCurrentDay: 0,
    calendarTotalEvents: 0,
    calendarAddedCount: 0,
    batchMode: false
  },

  onLoad() {
    const today = this.formatDate(new Date());
    this.setData({
      today,
      todayDate: this.formatDateCN(new Date())
    });
    this.loadPlans();
    this.initReminderPermission();
  },

  onShow() {
    this.loadPlans();
    this.generateTodaySchedules();
  },

  formatDate(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const d = String(date.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  },

  formatDateCN(date) {
    const weekDays = ['日', '一', '二', '三', '四', '五', '六'];
    const m = date.getMonth() + 1;
    const d = date.getDate();
    const w = weekDays[date.getDay()];
    return `${m}月${d}日 星期${w}`;
  },

  switchTab(e) {
    const tab = e.currentTarget.dataset.tab;
    this.setData({ currentTab: tab });
    if (tab === 'schedule') {
      this.generateTodaySchedules();
    }
  },

  // ======== 药品查询 ========
  onSearchInput(e) {
    this.setData({ searchKeyword: e.detail.value });
  },

  quickSearch(e) {
    const keyword = e.currentTarget.dataset.keyword;
    this.setData({ searchKeyword: keyword }, () => {
      this.searchMedicine();
    });
  },

  searchMedicine() {
    const keyword = this.data.searchKeyword.trim();
    if (!keyword) {
      wx.showToast({ title: '请输入药品名称', icon: 'none' });
      return;
    }

    this.setData({ searchLoading: true, hasSearched: true });

    app.backendRequest({
      url: app.globalData.baseUrl + '/api/medicine/search',
      method: 'POST',
      data: { keyword },
      header: {
        'Content-Type': 'application/json'
      },
      success: (res) => {
        if (res.data.success) {
          this.setData({
            medicineInfo: res.data.info,
            searchLoading: false
          });
        } else {
          this.setData({
            medicineInfo: null,
            searchLoading: false
          });
          wx.showToast({
            title: res.data.error || '未找到药品信息',
            icon: 'none'
          });
        }
      },
      fail: () => {
        this.setData({ searchLoading: false });
        wx.showToast({
          title: '查询失败，请重试',
          icon: 'none'
        });
      }
    });
  },

  addToPlanFromSearch() {
    if (this.data.medicineInfo) {
      this.setData({
        showAddModal: true,
        'newPlan.name': this.data.medicineInfo.name
      });
    }
  },

  // ======== 用药计划管理 ========
  loadPlans() {
    const plans = wx.getStorageSync('medicationPlans') || [];
    plans.forEach(plan => {
      plan.progress = this.calculateProgress(plan);
      plan.takenDays = this.calculateTakenDays(plan);
      plan.totalDays = this.parseCycleDays(plan.cycle);
    });
    this.setData({ plans });
  },

  savePlans() {
    wx.setStorageSync('medicationPlans', this.data.plans);
  },

  calculateProgress(plan) {
    if (!plan.totalDays) return 0;
    return Math.min(100, Math.round((plan.takenDays / plan.totalDays) * 100));
  },

  calculateTakenDays(plan) {
    if (!plan.takenDates) return 0;
    return plan.takenDates.length;
  },

  parseCycleDays(cycle) {
    if (!cycle) return 0;
    const match = cycle.match(/(\d+)/);
    return match ? parseInt(match[1]) : 0;
  },

  // ======== 添加计划弹窗 ========
  showAddPlanModal() {
    const timeOptions = this.data.timeOptions.map(opt => ({
      ...opt,
      selected: false
    }));
    this.setData({
      showAddModal: true,
      editingPlan: null,
      newPlan: {
        name: '',
        dose: '',
        unit: '',
        cycleDays: '',
        cycleUnit: '天',
        startDate: this.data.today,
        selectedTimes: [],
        timeDetails: {},
        notes: '',
        alarmOffset: 0
      },
      selectedTimeDetails: [],
      unitIndex: 0,
      cycleUnitIndex: 0,
      notesCharCount: 0,
      isCustomSelected: false,
      cyclePlaceholder: '输入天数',
      timeOptions: timeOptions,
      alarmOffsetIndex: 0
    });
  },

  hideAddPlanModal() {
    this.setData({ showAddModal: false });
  },

  onPlanInput(e) {
    const field = e.currentTarget.dataset.field;
    const value = e.detail.value;
    this.setData({ [`newPlan.${field}`]: value });
    if (field === 'notes') {
      this.setData({ notesCharCount: (value || '').length });
    }
  },

  onUnitChange(e) {
    const units = this.data.unitList;
    this.setData({
      unitIndex: e.detail.value,
      'newPlan.unit': units[e.detail.value]
    });
  },

  onCycleUnitChange(e) {
    const units = this.data.cycleUnitList;
    const unit = units[e.detail.value];
    let placeholder = '输入天数';
    if (unit === '天') placeholder = '输入天数';
    else if (unit === '周') placeholder = '输入周数';
    else if (unit === '月') placeholder = '输入月数';
    else if (unit === '疗程') placeholder = '输入疗程数';
    this.setData({
      cycleUnitIndex: e.detail.value,
      'newPlan.cycleUnit': unit,
      cyclePlaceholder: placeholder
    });
  },

  onDateChange(e) {
    this.setData({ 'newPlan.startDate': e.detail.value });
  },

  // 选择提醒时间
  onAlarmOffsetChange(e) {
    const index = e.detail.value;
    const alarmOffsetList = this.data.alarmOffsetList;
    this.setData({
      alarmOffsetIndex: index,
      'newPlan.alarmOffset': alarmOffsetList[index].value
    });
  },

  // 切换时间选项
  toggleTime(e) {
    const value = e.currentTarget.dataset.value;
    let selectedTimes = [...(this.data.newPlan.selectedTimes || [])];
    let timeDetails = { ...this.data.newPlan.timeDetails };

    const index = selectedTimes.indexOf(value);
    if (index > -1) {
      selectedTimes.splice(index, 1);
      delete timeDetails[value];
    } else {
      selectedTimes.push(value);
      if (value !== 'custom' && value !== 'beforeSleep') {
        timeDetails[value] = { relation: 'after' };
      } else if (value === 'beforeSleep') {
        timeDetails[value] = { relation: 'sleep' };
      } else {
        timeDetails.custom = [''];
      }
    }

    const timeOptions = this.data.timeOptions.map(opt => ({
      ...opt,
      selected: selectedTimes.indexOf(opt.value) > -1
    }));

    this.setData({
      'newPlan.selectedTimes': selectedTimes,
      'newPlan.timeDetails': timeDetails,
      timeOptions: timeOptions,
      isCustomSelected: selectedTimes.indexOf('custom') > -1
    });

    this.updateSelectedTimeDetails(selectedTimes, timeDetails);
  },

  // 更新已选时间的详情列表（用于显示餐前/餐后选择）
  updateSelectedTimeDetails(selectedTimes, timeDetails) {
    const details = [];
    const iconMap = {
      'morning': '🌅',
      'noon': '☀️',
      'evening': '🌆',
      'beforeSleep': '🌙',
      'custom': '⏰'
    };
    const labelMap = {
      'morning': '早餐',
      'noon': '午餐',
      'evening': '晚餐',
      'beforeSleep': '睡前',
      'custom': '自定义'
    };

    (selectedTimes || []).forEach(key => {
      if (key !== 'custom') {
        details.push({
          key: key,
          icon: iconMap[key] || '',
          label: labelMap[key] || key,
          relation: timeDetails[key]?.relation || 'after'
        });
      }
    });

    this.setData({ selectedTimeDetails: details });
  },

  // 选择餐前/餐后
  selectRelation(e) {
    const { time, relation } = e.currentTarget.dataset;
    const timeDetails = { ...this.data.newPlan.timeDetails };
    timeDetails[time] = { relation };
    this.setData({ 'newPlan.timeDetails': timeDetails });

    this.updateSelectedTimeDetails(this.data.newPlan.selectedTimes, timeDetails);
  },

  // 添加自定义时间
  addCustomTime() {
    const timeDetails = { ...this.data.newPlan.timeDetails };
    const customTimes = timeDetails.custom || [];
    if (customTimes.length >= 5) {
      wx.showToast({ title: '最多添加5个时间', icon: 'none' });
      return;
    }
    timeDetails.custom = [...customTimes, ''];
    this.setData({ 'newPlan.timeDetails': timeDetails });
  },

  // 修改自定义时间
  onCustomTimeChange(e) {
    const index = e.currentTarget.dataset.index;
    const timeDetails = { ...this.data.newPlan.timeDetails };
    timeDetails.custom[index] = e.detail.value;
    this.setData({ 'newPlan.timeDetails': timeDetails });
  },

  // 删除自定义时间
  removeCustomTime(e) {
    const index = e.currentTarget.dataset.index;
    const timeDetails = { ...this.data.newPlan.timeDetails };
    timeDetails.custom = timeDetails.custom.filter((_, i) => i !== index);
    this.setData({ 'newPlan.timeDetails': timeDetails });
  },

  // 保存计划
  savePlan() {
    const plan = this.data.newPlan;

    if (!plan.name || !plan.name.trim()) {
      wx.showToast({ title: '请输入药品名称', icon: 'none' });
      return;
    }
    if (!plan.dose || !plan.dose.trim()) {
      wx.showToast({ title: '请输入剂量', icon: 'none' });
      return;
    }
    if (!plan.cycleDays || !plan.cycleDays.trim()) {
      wx.showToast({ title: '请输入用药周期', icon: 'none' });
      return;
    }
    if (!plan.selectedTimes || plan.selectedTimes.length === 0) {
      wx.showToast({ title: '请选择服药时间', icon: 'none' });
      return;
    }

    // 验证自定义时间是否都已填写
    if (plan.selectedTimes.indexOf('custom') > -1) {
      const customTimes = (plan.timeDetails.custom || []).filter(t => t && t.trim());
      if (customTimes.length === 0) {
        wx.showToast({ title: '请填写自定义时间', icon: 'none' });
        return;
      }
    }

    // 生成周期显示文本
    const cycleText = plan.cycleDays + (plan.cycleUnit || '天');

    // 生成时间显示文本
    const timeLabels = [];
    const selectedTimes = plan.selectedTimes || [];
    const timeDetails = plan.timeDetails || {};

    selectedTimes.forEach(timeKey => {
      if (timeKey === 'custom' && timeDetails.custom) {
        const customTimes = timeDetails.custom.filter(t => t);
        if (customTimes.length > 0) {
          timeLabels.push(`自定义(${customTimes.join('、')})`);
        }
      } else if (timeDetails[timeKey]) {
        const relation = timeDetails[timeKey].relation;
        if (timeKey === 'beforeSleep') {
          timeLabels.push('睡前');
        } else {
          const relText = relation === 'before' ? '前' : '后';
          const label = this.data.timeOptionsMap[timeKey];
          timeLabels.push(`${label}${relText}`);
        }
      }
    });

    const newPlanData = {
      id: this.data.editingPlan ? this.data.editingPlan.id : 'plan_' + Date.now(),
      name: plan.name.trim(),
      dose: plan.dose.trim(),
      unit: plan.unit || '',
      cycle: cycleText,
      startDate: plan.startDate || this.data.today,
      times: timeLabels.join('、'),
      selectedTimes: plan.selectedTimes,
      timeDetails: plan.timeDetails,
      notes: plan.notes || '',
      reminder: true,
      alarmOffset: plan.alarmOffset || 0,
      status: 'active',
      totalDays: parseInt(plan.cycleDays) || 0,
      takenDays: 0,
      takenDates: [],
      createdAt: new Date().toISOString()
    };

    let plans = [...this.data.plans];

    if (this.data.editingPlan) {
      const index = plans.findIndex(p => p.id === this.data.editingPlan.id);
      if (index > -1) {
        newPlanData.takenDays = plans[index].takenDays;
        newPlanData.takenDates = plans[index].takenDates;
        plans[index] = newPlanData;
      }
    } else {
      plans.push(newPlanData);
    }

    plans.forEach(p => {
      p.progress = this.calculateProgress(p);
    });

    this.setData({
      plans,
      showAddModal: false
    });

    this.savePlans();
    this.setupReminders(newPlanData);

    wx.showToast({
      title: this.data.editingPlan ? '修改成功' : '添加成功',
      icon: 'success'
    });
  },

  editPlan(e) {
    const planId = e.currentTarget.dataset.id;
    const plan = this.data.plans.find(p => p.id === planId);

    if (plan) {
      const cycleDays = this.parseCycleDays(plan.cycle);
      // 解析周期单位
      let cycleUnit = '天';
      const cycleMatch = plan.cycle && plan.cycle.match(/\d+(.*)/);
      if (cycleMatch && cycleMatch[1]) {
        cycleUnit = cycleMatch[1];
      }
      const cycleUnitIdx = this.data.cycleUnitList.indexOf(cycleUnit);
      // 设置对应的placeholder
      let cyclePlaceholder = '输入天数';
      if (cycleUnit === '天') cyclePlaceholder = '输入天数';
      else if (cycleUnit === '周') cyclePlaceholder = '输入周数';
      else if (cycleUnit === '月') cyclePlaceholder = '输入月数';
      else if (cycleUnit === '疗程') cyclePlaceholder = '输入疗程数';
      const unitIdx = this.data.unitList.indexOf(plan.unit);
      const selectedTimes = plan.selectedTimes || [];
      const timeOptions = this.data.timeOptions.map(opt => ({
        ...opt,
        selected: selectedTimes.indexOf(opt.value) > -1
      }));

      // 查找 alarmOffset 对应的索引
      const alarmOffset = plan.alarmOffset || 0;
      const alarmOffsetIdx = this.data.alarmOffsetList.findIndex(item => item.value === alarmOffset);

      this.setData({
        showAddModal: true,
        editingPlan: plan,
        newPlan: {
          name: plan.name,
          dose: plan.dose,
          unit: plan.unit || '',
          cycleDays: cycleDays > 0 ? String(cycleDays) : '',
          cycleUnit: cycleUnit,
          startDate: plan.startDate,
          selectedTimes: selectedTimes,
          timeDetails: plan.timeDetails || {},
          notes: plan.notes,
          alarmOffset: alarmOffset
        },
        unitIndex: unitIdx >= 0 ? unitIdx : 0,
        cycleUnitIndex: cycleUnitIdx >= 0 ? cycleUnitIdx : 0,
        cyclePlaceholder: cyclePlaceholder,
        notesCharCount: (plan.notes || '').length,
        isCustomSelected: selectedTimes.indexOf('custom') > -1,
        timeOptions: timeOptions,
        alarmOffsetIndex: alarmOffsetIdx >= 0 ? alarmOffsetIdx : 0
      });

      this.updateSelectedTimeDetails(selectedTimes, plan.timeDetails || {});
    }
  },

  deletePlan(e) {
    const planId = e.currentTarget.dataset.id;

    wx.showModal({
      title: '确认删除',
      content: '删除后无法恢复，确定要删除这个用药计划吗？',
      success: (res) => {
        if (res.confirm) {
          const plans = this.data.plans.filter(p => p.id !== planId);
          this.setData({ plans });
          this.savePlans();
          wx.showToast({ title: '已删除', icon: 'success' });
        }
      }
    });
  },

  toggleReminder(e) {
    const planId = e.currentTarget.dataset.id;
    const plan = this.data.plans.find(p => p.id === planId);

    if (!plan) return;

    const newReminderState = !plan.reminder;

    if (newReminderState) {
      // 打开提醒：询问是否添加日历事件
      wx.showModal({
        title: '开启提醒',
        content: '是否将此用药计划添加到系统日历？',
        confirmText: '添加',
        success: (res) => {
          // 先更新状态
          const plans = this.data.plans.map(p => {
            if (p.id === planId) {
              return { ...p, reminder: true };
            }
            return p;
          });
          this.setData({ plans });
          this.savePlans();

          if (res.confirm) {
            // 添加日历事件
            this.setupReminders({ ...plan, reminder: true });
          }
        }
      });
    } else {
      // 关闭提醒：提示用户日历事件需要手动删除
      wx.showModal({
        title: '关闭提醒',
        content: '日历中的提醒事件不会自动删除，需要您手动在系统日历中移除。确定关闭吗？',
        confirmText: '确定关闭',
        confirmColor: '#ef4444',
        success: (res) => {
          if (res.confirm) {
            const plans = this.data.plans.map(p => {
              if (p.id === planId) {
                return { ...p, reminder: false };
              }
              return p;
            });
            this.setData({ plans });
            this.savePlans();
          }
        }
      });
    }
  },

  // ======== 今日日程 ========
  getTimeValue(timeKey, relation) {
    const mealTimes = {
      'morning': { before: '07:00', after: '08:00' },
      'noon': { before: '11:30', after: '13:00' },
      'evening': { before: '17:30', after: '19:00' },
      'beforeSleep': { default: '22:00' }
    };

    if (timeKey === 'beforeSleep') return mealTimes.beforeSleep.default;
    if (mealTimes[timeKey] && relation) {
      return mealTimes[timeKey][relation] || mealTimes[timeKey].after;
    }
    return '08:00';
  },

  getPeriodName(timeKey, relation) {
    const periodMap = {
      'morning': { before: '早餐前', after: '早餐后' },
      'noon': { before: '午餐前', after: '午餐后' },
      'evening': { before: '晚餐前', after: '晚餐后' },
      'beforeSleep': '睡前',
      'custom': '自定义'
    };

    if (timeKey === 'beforeSleep') return periodMap.beforeSleep;
    if (timeKey === 'custom') return periodMap.custom;
    if (periodMap[timeKey] && relation) {
      return periodMap[timeKey][relation] || periodMap[timeKey].after;
    }
    return '';
  },

  generateTodaySchedules() {
    const schedules = [];
    const today = this.formatDate(new Date());
    let takenCount = 0;
    let missedCount = 0;
    const now = new Date();
    const currentHour = now.getHours();
    const currentMinute = now.getMinutes();
    const currentTimeValue = currentHour * 60 + currentMinute;

    this.data.plans.forEach(plan => {
      if (plan.status !== 'active') return;

      const startDate = new Date(plan.startDate);
      const daysPassed = Math.floor((new Date(today) - startDate) / (1000 * 60 * 60 * 24)) + 1;

      if (daysPassed < 1 || daysPassed > plan.totalDays) return;

      const selectedTimes = plan.selectedTimes || [];
      const timeDetails = plan.timeDetails || {};

      selectedTimes.forEach(timeKey => {
        if (timeKey === 'custom' && timeDetails.custom) {
          timeDetails.custom.forEach((customTime, idx) => {
            if (!customTime) return;

            const scheduleId = `SCH::${plan.id}::${today}::custom_${idx}`;
            const [hour, minute] = customTime.split(':').map(Number);
            const scheduleTimeValue = hour * 60 + minute;

            const taken = plan.takenDates && plan.takenDates.some(d =>
              d.date === today && d.time === `custom_${idx}`
            );

            const missed = !taken && (currentTimeValue - scheduleTimeValue > 60);

            if (taken) takenCount++;
            if (missed) missedCount++;

            schedules.push({
              id: scheduleId,
              planId: plan.id,
              name: plan.name,
              dose: plan.dose + (plan.unit || ''),
              time: customTime,
              period: '自定义',
              order: hour * 60 + minute,
              taken,
              missed,
              takenTime: taken ? plan.takenDates.find(d => d.date === today && d.time === `custom_${idx}`)?.takenTime : '',
              timeKey: `custom_${idx}`
            });
          });
        } else if (timeKey !== 'custom') {
          const relation = timeDetails[timeKey]?.relation || 'after';
          const timeValue = this.getTimeValue(timeKey, relation);
          const periodName = this.getPeriodName(timeKey, relation);

          const scheduleId = `SCH::${plan.id}::${today}::${timeKey}`;
          const [hour, minute] = timeValue.split(':').map(Number);
          const scheduleTimeValue = hour * 60 + minute;

          const taken = plan.takenDates && plan.takenDates.some(d =>
            d.date === today && d.time === timeKey
          );

          const missed = !taken && (currentTimeValue - scheduleTimeValue > 60);

          if (taken) takenCount++;
          if (missed) missedCount++;

          let order = scheduleTimeValue;
          if (timeKey === 'morning') order = scheduleTimeValue;
          else if (timeKey === 'noon') order = scheduleTimeValue + 500;
          else if (timeKey === 'evening') order = scheduleTimeValue + 1000;
          else if (timeKey === 'beforeSleep') order = scheduleTimeValue + 1500;

          schedules.push({
            id: scheduleId,
            planId: plan.id,
            name: plan.name,
            dose: plan.dose + (plan.unit || ''),
            time: timeValue,
            period: periodName,
            order: order,
            taken,
            missed,
            takenTime: taken ? plan.takenDates.find(d => d.date === today && d.time === timeKey)?.takenTime : '',
            timeKey: timeKey
          });
        }
      });
    });

    schedules.sort((a, b) => a.order - b.order);

    this.setData({
      todaySchedules: schedules,
      takenCount,
      missedCount
    });
  },

  markAsTaken(e) {
    const scheduleId = e.currentTarget.dataset.id;
    const today = this.formatDate(new Date());

    // 解析 scheduleId: SCH::planId::date::timeKey
    const parts = scheduleId.split('::');
    if (parts.length < 4) {
      console.error('无效的scheduleId:');
      return;
    }
    const planId = parts[1];
    const timeKey = parts[3];

    const now = new Date();
    const takenTime = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;

    const plans = this.data.plans.map(plan => {
      if (plan.id === planId) {
        const takenDates = plan.takenDates || [];
        if (!takenDates.some(d => d.date === today && d.time === timeKey)) {
          takenDates.push({ date: today, time: timeKey, timestamp: Date.now(), takenTime: takenTime });
        }
        return {
          ...plan,
          takenDates,
          takenDays: takenDates.length
        };
      }
      return plan;
    });

    this.setData({ plans });
    this.savePlans();
    this.generateTodaySchedules();

    wx.showToast({
      title: '已标记为服用',
      icon: 'success'
    });
  },

  unmarkTaken(e) {
    const scheduleId = e.currentTarget.dataset.id;
    const today = this.formatDate(new Date());

    // 解析 scheduleId: SCH::planId::date::timeKey
    const parts = scheduleId.split('::');
    if (parts.length < 4) {
      console.error('无效的scheduleId:');
      return;
    }
    const planId = parts[1];
    const timeKey = parts[3];

    const plans = this.data.plans.map(plan => {
      if (plan.id === planId) {
        const takenDates = (plan.takenDates || []).filter(d =>
          !(d.date === today && d.time === timeKey)
        );
        return { ...plan, takenDates, takenDays: takenDates.length };
      }
      return plan;
    });

    this.setData({ plans });
    this.savePlans();
    this.generateTodaySchedules();
    wx.showToast({ title: '已撤销', icon: 'none' });
  },

  viewMissedAdvice() {
    const missedItems = this.data.todaySchedules.filter(s => s.missed);
    if (missedItems.length > 0) {
      wx.showModal({
        title: '漏服建议',
        content: `您漏服了 ${missedItems.map(i => i.name).join('、')}，请先查看药品说明书中的漏服指引，或咨询医生、药师。请勿自行加倍服药。`,
        confirmText: '了解更多',
        success: (res) => {
          if (res.confirm) {
            this.setData({ currentTab: 'search' });
          }
        }
      });
    }
  },

  // ======== 提醒功能 ========
  initReminderPermission() {
    wx.getSetting({
      success: (res) => {
      }
    });
  },

  // 设置系统日历提醒
  setupReminders(plan) {
    if (!plan.reminder) return;

    const selectedTimes = plan.selectedTimes || [];
    const timeDetails = plan.timeDetails || {};
    const cycleDays = plan.totalDays || 7;
    const startDate = new Date(plan.startDate || this.data.today);
    const alarmOffset = plan.alarmOffset || 0;


    // 收集所有时间点
    const totalTimes = [];
    selectedTimes.forEach(timeKey => {
      if (timeKey === 'custom' && timeDetails.custom) {
        timeDetails.custom.forEach(customTime => {
          if (customTime) {
            totalTimes.push({ time: customTime, periodName: '自定义' });
          }
        });
      } else if (timeKey !== 'custom') {
        const relation = timeDetails[timeKey]?.relation || 'after';
        const timeValue = this.getTimeValue(timeKey, relation);
        const periodName = this.getPeriodName(timeKey, relation);
        totalTimes.push({ time: timeValue, periodName: periodName });
      }
    });

    if (totalTimes.length === 0) return;

    // 计算重复结束日期（最后一天的23:59:59）
    const repeatEndDate = new Date(startDate);
    repeatEndDate.setDate(repeatEndDate.getDate() + cycleDays - 1);
    repeatEndDate.setHours(23, 59, 59, 999);


    const systemInfo = wx.getSystemInfoSync();
    const isIOS = systemInfo.platform === 'ios';

    // 生成时间列表显示
    const timeListStr = totalTimes.map(t => `${t.time} (${t.periodName})`).join('\n');

    // 计算总共需要添加多少个日历事件
    const totalEvents = totalTimes.length * cycleDays;
    let contentMsg = `药品：${plan.name}\n剂量：${plan.dose}${plan.unit || ''}\n周期：${cycleDays} 天\n\n服药时间：\n${timeListStr}\n\n将为每个时间点创建 ${cycleDays} 天的日历提醒\n共 ${totalEvents} 个日程事件`;

    wx.showModal({
      title: '添加日历提醒',
      content: contentMsg,
      confirmText: '确认添加',
      cancelText: '取消',
      success: (res) => {
        if (res.confirm) {
          // 将日历数据暂存到页面data中，供用户点击按钮时使用
          this.setData({
            showCalendarConfirm: true,
            calendarPlan: plan,
            calendarTotalTimes: totalTimes,
            calendarStartDate: plan.startDate || this.data.today, // 存储字符串，不是 Date 对象
            calendarStartDateObj: startDate, // 同时存储 Date 对象用于计算
            calendarRepeatEndDateObj: repeatEndDate,
            calendarAlarmOffset: alarmOffset,
            calendarIsIOS: isIOS,
            calendarCycleDays: cycleDays,
            calendarCurrentTimeIdx: 0,
            calendarCurrentDay: 0,
            calendarTotalEvents: totalEvents,
            calendarAddedCount: 0,
            calendarCurrentEventDate: plan.startDate || this.data.today // 初始化当前显示的日期
          });
        }
      }
    });
  },

  // 关闭日历确认弹窗
  hideCalendarConfirm() {
    this.setData({
      showCalendarConfirm: false,
      calendarPlan: null,
      calendarTotalTimes: [],
      calendarTotalEvents: 0,
      calendarAddedCount: 0
    });
    wx.showToast({
      title: '已添加完成',
      icon: 'success'
    });
  },

  // 用户点击"添加下一个"按钮时触发（必须由用户手势触发）
  onAddNextCalendarTap() {
    const {
      calendarPlan,
      calendarTotalTimes,
      calendarStartDateObj,
      calendarRepeatEndDateObj,
      calendarAlarmOffset,
      calendarIsIOS,
      calendarCycleDays,
      calendarCurrentTimeIdx,
      calendarCurrentDay,
      calendarAddedCount,
      calendarTotalEvents
    } = this.data;

    if (!calendarPlan || calendarCurrentTimeIdx >= calendarTotalTimes.length) {
      this.hideCalendarConfirm();
      return;
    }

    const currentTime = calendarTotalTimes[calendarCurrentTimeIdx];
    const [hour, minute] = currentTime.time.split(':').map(Number);

    // 计算当前日期的事件时间
    const eventDate = new Date(calendarStartDateObj);
    eventDate.setDate(eventDate.getDate() + calendarCurrentDay);
    eventDate.setHours(hour, minute, 0, 0);

    const eventEndDate = new Date(eventDate);
    eventEndDate.setMinutes(eventEndDate.getMinutes() + 30);

    const eventData = {
      title: `💊 ${calendarPlan.name} - ${currentTime.periodName}`,
      startTime: Math.floor(eventDate.getTime() / 1000),
      endTime: Math.floor(eventEndDate.getTime() / 1000),
      description: `【服药提醒】\n药品：${calendarPlan.name}\n剂量：${calendarPlan.dose}${calendarPlan.unit || ''}\n服用时机：${currentTime.periodName}\n日期：${this.formatDate(eventDate)}\n备注：${calendarPlan.notes || '无'}`,
      alarm: true,
      alarmOffset: calendarAlarmOffset,
      success: () => {
        this.updateCalendarProgress(calendarAddedCount + 1);
        // 继续添加下一个
        this.moveToNextCalendarEvent();
      },
      fail: (err) => {
        console.error('❌ 日历事件添加失败:');
        // 即使失败也继续下一个
        this.updateCalendarProgress(calendarAddedCount + 1);
        this.moveToNextCalendarEvent();
      }
    };

    wx.addPhoneCalendar(eventData);
  },

  // 更新日历添加进度
  updateCalendarProgress(addedCount) {
    this.setData({
      calendarAddedCount: addedCount
    });
  },

  // 移动到下一个日历事件
  moveToNextCalendarEvent() {
    let {
      calendarCurrentTimeIdx,
      calendarCurrentDay,
      calendarCycleDays,
      calendarTotalTimes,
      calendarStartDateObj
    } = this.data;

    // 先增加天数
    calendarCurrentDay++;

    // 如果当前时间点的天数已用完，移动到下一个时间点
    if (calendarCurrentDay >= calendarCycleDays) {
      calendarCurrentDay = 0;
      calendarCurrentTimeIdx++;
    }

    // 如果所有时间点都添加完了，关闭弹窗
    if (calendarCurrentTimeIdx >= calendarTotalTimes.length) {
      this.hideCalendarConfirm();
      return;
    }

    // 计算当前要显示的日期
    const currentEventDate = new Date(calendarStartDateObj);
    currentEventDate.setDate(currentEventDate.getDate() + calendarCurrentDay);

    // 更新状态，等待用户下一次点击
    this.setData({
      calendarCurrentTimeIdx,
      calendarCurrentDay,
      calendarCurrentEventDate: this.formatDate(currentEventDate)
    });
  },

  // 一键添加所有日历事件（跳过确认，但仍然需要用户点击触发）
  onBatchAddCalendarTap() {
    const {
      calendarPlan,
      calendarTotalTimes,
      calendarStartDate,
      calendarRepeatEndDate,
      calendarAlarmOffset,
      calendarIsIOS,
      calendarCycleDays,
      calendarCurrentTimeIdx,
      calendarCurrentDay
    } = this.data;

    if (!calendarPlan) return;

    wx.showModal({
      title: '批量添加',
      content: `将为您添加剩余的所有日历事件\n每次点击添加一个，需要您多次点击确认。\n是否继续？`,
      confirmText: '继续',
      cancelText: '取消',
      success: (res) => {
        if (res.confirm) {
          // 更新提示文本
          this.setData({
            batchMode: true
          });
        }
      }
    });
  },

  // ======== 导航 ========
  goToHome() {
    wx.reLaunch({
      url: '/pages/index/index'
    });
  },

  toggleMenu() {
    this.setData({
      showMenu: !this.data.showMenu
    });
  },

  closeMenu() {
    this.setData({
      showMenu: false
    });
  },

  switchToFunction(e) {
    const targetMode = e.currentTarget.dataset.mode;
    const modeConfig = app.globalData.modeConfigs[targetMode];

    this.closeMenu();

    if (targetMode === 'medicine') {
      return;
    }

    if (targetMode === 'health') {
      wx.reLaunch({
        url: '/pages/health/health'
      });
      return;
    }

    wx.reLaunch({
      url: `/pages/chat/chat?mode=${targetMode}&name=${encodeURIComponent(modeConfig.name)}`
    });
  }
});
