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
    const queue = response.headers.get('X-Review-Queue');
    if (queue !== null) {
        result.queue = queue;
        if (queue === 'error') notice('档案已保留，但系统提醒未同步。请检查 Windows 通知并重新保存偏好。');
        else if (typeof preference !== 'undefined') preference.queue = queue;
    }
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
    discardThreads();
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
    resetDue();
    scopeTitle();
    if (unlocked && resetScope) refreshStatus();
    resizeQuestion();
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
    const {items,serverTime} = await api('personal/memory');
    await refreshJobs();
    updatePlans(items.filter(item => item.kind === 'plan'));
    $('list').replaceChildren();
    for (const option of $('kind').options) {
        $('count-' + option.value).textContent = items.filter(i => i.kind === option.value).length + ' 条';
    }
    for (const item of items) {
        const card = el('article', '');
        const label = [...$('kind').options].find(o => o.value === item.kind).text;
        card.append(el('strong', [label,item.date,item.source,item.expires && (item.expires < serverTime.slice(0,10) ? '已失效 ' : '有效至 ') + item.expires].filter(Boolean).join(' · ')), el('div', item.text));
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
    if (method === 'DELETE' && !confirm('删除这条记忆？此前的对话文字仍在当前页面。')) return;
    task(async () => {
        await api('personal/memory' + (id ? '/' + id : ''), {...body, confirmed:true}, method);
        endProposal();
        draft();
        await loadNotes();
        notice('已更新。下一次提问会重新查阅资料。');
    });
}
async function session(state) {
    clearAgent();
    unlocked = false;
    clearChat();
    unlocked = state.unlocked;
    $('list').replaceChildren();
    clearBoard();
    $('drawer').close();
    $('note').value = $('account').value = $('password').value = '';
    $('login').hidden = unlocked;
    $('profileName').textContent = unlocked ? '个人档案' : '访客模式';
    $('profileHint').textContent = unlocked ? '已解锁 · 设置授权' : '解锁或新建档案';
    $('sideTitle').textContent = unlocked ? '档案与偏好' : '个人档案';
    $('lock').hidden = $('permissions').hidden = !unlocked;
    metrics = state.catalog || (await api('profile')).catalog;
    configure(unlocked ? await api('personal/settings') : {mode:'temporary'});
    if (unlocked) {
        setMetrics(metrics);
        await loadNotes();
    }
    const info = await api('health');
    updateModel(info);
    $('readReport').hidden = !info.ocr_status?.is_ready;
    $('scan').hidden = !unlocked || $('readReport').hidden;
}
$('login').onsubmit = event => {
    event.preventDefault();
    const body = {action:event.submitter.value, name:$('account').value, password:$('password').value};
    $('password').value = '';
    task(async () => {
        const next = afterLogin, unsent = $('question').value;
        await session(await api('profile', body));
        $('question').value = unsent;
        resizeQuestion();
        if (next || preference.configured) $('side').close();
        if (next) setTimeout(next, 0);
    });
};
$('lock').onclick = () => task(async () => session(await api('profile', {action:'lock'})));
$('fresh').onclick = $('newMobile').onclick = () => {
    if (!switchThread('')) return;
    $('question').focus();
};
$('permissions').onchange = () => { clearChat(false); refreshStatus(); };
$('manage').onclick = () => { $('side').close(); draft(); };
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
const promptGroups = [
    ['最近总是半夜醒来，白天犯困怎么办？','在家测血压，有哪些容易忽略的细节？','平时久坐，怎么开始一个能坚持的运动计划？'],
    ['睡眠日记需要记录哪些内容？','最近经常头疼，就诊前应该记录什么？','买食品时，怎么看营养标签里的钠含量？'],
    ['晚上喝咖啡会影响睡眠吗？','运动时怎么判断强度是否合适？','我想减脂，帮我安排一周的运动和饮食。']
];
let group = 0;
function refreshIdeas() {
    [...$('ideas').children].forEach((item,i) => {
        const labels = [['睡眠改善','血压测量','日常运动'],['睡眠记录','就诊准备','饮食营养'],['咖啡与睡眠','运动强度','体重管理']];
        const text = promptGroups[group][i];
        item.children[1].replaceChildren(el('b',labels[group][i]),el('span',text));
        item.onclick = () => prefill(text);
    });
}
refreshIdeas();
$('shuffle').onclick = () => { group = (group + 1) % promptGroups.length; refreshIdeas(); };
const narrow = matchMedia('(max-width: 800px)');
function rail(open) {
    document.body.classList.toggle('compact', !open && !narrow.matches);
    document.body.classList.toggle('flyout', open && narrow.matches);
    $('veil').hidden = !open || !narrow.matches;
    $('rail').inert = !open;
    document.querySelector('main').inert = !$('veil').hidden;
    $('toggle').setAttribute('aria-expanded', String(open));
}
function closeMenu() {
    if (narrow.matches) rail(false);
}
rail(!narrow.matches);
narrow.onchange = () => rail(!narrow.matches);
$('toggle').onclick = () => {
    rail($('rail').inert);
    if (!$('veil').hidden) $('hideRail').focus();
};
$('hideRail').onclick = $('veil').onclick = closeMenu;
document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('veil').hidden) { closeMenu(); $('toggle').focus(); }
});
$('rail').addEventListener('click', e => {
    if (e.target.closest('a,button')) closeMenu();
},true);
function resizeQuestion() {
    const field = $('question');
    field.style.height = 'auto';
    field.style.height = Math.min(156,field.scrollHeight) + 'px';
}
$('question').oninput = resizeQuestion;
function prefill(text) {
    const field = $('question');
    if (field.value.trim() && !confirm('用新问题替换还没发出的文字？')) return;
    field.value = text;
    resizeQuestion();
    field.focus();
}
document.querySelectorAll('[data-seed]').forEach(node => node.onclick = () => prefill(node.dataset.seed));
document.querySelectorAll('[data-close]').forEach(node => node.onclick = () => node.closest('dialog').close());
$('chatHome').onclick = () => $('question').focus();
$('privacy').onclick = () => $('policy').showModal();
$('more').onclick = () => $('tools').showModal();
$('attach').onclick = () => $('files').showModal();
$('files').querySelector('a').onclick = () => $('files').close();
let afterLogin;
function openProfile(next) {
    if (next && unlocked) return next();
    afterLogin = next;
    $('side').showModal();
    (unlocked ? $('consultMode') : $('account')).focus();
}
$('plansNav').onclick = () => openProfile(openBoard);
$('memoryNav').onclick = () => openProfile(() => draft());
$('addMemory').onclick = () => { $('files').close(); $('memoryNav').click(); };
$('space').onclick = $('scope').onclick = () => { configure(preference); openProfile(); };
$('done').onclick = $('closeSide').onclick = () => $('side').close();
$('side').onclose = () => { $('password').value = ''; afterLogin = null; };
function todayLabel() {
    const now = new Date();
    const h = now.getHours();
    const greeting = h < 6 ? '夜深了' : h < 12 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
    $('date').textContent = greeting + '  ·  ' + (now.getMonth()+1) + '月' + now.getDate() + '日  星期' + '日一二三四五六'[now.getDay()];
    document.querySelector('.date use').setAttribute('href', h < 6 || h >= 18 ? '#i-moon' : '#i-sun');
}
todayLabel();
document.addEventListener('visibilitychange',todayLabel);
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
function answerBlock(text) {
    // 仅识别逐行列举的条目，模型和用户文字始终按纯文本处理。
    const block = el('div', '', 'answer');
    let list;
    for (const line of text.split('\n')) {
        const bullet = line.match(/^\s*[-*•]\s+(.+)/);
        if (bullet) {
            if (!list) {
                list = el('ul', '');
                block.append(list);
            }
            list.append(el('li', bullet[1].trimEnd()));
        } else {
            list = null;
            if (line.trim()) block.append(el('p', line.trimEnd()));
        }
    }
    return block;
}
function show(result, question) {
    const out = $('messages');
    const mode = el('div', result.mode, 'mode');
    if (result.mode === '紧急提示') mode.classList.add('urgent');
    out.append(mode);
    if (result.trace.length) {
        const steps = el('details', '', 'steps');
        steps.append(el('summary', '查看查询过程 · ' + result.trace.length + ' 项'));
        for (const label of result.trace) steps.append(el('span', label));
        if (result.usage) steps.append(el('small', '模型调用 ' + result.usage.calls + ' 次' + (result.usage.tokens ? ' · ' + result.usage.tokens + ' tokens' : '')));
        out.append(steps);
    }
    out.append(answerBlock(result.answer));
    $('question').placeholder = result.followup || defaultHint;
    if (result.facts.length) {
        const panel = el('details', '');
        panel.append(el('summary', '个人资料 · ' + result.facts.length + ' 条，自述或测量记录'));
        for (const fact of result.facts) panel.append(el('div', fact, 'fact'));
        out.append(panel);
    }
    if (result.background_claims?.length) {
        const panel = el('details', '', 'sources');
        panel.append(el('summary', '通用解释 · 以下内容没有直接引用'));
        for (const claim of result.background_claims) panel.append(el('div', claim, 'fact'));
        out.append(panel);
    }
    const sources = el('details', '', 'sources');
    if (result.references.length) {
        const names = [...new Set(result.references.map(ref => ref.source).filter(Boolean))];
        sources.append(el('summary', '参考资料 · ' + result.references.length + ' 条' +
            (names.length ? '　' + names.join('、') : '')));
        out.append(sources);
    }
    for (const ref of result.references) {
        const panel = el('details', '');
        panel.append(el('summary', (ref.source || '相关科普') + ' · ' + ref.question));
        const info = [ref.kind, ref.year, ref.population, ref.section, ref.checked && '核对日期 ' + ref.checked];
        if (info.some(Boolean)) panel.append(el('small', info.filter(Boolean).join(' · ')));
        if (ref.support?.length) {
            for (const item of ref.support) {
                const line = el('details', '', 'support');
                line.append(el('summary', item.claim), el('p', item.passage));
                panel.append(line);
            }
            const detail = el('details', '');
            detail.append(el('summary', ref.kind?.startsWith('文献摘要') ? '查看英文摘要片段' : '查看本地资料摘要'), el('p', ref.answer));
            panel.append(detail);
        } else {
            panel.append(el('p', ref.answer));
        }
        const link = el('a', ref.url ? '打开来源网站 ↗' : '本地资料');
        if (/^https?:\/\//i.test(ref.url)) {
            link.href = ref.url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
        }
        panel.append(link);
        sources.append(panel);
    }
    renderExtras(out,result);
    if (result.mode === '提醒未保存' && !result.ephemeral && (preference.mode === 'temporary' || selected().length)) {
        const resume = button(unlocked ? '查看档案权限，保留原问题' : '解锁档案，保留原问题', () => {
            if ($('question').value.trim()) return notice('请先处理输入框里的文字');
            prefill(question);
            $('space').click();
        });
        out.append(resume);
    }
    if (result.draft && unlocked) {
        out.append(button('核对并保存记忆', () => draft(result.draft.kind, result.draft.text)));
    }
    responseTools(out,result,question);
    const bubble = mode.previousElementSibling;
    // 保留当前提问作为阅读起点。长问题优先展示回答开头。
    (bubble.offsetHeight < $('scroll').clientHeight / 3 ? bubble : mode).scrollIntoView({block:'start'});
}
$('question').onkeydown = event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !busy) {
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
        const pending = el('div', '正在查阅相关资料…', 'pending');
        const bubble = el('div', question, 'user');
        $('messages').append(bubble, pending);
        pending.scrollIntoView();
        $('question').value = '';
        resizeQuestion();
        try {
            const result = await sendTurn(question,pending,event.submitter === $('localWeek'));
            sid = result.session_id;
            if (!result.draft && !['对象核对','紧急提示','先去除身份信息'].includes(result.mode)) {
                bubble.dataset.include = 'true';
                $('review').hidden = false;
            }
            pending.remove();
            show(result, question);
            rememberThread(question, result);
            if (result.refresh) await loadNotes().catch(() => notice('已处理，请刷新查看最新记录'));
        } catch (error) {
            bubble.remove();
            $('question').value = question;
            $('welcome').hidden = !!$('messages').querySelector('.user');
            resizeQuestion();
            throw error;
        } finally { pending.remove(); }
    });
};
// 初始化放在随访脚本底部，确保组件全部就绪。
