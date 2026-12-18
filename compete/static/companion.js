'use strict';

const modes = {local:'仅本机', private:'结合档案', temporary:'临时咨询'};
let preference = {mode:'temporary'}, reviewTarget = null, currentDue = '', metrics = [];
// 只在浏览器记住文献检索开关，不写入提问、档案或检索词。
try { $('literature').checked = localStorage.getItem('pubmed') !== 'off'; } catch {}
$('literature').onchange = () => {
    try { localStorage.setItem('pubmed', $('literature').checked ? 'on' : 'off'); }
    catch { notice('当前浏览器只在本页保留此偏好'); }
    updateModel();
};
function describe() {
    const mode = $('consultMode').value;
    $('literatureOptions').hidden = mode === 'local';
    $('autoSettings').hidden = mode === 'temporary';
    const service = preference.host ? '提问和相关内容会发至 ' + preference.host + '。' : '当前未接入外部模型。';
    $('explain').textContent = mode === 'local' ?
        '使用运行此服务的设备处理资料和问题，可查记录、科普和趋势，联网专项咨询关闭。' :
        (mode === 'private' ? '按问题查找相关记录和记忆。' : '不自动读取或写入个人档案。') + service;
}
function scopeTitle() {
    const count = selected().length;
    updateModel();
    $('scopeText').textContent = count ? '限定 ' + count + ' 类' : modes[preference.mode];
    $('scope').classList.toggle('selected', !!count || preference.mode !== 'temporary');

    if (unlocked) $('profileHint').textContent = modes[preference.mode] + ' · 偏好';
}
function configure(data) {
    preference = data;
    $('consultMode').value = data.mode;
    $('learn').checked = !data.configured || !!data.learn;
    $('follow').checked = !data.configured || !!data.follow;
    $('desktopBox').hidden = !data.desktopAvailable;
    $('desktop').checked = !!data.desktop;
    $('queueState').textContent = data.queue === 'error' ? '同步失败，请重新保存偏好。' :
        data.desktop && data.queue ? '已核对 ' + data.queue + ' 个待提醒时间' : '';
    $('limited').open = false;
    $('choices').hidden = !unlocked;
    $('access').textContent = unlocked ? (data.changed ? '模型服务地址已变化，已切换到本机处理。' :
        '偏好随档案加密保存，可随时修改。保存后新开对话。') : '直接提问，或解锁档案后选择「结合档案」。';
    describe();
    scopeTitle();
}
$('consultMode').onchange = describe;
$('saveMode').onclick = () => task(async () => {
    const data = await api('personal/settings', {confirmed:true,mode:$('consultMode').value,
        learn:$('learn').checked,follow:$('follow').checked,
        ...(preference.desktopAvailable ? {desktop:$('desktop').checked} : {})});
    boxes.forEach(x => x.checked = false);
    clearChat(false);
    configure(data);
    $('side').close();
    await loadNotes();
    if (data.queue !== 'error') notice('已保存 · ' + modes[data.mode] + (data.queue && data.desktop ? ' · 系统提醒 ' + data.queue + ' 项' : ''));
});
function endProposal() {
    for (const node of document.querySelectorAll('.offer .actions')) node.remove();
}
function quick(text) {
    if (busy || $('question').value.trim()) return notice('请先处理输入框里的文字');
    $('question').value = text;
    $('composer').requestSubmit();
}
function renderExtras(out,result) {
    for (const data of result.charts || []) {
        const graph = el('section','','weekly');
        graph.append(el('strong',data.name));
        const chart = el('div','');
        graph.append(chart);
        if (result.mode === '健康周报') {
            graph.append(button('继续分析'+data.name, () => prefill('请结合我的'+data.name+'记录，解释两周的变化、可能影响比较的因素，以及下周可以做的一件事。')));
        }
        drawChart(chart,data);
        out.append(graph);
    }
    for (const item of result.changes || []) {
        const row = el('div','','saved');
        row.append(el('small',item.label), el('span',item.text || ''));
        if (item.id) row.append(button('撤销', () => task(async () => {
            await api('personal/undo',{id:item.id,stamp:item.stamp,confirmed:true});
            row.replaceChildren(el('small','已撤销本次保存'));
            endProposal();
            await loadNotes();
        })));
        out.append(row);
    }
    const p = result.proposal;
    if (!p) return;
    const plan = p.kind === 'plan';
    const label = p.kind === 'reminder' ? '定时任务' : p.kind === 'operation' ? '计划操作' : p.kind === 'clinical' ? '多条健康自述' : p.kind === 'adjust' ? '计划修改' : p.kind === 'measurement' ? '测量值' : [...$('kind').options].find(o => o.value === p.kind)?.text || '操作';
    const box = el('section','','offer');
    box.append(el('strong',plan ? p.topic + ' · 建议下一步' : '核对' + label),el('p',p.text));
    if (p.kind === 'clinical') box.querySelector('p').style.whiteSpace = 'pre-line';
    if (p.prompt && (p.follow || !plan)) box.append(el('small','下次想问你 · ' + p.prompt));
    if (plan) box.append(el('small',p.follow ? '采纳后 ' + p.days + ' 天再问你，根据反馈调整。' : '采纳后只保存计划。'));
    const actions = el('div','','actions');
    actions.append(button(plan ? '按这个来' : p.action === 'delete' ? '确认删除' : p.action || p.kind === 'operation' ? '确认变更' : '确认保存', () => quick(plan ? '按这个来' : '确认保存')),
        button('先不了', () => quick('先不了')), el('small','也可以直接回复“好”'));
    box.append(actions);
    out.append(box);
}
function resetDue() {
    currentDue = '';
    reviewTarget = null;
    document.querySelectorAll('.checkin').forEach(node => node.remove());
    if (!$('messages').childElementCount) $('welcome').hidden = false;
}
async function askDue(pending) {
    const key = pending.map(p => p.cycle).join(',');
    if (!key || preference.mode === 'temporary' || selected().length) return resetDue();
    if (currentDue === key) return;
    resetDue();
    currentDue = key;
    try {
        const {due} = await api('personal/due');
        if (!unlocked || currentDue !== key || !due.length) return;
        $('welcome').hidden = true;
        for (const item of due) {
            const block = el('section','','checkin');
            block.append(el('strong',item.topic + ' · 到时间回顾了'),el('small',item.summary));
            for (const line of item.stats) block.append(el('small',line));
            block.append(el('p',item.question));
            const choose = () => {
                reviewTarget = item;
                $('question').placeholder = '说说' + item.topic + '方面的变化…';
                $('question').focus();
            };
            block.append(button('说说变化',choose), button('明天再问',() => { choose(); quick('明天再问我'); }));
            $('messages').append(block);
            if (!$('question').value) block.scrollIntoView({block:'nearest'});
        }
    } catch (error) {
        currentDue = '';
        notice(error.message);
    }
}
async function sendTurn(question,pending,local_week) {
    const request_id = crypto.randomUUID();
    const body = {question,literature:$('literature').checked,scope:selected(),session_id:sid,assistant:true,request_id,local_week,mode:preference.mode};
    if (reviewTarget) Object.assign(body,{review:reviewTarget.id,cycle:reviewTarget.cycle});
    const log = el('details','','live');
    log.open = true;
    log.append(el('summary','正在查阅相关资料…'),el('ol',''));
    const stop = button('停止',async () => {
        stop.disabled = true;
        try {
            await api('personal/progress/'+request_id,undefined,'DELETE');
            stop.textContent = '已请求停止';
            log.firstChild.textContent = '正在等待当前调用结束，不再执行后续步骤';
        } catch (error) { stop.disabled = false; notice(error.message); }
    });
    stop.title = '阻止后续步骤，已发出的请求可能计费';
    pending.replaceChildren(log,stop);
    let polling = false;
    const watch = setInterval(async () => {
        if (polling) return;
        polling = true;
        try {
            const {steps} = await api('personal/progress/' + request_id);
            if (steps.length && pending.isConnected && !stop.disabled) {
                log.firstChild.textContent = '正在处理 · ' + steps.length + ' 步';
                log.lastChild.replaceChildren(...steps.map(text => el('li',text)));
                if ($('scroll').scrollHeight - $('scroll').scrollTop - $('scroll').clientHeight < 160)
                    pending.scrollIntoView({block:'nearest'});
            }
        } catch { /* 发送结果由主请求处理 */ } finally { polling = false; }
    }, 850);
    try {
        const result = await api('personal/chat',body);
        if (result.queue === 'error') result.trace.push('系统提醒未同步，请检查设置后重试');
        else if (result.queue && preference.desktop) result.trace.push('Windows 系统队列已核对 · ' + result.queue + ' 个待提醒时间');
        reviewTarget = null;
        endProposal();
        return result;
    } finally { clearInterval(watch); }
}
$('readReport').onclick = () => { $('files').close(); $('reportScan').showModal(); };
$('reportScan').onclose = () => {
    $('rawLines').textContent = '';
    $('reportRaw').hidden = true;
    $('reportRaw').open = false;
    $('reportRows').value = $('reportImage').value = $('reportState').textContent = '';
};
$('reportImage').onchange = () => task(async () => {
    const file = $('reportImage').files[0];
    if (!file) return;
    $('reportRows').value = '';
    $('reportState').textContent = '正在本机识别…';
    const body = new FormData();
    $('reportRaw').hidden = true;
    body.append('image',file,'report');
    body.append('purpose','report');
    const result = await (await healthFetch('/api/ocr',{method:'POST',body})).json();
    if (!result.success) throw new Error(result.error);
    const {rows} = await api('report/preview',{text:result.text});
    if (!$('reportScan').open) return;
    $('reportState').textContent = rows.length ? '识别到 ' + rows.length + ' 项，请对照原件核对单位及数值。' : '没有识别到可靠的单项数值。请手动填写指标、数值和单位。';
    $('rawLines').textContent = result.original || result.text;
    $('reportRaw').hidden = false;
    $('reportRaw').open = !rows.length || !!result.retried;
    if (result.retried) $('reportState').textContent += ' 整行重读补全了 ' + result.retried + ' 项单位，务必核对原图。';
    $('reportRows').value = rows.map(r => metrics.find(m => m.code === r.code)?.name + ' ' + r.value + ' ' + r.unit).join('\n');
});
$('askReport').onclick = () => {
    const values = $('reportRows').value.trim();
    if (!values || values.length > 750) return notice('请核实并保留 1 至 750 字');
    $('reportScan').close();
    prefill('请结合已有记录解释这些报告指标\n' + values);
};
