'use strict';

const agentPanel = $('agentPanel'), agentBody = $('agentBody');
const jobTypes = {notify:'到点通知', weekly:'生成健康周报', agent:'定时咨询模型'};
let jobTimer, jobsGeneration = 0;
function clearAgent() {
    $('toast').hidden = true;
    $('toast').textContent = '';
    jobsGeneration++;
    clearTimeout(jobTimer);
    $('jobCount').textContent = '';
    agentPanel.close();
    agentBody.replaceChildren();
}
$('agentClose').onclick = () => agentPanel.close();
agentPanel.onclose = () => {
    if (!agentPanel.open) agentBody.replaceChildren();
};
function panel(title) {
    if ($('agentHeading').textContent !== title) $('toast').hidden = true;
    $('agentHeading').textContent = title;
    agentBody.replaceChildren();
    if (!agentPanel.open) agentPanel.showModal();
    agentPanel.scrollTop = 0;
}
function fold(title, text) {
    const details = el('details','');
    details.append(el('summary',title),el('p',text));
    return details;
}
async function refreshJobs(show = false) {
    const generation = ++jobsGeneration;
    clearTimeout(jobTimer);
    if (!unlocked) return;
    const {jobs,now} = await api('personal/jobs');
    if (generation !== jobsGeneration || !unlocked) return;
    const unread = jobs.filter(j => j.unread);
    $('jobCount').textContent = unread.length ? unread.length + ' 条新结果' : '';
    // 只在临近到期时查看一次，避免轮询导致档案会话一直不锁定。
    const next = jobs.find(j => j.status === 'active' && j.at > now);
    const delay = next && Date.parse(next.at) - Date.now() + 15000;
    if (delay > 0 && delay < 3600000) {
        jobTimer = setTimeout(async () => {
            try {
                await refreshJobs(agentPanel.open && $('agentHeading').textContent === '定时任务');
                if ($('jobCount').textContent) notice('有新的定时任务结果，请打开定时任务查看。');
            } catch { /* 会话失效时停止自动查询 */ }
        },delay);
    }
    if (!show) return;
    panel('定时任务');
    agentBody.append(el('small',preference.desktop ?
        '系统仅显示通用提醒，按最近的时间排队。周报和咨询需本机服务运行且档案已解锁。' :
        'Windows 通知未开启。到期结果会在服务运行且档案解锁时生成。可在档案与偏好中开启通知。'));
    agentBody.append(button('＋ 新建任务', () => editJob()));
    if (!jobs.length) agentBody.append(el('p','还没有定时任务。也可以直接在对话里说希望什么时候做什么。'));
    for (const j of jobs) {
        const row = el('article','');
        const active = j.status === 'active';
        const status = active ? '下次 ' + j.at.replace('T',' ') : j.status === 'paused' ? '已暂停' : '已完成';
        row.append(el('strong',j.label),el('small',jobTypes[j.job_type]+' · '+status));
        if (j.runs.length) {
            const history = fold((j.unread ? '新结果 · ' : '')+'执行记录 · '+j.runs.length,
                [...j.runs].reverse().map(r => r.at.replace('T',' ') + (r.ok ? '  完成' : '  失败') + '\n'+r.result).join('\n\n'));
            row.append(history);
        }
        const change = action => {
            if (action === 'delete' && !confirm('删除本任务及其执行记录？')) return;
            saveJob({id:j.id,version:j.version,action});
        };
        if (j.unread) row.append(button('已读',() => change('read')));
        row.append(button('编辑', () => editJob(j)));
        if (j.status !== 'done') row.append(button(active ? '暂停':'恢复',() => change(active ? 'pause':'resume')));
        const remove = button('删除',() => change('delete'));
        remove.className = 'remove';
        row.append(remove);
        agentBody.append(row);
    }
}
function saveJob(data) {
    task(async () => {
        const result = await api('personal/jobs',{...data,confirmed:true});
        endProposal();
        await refreshJobs(true);
        if (result.queue !== 'error') notice(result.message);
    });
}
function field(parent,label,tag,value='',options) {
    const wrap = el('label',label);
    const input = el(tag,'');
    if (options) for (const [key,name] of Object.entries(options)) input.add(new Option(name,key));
    input.value = value;
    wrap.append(input);
    parent.append(wrap);
    return input;
}
function editJob(j) {
    panel(j ? '编辑任务' : '新建任务');
    const form = el('form','');
    const type = field(form,'执行方式','select',j?.job_type || 'notify',jobTypes);
    const name = field(form,'事项或要分析的问题','input',j?.task || '');
    name.required = true;
    name.maxLength = 140;
    const days = j ? j.days.join('') : '1234567';
    const cadence = field(form,'重复','select',!days ? 'once' : days === '1234567' ? 'daily' : days === '12345' ? 'weekdays':'custom',
        {once:'一次',daily:'每天',weekdays:'工作日（周一至周五）',custom:'指定星期'});
    const group = el('div','');
    const checks = Array.from('一二三四五六日',(day,i) => {
        const label = el('label','周'+day);
        label.style.display = 'inline-block';
        label.style.marginRight = '12px';
        const box = el('input','');
        box.type = 'checkbox';
        box.checked = days.includes(String(i+1));
        label.prepend(box);
        group.append(label);
        return box;
    });
    form.append(group);
    const date = field(form,'日期（重复任务可选开始日）','input');
    date.type = 'date';
    date.value = j?.at.slice(0,10) || '';
    const clock = field(form,'本机时间','input');
    clock.type = 'time';
    clock.value = j?.at.slice(-5) || '';
    clock.required = true;
    cadence.onchange = () => {
        date.required = cadence.value === 'once';
        group.hidden = cadence.value !== 'custom';
    };
    cadence.onchange();
    const send = el('button',j ? '确认修改并启用' : '确认创建','primary');
    form.append(el('small','定时咨询会把问题和相关资料发给当前授权的模型，可能产生费用。'),send);
    form.onsubmit = event => {
        event.preventDefault();
        const freq = cadence.value === 'custom' ? checks.map((box,i) => box.checked ? i+1 : '').join('') : cadence.value;
        if (!freq) return notice('请选择星期');
        saveJob({id:j?.id,version:j?.version,action:j ? 'edit':'create',task:name.value,job_type:type.value,
            cadence:freq,when:freq === 'once' ? date.value+'T'+clock.value : clock.value,start:date.value});
    };
    agentBody.append(form,button('返回任务',() => task(() => refreshJobs(true))));
}
async function showLibrary() {
    const {items} = await api('personal/library');
    panel('个人资料库');
    const pick = field(agentBody,'导入 PDF 或 UTF-8 文本','input');
    pick.type = 'file';
    pick.accept = '.pdf,.txt,.md';
    agentBody.append(el('small','在本机提取并预览，确认后加密保存。结合档案时，相关片段可能发送给当前模型。请先移除身份信息。'));
    pick.onchange = () => {
        const file = pick.files[0];
        if (!file) return;
        task(async () => {
            const body = new FormData();
            body.append('file',file);
            const response = await healthFetch('/api/personal/library',{method:'POST',body});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            panel('核对资料');
            const title = field(agentBody,'标题','input','');
            title.maxLength = 60;
            const pages = result.pages.map((text,i) => {
                const page = field(agentBody,'第 '+(i+1)+' 页','textarea',text);
                page.rows = 6;
                return page;
            });
            agentBody.append(button('确认入库',() => task(async () => {
                await api('personal/library',{confirmed:true,title:title.value,pages:pages.map(p => p.value)});
                endProposal();
                await showLibrary();
            })),button('放弃导入',() => task(showLibrary)));
        });
    };
    for (const item of items) {
        const row = el('article','');
        row.append(el('strong',item.title),el('small',item.count+' 页'),button(item.original?'撤销归档':'删除',() => {
            if (!confirm(item.original?'移除原件和未修改的关联测量？':'从本机资料库移除这份资料？')) return;
            task(async () => {
                await api('personal/library',{action:'delete',id:item.id,confirmed:true});
                endProposal();
                await showLibrary();
            });
        }));
        if (item.original) row.append(button('下载原件',()=>task(()=>downloadOriginal(item))));
        agentBody.append(row);
    }
}
$('jobsNav').onclick = () => openProfile(() => task(() => refreshJobs(true)));
$('libraryNav').onclick = () => openProfile(() => task(showLibrary));
$('skillsNav').onclick = () => task(async () => {
    const {skills,tools} = await api('personal/skills');
    panel('知识与能力');
    agentBody.append(el('small','模型可按需查看以下专业指引。具体可用工具随档案授权和执行进度变化。'));
    const rag=(await api('health')).personal_rag;
    if (rag) {
        const c=rag.corpus;
        agentBody.append(el('h3','本机医学资料'),el('p',rag.chinese_entries+' 条中文问答（正文 '+rag.chinese_characters.toLocaleString()+' 字符）'+(c?.available?' · '+c.passages.toLocaleString()+' 段英文资料 · '+c.urls.toLocaleString()+' 个英文来源网址':' · 扩展索引未安装')));
        if(c?.available) agentBody.append(el('small','英文正文 '+c.characters.toLocaleString()+' 字符 · '+(c.vector_ready?'关键词与跨语言向量':'关键词检索')+'。历史资料只供背景参考。'));
    }
    for (const skill of Object.values(skills)) agentBody.append(fold(skill.title,skill.content));
    agentBody.append(fold('全部工具 · '+Object.keys(tools).length,Object.entries(tools).map(([key,desc]) => key+'  '+desc).join('\n\n')));
});
