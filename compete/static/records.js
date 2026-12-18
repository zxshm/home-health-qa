'use strict';
const byId = id => document.getElementById(id);
let catalog = {}, records = [], editing = null, confidence = [], selection = new Set();
const localDay = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
byId('day').value = byId('day').max = localDay;

function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
}
function notice(text, bad = false) {
    const bar = byId('notice');
    bar.textContent = text;
    bar.className = bad ? 'bad' : '';
    if (bad) bar.scrollIntoView({block: 'nearest'});
}
async function api(path, body, method = body ? 'POST' : 'GET') {
    const upload = body instanceof FormData;
    const r = await healthFetch('/api/' + path, {
        method, body: upload ? body : JSON.stringify(body),
        headers: upload ? {} : {'Content-Type': 'application/json'}
    });
    if (r.status === 413) throw new Error('图片过大，请裁剪到 10 MB 以内。');
    const data = await r.json();
    if (r.status === 401 && path !== 'profile') reset(false);
    if (!r.ok || !data.success) throw new Error(data.error || '请求未完成');
    return data;
}
function action(id, handler, event = 'click') {
    byId(id).addEventListener(event, async e => {
        e.preventDefault();
        const target = e.submitter || e.currentTarget;
        if (target.disabled) return;
        target.disabled = true;
        try { await handler(e); }
        catch (err) { notice(err.message || '请检查服务连接', true); }
        finally { target.disabled = false; }
    });
}
function reset(unlocked) {
    records = [];
    selection.clear();
    byId('day').value = localDay;
    byId('count').textContent = '';
    byId('review-note').textContent = '';
    clearDraft();
    for (const id of ['table','chosen','stats','chart','series']) byId(id).replaceChildren();
    byId('state').textContent = unlocked ? '档案已解锁' : '档案已锁定';
    byId('desk').hidden = !unlocked;
    byId('lock').hidden = !unlocked;
    byId('access').hidden = unlocked;
    byId('login').reset();
    byId('draft').hidden = true;
}
async function init() {
    const profile = await api('profile');
    catalog = Object.fromEntries(profile.catalog.map(item => [item.code, item]));
    reset(profile.unlocked);
    if (profile.unlocked) await refresh();
    const health = await api('health');
    if (!health.ocr_status.is_ready) {
        byId('scan').hidden = true;
        byId('scan-hint').textContent = '本地图片识别未就绪，可粘贴报告文字或手动录入。';
    }
}
action('login', async e => {
    const op = e.submitter.value;
    if (op === 'create' && !confirm('请确保已记住独立口令，丢失后无法恢复档案。确认新建？')) return;
    try {
        await api('profile', {action: op, name: byId('name').value, password: byId('password').value});
        reset(true);
        notice(op === 'create' ? '已创建个人档案。' : '已解锁个人档案。');
        await refresh();
    } finally { byId('password').value = ''; }
}, 'submit');
action('lock', async () => {
    await api('profile', {action:'lock'});
    reset(false);
    notice('已退出。重新解锁后可以查看保存的记录。');
});
function clearDraft() {
    editing = null;
    confidence = [];
    byId('review').hidden = true;
    byId('confirm').checked = false;
    byId('wearable').value = '';
    byId('pending').replaceChildren();
    byId('report').value = '';
    byId('image').value = '';
}
function choices(select, items, value) {
    select.replaceChildren(...items.map(([id, title]) => new Option(title, id)));
    if (items.some(i => i[0] === value)) select.value = value;
}
function addRow(data = {}) {
    const row = el('div', undefined, 'edit');
    if (data.line) {
        const value = confidence[data.line - 1];
        const hint = value == null ? '' : ' · 该行最低识别置信度 ' + Math.round(value * 100) + '%，请对照原图';
        row.append(el('div', '原文第 ' + data.line + ' 行' + hint, 'from'));
    }
    const fields = {};
    for (const [id, title, kind] of [
        ['date','日期','date'], ['code','指标','select'], ['value','数值','text'],
        ['unit','单位','select'], ['reference','参考范围','text']
    ]) {
        const label = el('label', title);
        const input = el(kind === 'select' ? 'select' : 'input');
        input.name = id;
        if (kind !== 'select') input.type = kind;
        if (id === 'date') input.max = localDay;
        if (id === 'value') input.inputMode = 'decimal';
        if (id === 'reference') input.maxLength = 50;
        input.value = data[id] || (id === 'date' ? byId('day').value : '');
        label.append(input);
        row.append(label);
        fields[id] = input;
    }
    choices(fields.code, Object.values(catalog).map(x => [x.code, x.name + ' · ' + x.code]), data.code);
    function fillUnits(unit) {
        choices(fields.unit, catalog[fields.code.value].units.map(u => [u, u]), unit);
    }
    fillUnits(data.unit);
    fields.code.onchange = () => fillUnits();
    const remove = el('button','移除');
    remove.onclick = () => {
        row.remove();
        byId('confirm').checked = false;
        if (!byId('pending').children.length) clearDraft();
    };
    row.append(remove);
    byId('pending').append(row);
    byId('review').hidden = false;
    byId('confirm').checked = false;
    byId('review').scrollIntoView({block:'nearest'});
}
byId('pending').oninput = () => byId('confirm').checked = false;
byId('report').oninput = () => { confidence = []; };
action('discard', clearDraft);
action('manual', () => {
    if (editing) throw new Error('请先完成或放弃编辑。');
    byId('review-note').textContent = '请按原报告填写，单位不匹配时请勿自行换算。';
    addRow();
});
async function preview() {
    if (editing) throw new Error('请先完成或放弃编辑。');
    const text = byId('report').value.trim();
    if (!text) throw new Error('请粘贴包含指标、数值、单位的文字。');
    if (byId('pending').childElementCount && !confirm('重新提取将替换未保存的草稿，是否继续？')) return;
    const data = await api('report/preview', {text});
    if (!data.rows.length) throw new Error('未识别到清晰的单项数值和单位，请分行填写或手动录入。');
    byId('pending').replaceChildren();
    data.rows.forEach(addRow);
    byId('review-note').textContent = '请对照原文核实。' + (data.skipped.length ? '未提取第 ' + data.skipped.join('、') + ' 行，请人工核对。' : '');
    notice('');
}
action('preview', preview);
action('wearable', async () => {
    const file = byId('wearable').files[0];
    byId('wearable').value = '';
    if (!file) return;
    if (editing || byId('pending').childElementCount) throw new Error('请先完成或放弃当前草稿。');
    if (file.size > 64000) throw new Error('请分批选择小于 64 KB 的文件。');
    const text = await file.text();
    if (!/^(日期,指标,数值,单位|date,code,value,unit)\r?\n/.test(text)) throw new Error('请检查文件编码和表头。');
    const data = await api('personal/import', {text});
    if (!data.rows.length) throw new Error('没有可导入的新记录，请检查重复日期和指标。');
    if (editing || byId('pending').childElementCount || byId('desk').hidden) return;
    confidence = [];
    data.rows.forEach(addRow);
    byId('review-note').textContent = '请核对设备记录。' + (data.skipped.length ?
        '同日同指标同单位已存在，跳过第 ' + data.skipped.join('、') + ' 行。' : '');
    notice('已生成 ' + data.rows.length + ' 条待核对的记录。');
}, 'change');
action('image', async () => {
    const file = byId('image').files[0];
    if (!file) return;
    if (byId('report').value && !confirm('用本次识别的文字覆盖输入框？')) return;
    const body = new FormData();
    body.append('image', file, 'report');
    notice('正在当前后端识别图片…');
    const data = await api('ocr', body);
    byId('image').value = '';
    byId('report').value = data.text;
    confidence = data.line_confidence || [];
    await preview();
}, 'change');
action('save', async () => {
    if (!byId('confirm').checked) throw new Error('请先逐项核对并勾选确认。');
    const rows = Array.from(byId('pending').children, row =>
        Object.fromEntries(Array.from(row.querySelectorAll('[name]'), input => [input.name, input.value])));
    if (editing) await api('records/' + editing, {confirmed:true, record:rows[0]}, 'PUT');
    else await api('records', {confirmed:true, records:rows});
    clearDraft();
    await refresh(rows[0].code + '|' + rows[0].unit);
    notice('已保存 ' + rows.length + ' 条确认记录。');
});
function renderComparison() {
    const selected = records.filter(r => selection.has(r.id));
    byId('chosen').replaceChildren();
    byId('draft').hidden = selected.length !== 2;
    if (selected.length !== 2) return;
    const [last, first] = selected;
    const diff = Number(last.value) - Number(first.value);
    const label = last.unit === '%' ? ' 个百分点' : ' ' + last.unit;
    const summary = catalog[last.code].name + ' · ' + first.date + ' → ' + last.date + ' · 变化 ' + (diff > 0 ? '+' : '') + Number(diff.toFixed(5)) + label;
    const chosen = byId('chosen');
    chosen.textContent = summary;
    selected.forEach(r => {
        const hidden = el('input');
        hidden.type = 'hidden'; hidden.name = 'rid'; hidden.value = r.id;
        chosen.append(hidden);
    });
}
function renderTable() {
    byId('count').textContent = records.length + ' 条';
    const container = byId('table');
    container.replaceChildren();
    if (!records.length) {
        container.append(el('div','还没有记录。可以手动录入，或从报告文字中提取。','empty'));
        return;
    }
    const table = el('table'), header = el('tr');
    for (const text of ['对比','检测日期','指标','数值','单位','参考范围','操作']) header.append(el('th',text));
    table.append(header);
    for (const row of records) {
        const tr = el('tr'), check = el('input'), cell = el('td');
        check.type = 'checkbox';
        check.setAttribute('aria-label', row.date + ' ' + row.code + ' ' + row.value);
        check.onchange = () => {
            const first = records.find(r => selection.has(r.id));
            if (!check.checked) selection.delete(row.id);
            else if (selection.size >= 2 || (first && (first.date === row.date || first.code !== row.code || first.unit !== row.unit))) {
                check.checked = false;
                return notice('请只选择不同日期、同一项目、同一单位的两次测量。', true);
            } else selection.add(row.id);
            notice('');
            renderComparison();
            if (selection.size === 2) byId('draft').scrollIntoView({block:'nearest'});
        };
        cell.append(check); tr.append(cell);
        [row.date,catalog[row.code].name,row.value,row.unit,row.reference || '—'].forEach(v => tr.append(el('td',v)));
        const actions = el('td'), edit = el('button','编辑'), del = el('button','删除');
        edit.onclick = () => {
            if (!byId('review').hidden) return notice('请先保存或放弃当前草稿。',true);
            editing = row.id;
            byId('review-note').textContent = '正在修改一条已有记录。';
            addRow(row);
        };
        del.onclick = async () => {
            if (!confirm('删除 ' + row.date + ' 的' + catalog[row.code].name + '记录？删除后无法找回。')) return;
            try {
                await api('records/' + row.id, {confirmed:true}, 'DELETE');
                if (editing === row.id) clearDraft();
                await refresh();
                notice('已删除所选记录。');
            } catch (e) { notice(e.message, true); }
        };
        actions.append(edit, del); tr.append(actions); table.append(tr);
    }
    container.append(table);
}
function draw() {
    const series = records.filter(r => r.code + '|' + r.unit === byId('series').value);
    const chart = byId('chart'), stats = byId('stats');
    chart.replaceChildren(); stats.replaceChildren();
    if (!series.length) {
        chart.append(el('div','保存同一指标的两次记录，即可查看趋势。','empty'));
        return;
    }
    const last = series[0], prior = series[1];
    stats.className = 'metrics';
    const metrics = [['最近一次 · ' + last.date, last.value + ' ' + last.unit]];
    if (prior && prior.date !== last.date) {
        const change = Number((last.value - prior.value).toFixed(5));
        metrics.push(['较 ' + prior.date, (change > 0 ? '+' : '') + change + (last.unit === '%' ? ' 个百分点' : ' ' + last.unit)]);
    }
    metrics.forEach(([label, value]) => {
        const block = el('div');
        block.append(el('span', label), el('strong', value)); stats.append(block);
    });
    if (!prior) { chart.append(el('div', '再记录一次即可绘制趋势。', 'empty')); return; }
    const rows = series.slice(0, 30).reverse();
    const values = rows.map(r => Number(r.value)), lo = Math.min(...values), hi = Math.max(...values);
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox', '0 0 470 203'); svg.setAttribute('role','img');
    svg.setAttribute('aria-label','最近 ' + rows.length + ' 次，按日期从早到晚。' + values.join('、'));
    function shape(name, attrs, text, parent = svg) {
        const tag = document.createElementNS(svg.namespaceURI,name);
        for (const [key,value] of Object.entries(attrs)) tag.setAttribute(key,value);
        if (text !== undefined) tag.textContent = text;
        parent.append(tag); return tag;
    }
    const pts = rows.map((r, i) => [20 + 430 * i / (rows.length - 1), hi === lo ? 93 : 152 - 112 * (values[i]-lo) / (hi-lo)]);
    for (const y of [40,96,152]) shape('line',{x1:20,x2:450,y1:y,y2:y,stroke:'#dce2ef','stroke-dasharray':'4 5'});
    shape('polygon',{points:'20,166 ' + pts.join(' ') + ' 450,166',fill:'#eef0ff'});
    shape('polyline',{points:pts.join(' '),fill:'none',stroke:'#5149d3','stroke-width':3});
    pts.forEach(([x,y], i) => {
        const dot = shape('circle',{cx:x,cy:y,r:4,fill:'white',stroke:'#5149d3','stroke-width':2});
        shape('title',{},rows[i].date + ' · ' + rows[i].value + rows[i].unit,dot);
        const anchor = i===0 ? 'start' : i===pts.length-1 ? 'end' : 'middle';
        if (pts.length <= 6 || anchor !== 'middle') shape('text',{x,y:y-12,fill:'#302c88','text-anchor':anchor,'font-size':14},rows[i].value);
        if (anchor !== 'middle') shape('text',{x,y:192,fill:'#64748b','text-anchor':anchor,'font-size':13},rows[i].date);
    });
    chart.append(svg);
}
async function refresh(series) {
    records = (await api('records')).records;
    selection.clear();
    const groups = new Map(records.map(row => [row.code + '|' + row.unit, catalog[row.code].name + ' · ' + row.unit]));
    const select = byId('series');
    choices(select, Array.from(groups), series || select.value);
    select.hidden = !groups.size;
    renderComparison(); renderTable(); draw();
}
action('refresh', () => refresh());
byId('series').onchange = draw;
init().catch(e => notice(e.message,true));
