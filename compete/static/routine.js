'use strict';

// 只在解锁的当前页面计算到期状态，不通过心跳延长档案会话。
let plans = [], scheduled = null, alarm;
const minute = 60000;
const due = item => item.dueEpoch && Date.now() >= item.dueEpoch * 1000;
const pretty = text => text.replace('T', ' ');

function clearBoard() {
    clearTimeout(alarm);
    plans = [];
    scheduled = null;
    $('today').hidden = $('badge').hidden = true;
    for (const key of ['board','scheduleDialog','scanDialog']) $(key).close();
    for (const key of ['plans','chart','planTitle']) $(key).replaceChildren();
    $('statusText').textContent = '';
    $('scan').hidden = true;
    $('scheduleForm').reset();
}
function updateOptIn() {
    $('optIn').hidden = !!editing || $('kind').value !== 'plan';
    $('save').textContent = editing ? '确认修改' : !$('optIn').hidden && $('inThree').checked ?
        '确认保存并开启随访' : '确认保存';
}
$('kind').onchange = updateOptIn;
$('inThree').onchange = updateOptIn;

function updatePlans(items) {
    plans = items;
    refreshStatus();
}
function refreshStatus() {
    clearTimeout(alarm);
    if (!unlocked) return;
    const pending = plans.filter(due);
    const done = plans.filter(p => p.today).length;
    const upcoming = plans.filter(p => p.dueEpoch && !due(p)).sort((a,b) => a.dueEpoch - b.dueEpoch);
    $('today').hidden = !plans.length;
    $('badge').hidden = !pending.length;
    $('badge').textContent = String(pending.length);
    $('today').classList.toggle('ready', !!pending.length);
    $('statusTitle').textContent = pending.length ? '有 ' + pending.length + ' 项随访到期' : '我的健康';
    $('statusText').textContent = pending.length ? pending[0].prompt :
        (plans.length ? '今日已打卡 ' + done + ' / ' + plans.length : '从一项小计划开始，也可以先回顾测量记录') +
        (upcoming.length ? ' · 下次随访 ' + pretty(upcoming[0].due) : '');
    $('dashboard').textContent = pending.length ? '回应随访' : '计划与回顾';
    askDue(pending);
    if (upcoming.length) {
        const wait = Math.max(200, upcoming[0].dueEpoch * 1000 - Date.now() + 150);
        alarm = setTimeout(() => {
            refreshStatus();
            if ($('board').open) {
                for (const item of plans.filter(due)) {
                    const card = document.getElementById('plan-' + item.id);
                    if (card && !card.querySelector('textarea')) card.replaceWith(planCard(item));
                }
            }
        }, Math.min(wait, 24 * 60 * minute));
    }
}

function setMetrics(items) {
    $('metric').replaceChildren(...items.map(x => new Option(x.name, x.code)));
    $('metric').value = 'SLEEP';
}
async function week() {
    const code = $('metric').value;
    const chart = $('chart');
    chart.textContent = '正在读取…';
    const data = await api('personal/week/' + code);
    if ($('metric').value !== code || !unlocked) return;
    drawChart(chart,data);
}
function drawChart(chart,data) {
    chart.replaceChildren();
    if (!data.series.length) chart.append(el('p', '最近两周暂无' + data.name + '记录。'));
    for (const row of data.series) {
        const format = item => item.count ? item.average + ' ' + row.unit + '（' + item.count + ' 天）' : '暂无记录';
        chart.append(el('div', '近七天 ' + format(row.recent) + ' · 前七天 ' + format(row.previous)));
        const plot = el('div', '', 'plot');
        const max = Math.max(...row.values.filter(n => n !== null), 1);
        row.values.forEach((value,i) => {
            const col = el('div','');
            const bar = el('i','');
            bar.style.height = value === null ? '0' : Math.max(3, value / max * 60) + 'px';
            col.title = data.dates[i] + ' ' + (value === null ? '无记录' : value + ' ' + row.unit);
            col.append(el('span',value ?? '–'), bar, el('span',data.dates[i].slice(-2)));
            plot.append(col);
        });
        chart.append(plot, el('small', data.dates[0] + ' 至 ' + data.dates[13] + ' · 上方为日均值，下方为日期'));
    }
}
$('metric').onchange = () => task(week);
function openBoard() {
    task(async () => {
        await loadNotes();
        renderPlans();
        $('board').showModal();
        $('board').scrollTop = 0;
        await week();
    });
}
$('dashboard').onclick = openBoard;
$('leaveBoard').onclick = () => $('board').close();
$('addPlan').onclick = () => { $('board').close(); draft('plan'); };

