'use strict';

// 本页内保留消息节点，切换时不用向模型重放回答或工具结果。
const threads = new Map();
let ephemeral = false;
function dropThread(id) {
    threads.delete(id);
    if (id) api('personal/chat/' + encodeURIComponent(id), undefined, 'DELETE').catch(() => {});
}
function discardThreads() {
    for (const id of threads.keys()) dropThread(id);
    if (ephemeral) dropThread(sid);
    ephemeral = false;
    drawThreads();
}
function drawThreads() {
    $('recents').hidden = !threads.size;
    $('recentList').replaceChildren();
    for (const [id,thread] of [...threads].reverse()) {
        const row = el('div','',id === sid ? 'current' : '');
        const pick = button(thread.title, () => switchThread(id));
        pick.title = thread.title;
        const remove = button('×', () => {
            if (busy || !confirm('删除这段对话？已保存的档案和计划不受影响。')) return;
            if (id === sid && !switchThread('')) return;
            dropThread(id);
            drawThreads();
        });
        remove.setAttribute('aria-label','删除对话');
        row.append(pick,remove);
        $('recentList').append(row);
    }
    document.querySelector('#recentList .current')?.scrollIntoView({block:'nearest'});
}
function rememberThread(question, result) {
    if (!threads.has(sid) && threads.size >= 8) dropThread(threads.keys().next().value);
    if (result.ephemeral) {
        threads.delete(sid);
        ephemeral = true;
    }
    if (!ephemeral && !threads.has(sid)) {
        threads.set(sid,{title:question.slice(0,48),nodes:[]});
    }
    drawThreads();
}
function switchThread(id) {
    if (busy) return false;
    if (id && id === sid) return true;
    if ($('question').value.trim() && !confirm('切换对话会清空未发出的文字，继续吗？')) return false;
    clearUploads();
    const previous = threads.get(sid);
    resetDue();
    if (previous) {
        previous.scope = selected();
        previous.nodes = [...$('messages').children];
        previous.top = $('scroll').scrollTop;
        previous.hint = $('question').placeholder;
    } else if (sid) dropThread(sid);
    sid = id;
    ephemeral = false;
    const current = threads.get(id);
    boxes.forEach(box=>box.checked=!!current?.scope?.includes(box.value));
    scopeTitle();
    $('messages').replaceChildren(...(current?.nodes || []));
    $('welcome').hidden = !!id;
    $('review').hidden = !$('messages').querySelector('.user[data-include]');
    $('question').value = '';
    $('question').placeholder = current?.hint || defaultHint;
    $('scroll').scrollTop = current?.top || 0;
    resizeQuestion();
    drawThreads();
    if (unlocked) refreshStatus();
    return true;
}
function responseTools(out,result,question) {
    const row = el('div','','replyActions');
    const text = [result.answer,...result.references.map(ref=>[ref.source,ref.question,ref.url].filter(Boolean).join(' · '))].join('\n');
    row.append(button('复制回答', async () => {
        try { await navigator.clipboard.writeText(text); notice('已复制回答和可用来源'); }
        catch { notice('未获剪贴板权限，请手动选择文字复制'); }
    }));
    if (question) row.append(button('修改问题',()=>prefill(question)));
    if (question && !result.ephemeral && !result.proposal && !result.changes && !result.refresh &&
        ['健康咨询','私人咨询','资料不足','未完成','文献片段','资料摘要'].includes(result.mode)) {
        row.append(button('重新回答',()=>{
            if (busy || uploads.length || $('question').value.trim()) return notice('请先处理未发出的内容');
            $('question').value=question;
            $('composer').requestSubmit();
        }));
    }
    if (result.mode === '健康周报') {
        row.append(button('导出周报', () => {
            if (!confirm('周报包含健康信息，将以明文保存在下载目录。继续吗？')) return;
            const lines = [text];
            for (const chart of result.charts) for (const series of chart.series) {
                lines.push('',chart.name+'（'+series.unit+'）');
                chart.dates.forEach((date,i)=>lines.push(date+'  '+(series.values[i] ?? '无记录')));
            }
            const a = el('a','');
            a.href = URL.createObjectURL(new Blob(['\uFEFF',lines.join('\n')],{type:'text/plain;charset=utf-8'}));
            a.download = '知安-健康周报.txt';
            a.click();
            setTimeout(()=>URL.revokeObjectURL(a.href),3000);
        }));
    }
    out.append(row);
}
$('weeklyNav').onclick = () => openProfile(() => {
    if (preference.mode === 'temporary' && !selected().length) {
        if ($('question').value.trim()) return notice('请先处理输入框里的文字');
        if (!confirm('仅本次在本机汇总测量和计划，不上传、不改动档案。生成周报吗？')) return;
        $('question').value = '请生成我的健康周报';
        $('composer').requestSubmit($('localWeek'));
        return;
    }
    quick('请生成我的健康周报');
});

