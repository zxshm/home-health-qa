'use strict';

const $ = id => document.getElementById(id);
const boxes = [...document.querySelectorAll('#permissions input')];
const defaultHint = $('question').placeholder;
const selected = () => boxes.filter(x => x.checked).map(x => x.value);
let sid = '', unlocked = false, editing = '', busy = false, timer;

function el(tag, text, className = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = className;
    return node;
}
function button(title, handler) {
    const node = el('button', title);
    node.onclick = handler;
    return node;
}
function notice(message) {
    const bar = $('toast');
    (document.querySelector('dialog[open]') || document.body).append(bar);
    bar.textContent = message;
    bar.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => bar.hidden = true, 4200);
}
async function api(path, body, method = body ? 'POST' : 'GET') {
    const response = await healthFetch('/api/' + path, {
        method, headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '请求失败，请重试');
    return result;
}
async function task(fn) {
    if (busy) return;
    busy = true;
    const controls = [...document.querySelectorAll('input,button,select,textarea')];
    controls.forEach(x => x.disabled = true);
    try { await fn(); }
    catch (error) { notice(error.message); }
    finally { busy = false; controls.forEach(x => x.disabled = false); }
}
function clearChat(resetScope = true) {
    if (sid) api('personal/chat/' + sid, undefined, 'DELETE').catch(() => {});
    sid = '';
    $('messages').replaceChildren();
    $('review').hidden = true;
    $('brief').close();
    $('summary').value = '';
    $('question').placeholder = defaultHint;
    $('welcome').hidden = false;
    if (resetScope) {
        boxes.forEach(x => x.checked = false);
        $('question').value = '';
    }
    const count = selected().length;
    $('scope').textContent = count ? '已授权 ' + count + ' 类资料 · 更改' : '未授权个人资料 · 设置';
}
function draft(kind = 'habit', text = '', id = '') {
    editing = id;
    $('kind').value = kind;
    $('inThree').checked = false;
    updateOptIn();
    $('note').value = text;
    $('save').textContent = id ? '确认修改' : '确认保存';
    if (!$('drawer').open) $('drawer').showModal();
    $('drawer').scrollTop = 0;
    $('note').focus();
}
async function loadNotes() {
    const {items} = await api('personal/memory');
    updatePlans(items.filter(item => item.kind === 'plan'));
    $('list').replaceChildren();
    for (const option of $('kind').options) {
        $('count-' + option.value).textContent = items.filter(i => i.kind === option.value).length + ' 条';
    }
    for (const item of items) {
        const card = el('article', '');
        const label = [...$('kind').options].find(o => o.value === item.kind).text;
        card.append(el('strong', label + ' · ' + item.date), el('div', item.text));
        if (item.kind === 'plan') {
            card.append(el('small', item.summary),
                button(item.pending ? '回应随访' : '计划与随访', () => { $('drawer').close(); openBoard(); }),
                button(item.today ? '撤销今日打卡' : '今天已完成', () => change(item.id, 'PATCH', {done: !item.today})));
        }
        card.append(button('编辑', () => draft(item.kind, item.text, item.id)),
            button('删除', () => change(item.id, 'DELETE', {})));
        $('list').append(card);
    }
}
function change(id, method, body) {
    if (method === 'DELETE' && !confirm('删除这条记忆并清空当前咨询？')) return;
    task(async () => {
        await api('personal/memory' + (id ? '/' + id : ''), {...body, confirmed:true}, method);
        clearChat();
        draft();
        await loadNotes();
        notice('已更新。请在咨询前选择可用的资料。');
    });
}
async function session(state) {
    clearChat();
    unlocked = state.unlocked;
    $('list').replaceChildren();
    clearBoard();
    $('drawer').close();
    $('note').value = $('account').value = $('password').value = '';
    $('login').hidden = unlocked;
    $('lock').hidden = $('permissions').hidden = !unlocked;
    $('access').textContent = unlocked ? '已解锁 · 按需勾选，直到本次咨询结束。' : '可直接提问。解锁档案后，才能使用自己的记录。';
    if (unlocked) {
        setMetrics(state.catalog || (await api('profile')).catalog);
        await loadNotes();
        const info = await api('health');
        $('scan').hidden = !info.ocr_status?.is_ready;
    }
}
$('login').onsubmit = event => {
    event.preventDefault();
    const body = {action:event.submitter.value, name:$('account').value, password:$('password').value};
    $('password').value = '';
    task(async () => session(await api('profile', body)));
};
$('lock').onclick = () => task(async () => session(await api('profile', {action:'lock'})));
$('fresh').onclick = () => clearChat();
$('permissions').onchange = () => clearChat(false);
$('manage').onclick = () => draft();
$('cancel').onclick = () => draft();
$('close').onclick = () => $('drawer').close();
$('drawer').onclose = () => { $('note').value = ''; editing = ''; };
$('editor').onsubmit = event => {
    event.preventDefault();
    const data = {kind:$('kind').value, text:$('note').value};
    if (!editing && data.kind === 'plan' && $('inThree').checked) {
        data.schedule = {consent:true, afterDays:3, repeat:0};
    }
    change(editing, editing ? 'PUT' : 'POST', data);
};
$('space').onclick = $('scope').onclick = () => {
    $('side').classList.add('open');
    (unlocked ? boxes[0] : $('account')).focus();
};
$('closeSide').onclick = () => $('side').classList.remove('open');
for (const idea of $('ideas').children) {
    idea.onclick = () => {
        $('question').value = idea.lastChild.textContent;
        $('question').focus();
    };
}
function countSummary() {
    const length = $('summary').value.trim().length;
    $('size').textContent = unlocked ? length + ' / 400 字' : '草稿仅在本页显示，解锁后可保存。';
    $('keep').hidden = !unlocked;
    $('keep').disabled = !length || length > 400;
}
$('review').onclick = () => {
    const items = document.querySelectorAll('#messages .user[data-include]');
    $('summary').value = [...items].map(item => item.textContent).join('\n');
    countSummary();
    $('brief').showModal();
};
$('summary').oninput = countSummary;
$('dismiss').onclick = () => $('brief').close();
$('brief').onclose = () => { $('summary').value = ''; };
$('keep').onclick = () => {
    const text = $('summary').value.trim();
    $('brief').close();
    draft('past', text);
};
function show(result, question) {
    const out = $('messages');
    const mode = el('div', result.mode, 'mode');
    out.append(mode);
    if (result.trace.length) {
        const steps = el('div', '', 'steps');
        for (const label of result.trace) steps.append(el('span', label));
        out.append(steps);
    }
    out.append(el('div', result.answer, 'answer'));
    $('question').placeholder = result.followup || defaultHint;
    if (result.facts.length) {
        const panel = el('details', '');
        panel.append(el('summary', '个人资料 · ' + result.facts.length + ' 条，自述或测量记录'));
        for (const fact of result.facts) panel.append(el('div', fact, 'fact'));
        out.append(panel);
    }
    for (const ref of result.references) {
        const panel = el('details', '');
        panel.append(el('summary', (ref.source || '相关科普') + ' · ' + ref.question), el('p', ref.answer));
        const link = el('a', ref.url ? '打开来源网站 ↗' : '本地资料');
        if (/^https?:\/\//i.test(ref.url)) {
            link.href = ref.url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
        }
        panel.append(link);
        out.append(panel);
    }
    if (result.draft && unlocked) {
        out.append(button('核对并保存记忆', () => draft(result.draft.kind, result.draft.text)));
    } else if (unlocked && !['紧急提示','对象核对'].includes(result.mode)) {
        out.append(button('记住这次提问', () => draft('past', question)),
            button('记录一条习惯', () => draft('habit', question)));
        if (!['用药核对','记录核对','活动限制核对','睡眠呼吸核对','资料不足','本机周回顾'].includes(result.mode)) {
            out.append(button('整理为行动计划', () => draft('plan', result.answer)));
            if (question.length <= 370) out.append(button('安排 3 天后回访', () => {
                draft('plan', '回顾变化 · ' + question);
                $('inThree').checked = true;
                updateOptIn();
            }));
        }
    }
    mode.scrollIntoView({block:'start'});
}
$('question').onkeydown = event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        $('composer').requestSubmit();
    }
};
$('composer').onsubmit = event => {
    event.preventDefault();
    const question = $('question').value.trim();
    if (!question || busy) return;
    task(async () => {
        $('welcome').hidden = true;
        const pending = el('p', '正在核对问题与可用资料…');
        const bubble = el('div', question, 'user');
        $('messages').append(bubble, pending);
        pending.scrollIntoView();
        $('question').value = '';
        try {
            const result = await api('personal/chat', {question, scope:selected(), session_id:sid});
            sid = result.session_id;
            if (!result.draft && !['对象核对','紧急提示'].includes(result.mode)) {
                bubble.dataset.include = 'true';
                $('review').hidden = false;
            }
            show(result, question);
        } catch (error) {
            bubble.remove();
            $('question').value = question;
            throw error;
        } finally { pending.remove(); }
    });
};
// 初始化放在随访脚本底部，确保组件全部就绪。