function renderPlans() {
    $('plans').replaceChildren(...[...plans].sort((a,b) => Number(!!due(b)) - Number(!!due(a))).map(planCard));
    if (!plans.length) $('plans').append(el('p', '还没有计划。可以直接新建，或咨询后把回答整理为行动计划。'));
}
function update(item, data) {
    task(async () => {
        const result = await api('personal/memory/' + item.id, {confirmed:true, cycle:item.cycle, ...data}, 'PATCH');
        endProposal();
        if ($('scheduleDialog').open) {
            $('scheduleDialog').close();
            $('board').showModal();
        }
        await loadNotes();
        renderPlans();
        if (result.notice) notice(result.notice);
        else notice('已更新，下一次提问将使用最新记录');
    });
}
function planCard(item) {
    const card = el('article','');
    card.id = 'plan-' + item.id;
    const head = el('div','', 'row');
    head.append(el('strong',item.topic + '计划'), button(item.today ? '撤销今日打卡' : '今日打卡',
        () => update(item,{done:!item.today})));
    const dates = el('div','', 'strip');
    for (const day of item.dates) {
        const checked = item.days.includes(day);
        const dot = el('span',day.slice(5) + (checked ? ' ✓' : ''),checked ? 'done' : '');
        dot.title = day + (checked ? ' 已打卡' : ' 未记录');
        dates.append(dot);
    }
    card.append(head,el('div', item.text, 'fact'),dates,el('small',item.summary));
    if (due(item)) {
        const box = el('div','', 'feedback');
        const outcome = el('select','');
        outcome.setAttribute('aria-label','变化情况');
        for (const [key,label] of [['','请选择变化情况'],['better','有所改善'],['same','没有明显变化'],['worse','情况变差'],['unsure','还不确定']])
            outcome.add(new Option(label,key));
        const note = el('textarea','');
        note.rows = 2;
        note.maxLength = 240;
        note.placeholder = '补充感受（选填，最多 240 字）';
        const save = button('确认提交反馈', () => {
            if (!outcome.value) return notice('请先选择变化情况');
            update(item, {action:'review',outcome:outcome.value,note:note.value});
        });
        save.className = 'primary';
        box.append(el('strong',item.prompt),outcome,note,save,
            button('明天再问', () => update(item,{action:'snooze'})));
        card.append(box);
    }
    if (item.due) {
        card.append(el('small', (due(item) ? '已到期 ' : '下次随访 ') + pretty(item.due) +
            (item.adaptive && preference.follow ? ' · 随反馈调整' : item.repeat && !item.adaptive ? ' · 回应 ' + item.repeat + ' 天后再问' : ' · 单次')));
        if (!due(item)) card.append(button('导出日历', () => calendar(item)));
        card.append(button('取消随访', () => {
            if (confirm('停止这项随访？已记录的反馈会保留。导入过的日历需要单独删除。')) update(item,{action:'cancel'});
        }));
    }
    card.append(button(item.due ? '更改时间' : '安排随访', () => schedule(item)));
    if (item.reviews.length) {
        const last = item.reviews.at(-1);
        const panel = el('details','');
        panel.append(el('summary','反馈记录 · ' + item.reviews.length + ' 次'));
        for (const entry of [...item.reviews].reverse()) {
            panel.append(el('p', pretty(entry.at) + ' · ' + entry.label + ' · 当时近七天打卡 ' +
                entry.count + ' 天\n' + entry.note,'fact'));
        }
        card.append(el('p',last.guidance,'guidance'),panel,button('带着反馈继续咨询', () => {
            if (($('question').value || sid) && !confirm('开启新咨询并预填这项计划和最近一次反馈？不会自动发送。')) return;
            clearChat();
            $('board').close();
            $('question').value = '我在执行的计划是「' + item.text + '」。' + '最近一次自评' + last.label + '，当时近七天打卡 ' + last.count + ' 天。' +
                (last.note ? '补充感受：' + last.note : '') + '\n根据这些情况，接下来我可以怎样调整？';
            resizeQuestion();
            $('question').focus();
        }));
    }
    return card;
}
function schedule(item) {
    scheduled = item;
    $('planTitle').textContent = item.text;
    const start = new Date(Date.now() + 3 * 24 * 60 * minute);
    $('when').value = item.due && !due(item) ? item.due :
        new Date(start.getTime() - start.getTimezoneOffset()*minute).toISOString().slice(0,16);
    $('period').value = String(item.repeat);
    $('agree').checked = false;
    $('board').close();
    $('scheduleDialog').showModal();
}
$('scheduleForm').onsubmit = e => {
    e.preventDefault();
    update(scheduled,{action:'schedule',schedule:{consent:$('agree').checked,due:$('when').value,repeat:Number($('period').value)}});
};
$('backSchedule').onclick = () => $('scheduleDialog').close();
$('scheduleDialog').onclose = () => {
    if (unlocked && !$('board').open && !busy) $('board').showModal();
};
function calendar(item) {
    if (!confirm('只导出下次「健康回顾」的时间，不含计划和症状。请在日历中导入后核对提醒。')) return;
    const stamp = seconds => new Date(seconds*1000).toISOString().replace(/[-:]/g,'').slice(0,15)+'Z';
    const body = ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Home Health//Review//ZH',
        'BEGIN:VEVENT','UID:'+crypto.randomUUID()+'@localhost','DTSTAMP:'+stamp(Date.now()/1000),
        'DTSTART:'+stamp(item.dueEpoch),'DTEND:'+stamp(item.dueEpoch+600),'SUMMARY:健康回顾',
        'BEGIN:VALARM','ACTION:DISPLAY','DESCRIPTION:健康回顾','TRIGGER:PT0M','END:VALARM',
        'END:VEVENT','END:VCALENDAR',''].join('\r\n');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([body],{type:'text/calendar;charset=utf-8'}));
    link.download = 'health-review.ics';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href),1000);
}

$('scan').onclick = () => { $('files').close(); $('scanDialog').showModal(); };
$('closeScan').onclick = () => $('scanDialog').close();
$('scanDialog').onclose = () => {
    $('photo').value = $('scanned').value = $('drugName').value = $('scanState').textContent = '';
};
$('photo').onchange = () => task(async () => {
    const file = $('photo').files[0];
    if (!file) return;
    $('scanState').textContent = '正在本机识别…';
    $('scanned').value = $('drugName').value = '';
    const body = new FormData();
    body.append('image',file,'label');
    const response = await healthFetch('/api/ocr',{method:'POST',body});
    const result = await response.json();
    if (!$('scanDialog').open) return;
    $('scanState').textContent = result.success ? '文字可能识别错误。请对照包装核实，不要据此用药。' : result.error;
    $('scanned').value = result.text || '';
});
$('drugDraft').onclick = () => {
    const name = $('drugName').value.trim();
    if (!name) return notice('请先核对并填写药名');
    $('scanDialog').close();
    draft('drug',name);
};
task(async () => session(await api('profile')));