// 服务端只返回非敏感配置，前端不回填密钥。
let modelInfo;
function modelLabel(name) {
    return name === 'qwen4-max' ? 'Qwen4 Max' : name;
}
function updateModel(info) {
    if (info) modelInfo = info;
    if (!modelInfo) return;
    const local = preference.mode === 'local' || !modelInfo.model_configured;
    if (preference.changed) {
        $('modelName').title = '模型服务已变化，点击输入框下的「仅本机」重新确认档案权限';
        document.querySelector('.dataNote').textContent = '模型服务已变化，已暂停联网。点击「仅本机」可重新确认档案权限。';
        $('modelName').textContent = '仅本机';
        return;
    }
    $('modelName').title = '';
    $('modelName').textContent = local ? '仅本机' : modelLabel(modelInfo.model);
    document.querySelector('.dataNote').textContent = local ?
        '内容仅在本机处理，不调用外部对话模型。' :
        '请隐去身份信息。提问和授权内容可能发送至模型服务。' + ($('literature').checked ? '补查文献时会向 Europe PMC 发送医学主题词。' : '');
}
let config, external = false, linking = false;
function panelMode(custom) {
    if (linking) return;
    external = custom;
    $('builtInPanel').hidden = custom;
    $('externalPanel').hidden = !custom;
    $('builtIn').setAttribute('aria-pressed',String(!custom));
    $('external').setAttribute('aria-pressed',String(custom));
    $('endpoint').required = $('modelId').required = custom;
    $('probeResult').textContent = '';
    $('useModel').textContent = custom ? '验证并启用' : '恢复默认';
    $('useModel').hidden = !custom && !config.custom;
    $('tryModel').hidden = !custom && config.default === '未配置';
    if (!custom) $('modelKey').value = '';
}
$('modelSettings').onclick = $('modelMenu').onclick = () => task(async () => {
    config = await api('connection');
    $('connected').textContent = (config.configured ? '当前连接 · '+modelLabel(config.name) : '尚未连接模型')
        + (preference.mode==='local' ? '（仅本机模式，已暂停模型调用）':'');
    $('defaultName').textContent = modelLabel(config.default);
    $('endpoint').value = config.url;
    $('modelId').value = config.custom ? config.name : '';
    panelMode(config.custom);
    $('connection').showModal();
});
$('builtIn').onclick = () => panelMode(false);
$('external').onclick = () => panelMode(true);
$('connection').onclose = () => { $('modelKey').value = ''; };
$('connection').oncancel = e => { if (linking) e.preventDefault(); };
$('linkModel').oninput = event => {
    $('probeResult').textContent = '';
    if (event.target === $('endpoint')) $('modelKey').value = '';
};
document.querySelectorAll('.presets button').forEach(button => button.onclick = () => {
    $('endpoint').value = 'http://127.0.0.1:' + button.dataset.port + '/v1';
    $('modelKey').value = $('probeResult').textContent = '';
    $('modelId').focus();
});
async function connect(apply) {
    if (linking || !$('linkModel').reportValidity()) return;
    if (apply && !confirm('切换后将清空本页对话并重载页面。已打开的其他页面需要刷新。确认切换吗？')) return;
    linking = true;
    const status = $('probeResult');
    status.className = '';
    status.textContent = '正在检查连接与工具调用…';
    const body = external ? {url:$('endpoint').value.trim(),name:$('modelId').value.trim(),key:$('modelKey').value.trim()} : {};
    body.action = external ? (apply?'apply':'test') : (apply?'reset':'test_default');
    body.confirmed = apply;
    const controls = $('connection').querySelectorAll('button,input');
    controls.forEach(node => node.disabled = true);
    try {
        const r = await api('connection',body);
        if (apply) {
            $('modelKey').value = '';
            location.reload();
            return;
        }
        status.className = 'ok';
        status.textContent = '工具调用验证通过 · '+(r.elapsed/1000).toFixed(2)+' 秒';
    } catch (error) {
        status.className = 'error';
        status.textContent = error.message;
    } finally {
        linking = false;
        controls.forEach(node => node.disabled = false);
    }
}
$('tryModel').onclick = () => connect(false);
$('linkModel').onsubmit = e => { e.preventDefault(); connect(true); };
