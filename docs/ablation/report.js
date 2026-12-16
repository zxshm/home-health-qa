'use strict';

// 展示的总数、胜负和逐题明细均从同一份逐题记录计算。
(() => {
const $ = id => document.getElementById(id);
const esc = x => String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const pct = (n, total) => total ? (n * 100 / total).toFixed(1) + '%' : '—';
const cases = STUDY.cases.map((row, i) => ({...row, i}));
const full = STUDY.hits.B15;
const labels = {...STUDY.labels, fill:'探索 · 融合补位', split:'探索 · 分句补位'};
const ranking = key => key === 'fill' ? EXTRA.filled : key === 'split' ? EXTRA.split : STUDY.hits[key];
const names = ['超范围留空', '单主题首条', '双主题前三完整'];
const passed = (c, top) => c.targets.length === 0 ? !top.length :
    c.targets.length === 1 ? c.targets[0] === top[0] : c.targets.every(n => top.slice(0,3).includes(n));
let tab = 'retrieval', set = '挑战', compare = 'B14', expanded = false;
let kind = 'all', outcome = 'diff', cursor = 0;
let toolKey = 'internal', toolFilter = 'error', missingKey = 'B15';
const sum = (rows, test) => rows.reduce((n,r) => n + Number(test(r)),0);
const name = n => esc(STUDY.titles[n-1]);
const ids = r => r.length ? r.map(name).join('　＋　') : '无直接依据，应留空';

function select(id, values, selected, title) {
    const options = Object.entries(values).map(([k,v]) =>
        `<option value="${esc(k)}" ${k === selected ? 'selected' : ''}>${esc(v)}</option>`).join('');
    return `<select id="${id}" aria-label="${title}">${options}</select>`;
}
function table(head, rows) {
    return `<div class="scroll"><table><thead><tr>${head.map(t=>'<th scope="col">'+t+'</th>').join('')}</tr>
        </thead><tbody>${rows.join('')}</tbody></table></div>`;
}
function tr(values, active = false) {
    return '<tr' + (active ? ' class="selected"' : '') + '>' + values.map(v=>'<td>'+v+'</td>').join('') + '</tr>';
}
function metrics(values, labelA, labelB) {
    return `<div class="metrics">${values.map(([title, a, b, n, note]) => {
        const d = a-b;
        const colour = d > 0 ? 'good' : d < 0 ? 'bad' : '';
        return `<div><h3>${title}</h3>
            <span class="big">${a}<small> / ${n}</small></span><strong class="${colour}">${d>0?'+':''}${d} 题</strong>
            <div class="bars" aria-hidden="true"><div class="track"><i style="width:${pct(a,n)}"></i></div>
              <div class="track"><i style="width:${pct(b,n)}"></i></div></div>
            <div class="note">${pct(a,n)}　对照 ${b}/${n} · ${pct(b,n)}</div>
            <div class="note">${note || ''}</div></div>`;
    }).join('')}</div>
    <div class="legend" style="margin-top:14px"><span>${labelA}</span><span>${labelB}</span></div>`;
}
function titles(hits, targets) {
    if (!hits.length) return '<p>未返回候选</p>';
    return '<ol>' + hits.map(id=> `<li class="${targets.includes(id)?'good':''}">${name(id)}${targets.includes(id)?' ✓':''}</li>`).join('')+'</ol>';
}
function pager(rows, detail) {
    cursor = Math.max(0,Math.min(cursor, rows.length-1));
    if (!rows.length) return '<p>当前条件没有匹配的样本。</p>';
    return `<div class="pager"><button id="prev" ${cursor===0?'disabled':''}>上一题</button>
        <span>${cursor+1} / ${rows.length}</span>
        <button id="next" ${cursor===rows.length-1?'disabled':''}>下一题</button>
        ${select('jump', Object.fromEntries(rows.map((r,i)=>[String(i),'第 '+(i+1)+' 题'])),String(cursor),'定位题目')}</div>
        <div class="detail">${detail(rows[cursor])}</div>`;
}
function parts(rows, ranks) {
    return [1,2,0].map(n=>{
        const sub = rows.filter(c=>c.targets.length===n);
        const a = sum(sub,c=>passed(c, full[c.i]));
        const b = sum(sub,c=>passed(c, ranks[c.i]));
        const win = sum(sub,c=>passed(c, full[c.i]) && !passed(c, ranks[c.i]));
        const loss = b-a+win;
        return [names[n],a,b,sub.length,`同题比较　新增通过 ${win} · 新增失败 ${loss}`];
    });
}
function pathDetail(c) {
    const stages = EXTRA.stages[c.i];
    const list = c.targets.length ? c.targets : full[c.i];
    if (!list.length) return '';
    const position = (ids, n) => ids.includes(n) ? ids.indexOf(n) + 1 : '—';
    return `<details class="path"><summary>查看完整组的阶段排名与摘要</summary>
      <p class="note">每路最多召回 12 条。下列数字为截取前三条之前的排名，横线表示该阶段没有这份资料。</p>
      ${list.map(n=>`<div class="excerpt"><b>${name(n)}</b><p>融合第 ${position(stages.fused,n)} 位　·　限定后 ${position(stages.eligible,n)}　·　重排后 ${position(stages.ordered,n)}</p>
        <p>${esc(EXTRA.abstracts[n-1])}</p></div>`).join('')}
      </details>`;
}

function combinations() {
    const {pairs, hits, extraCalls} = EXTRA.recombined;
    const rows = pairs.map(([a,b],i) => ({i,targets:[cases[a].targets[0],cases[b].targets[1]]}));
    const ok = (c,k) => passed(c,hits[k][c.i]);
    const gained = sum(rows,c=>ok(c,'split')&&!ok(c,'B15'));
    const lost = sum(rows,c=>!ok(c,'split')&&ok(c,'B15'));
    const configs = {B14:'默认轻量', B15:'完整混合', B11:'去掉医学重排', B3:'去掉重排与限定',split:'完整混合加分句'};
    return `<section class="block"><h2>探索组 · 重组双主题问题</h2>
       <p>将原有双主题题的左右分句交叉配对，排除原配对和相同主题。分句检索在整句有候选时保留第一名，再取左右分句各自的第一名，去重后最多仍取三条。</p>
       ${table(['配置','双主题前三完整','完整率'],Object.entries(configs).map(([k,label])=>{
          const n=sum(rows,c=>ok(c,k));
          return tr([label,n+'/'+rows.length,pct(n,rows.length)],k==='split');
       }))}
       <p>分句相对完整混合新增通过 ${gained} 种，新增失败 ${lost} 种，额外检索 ${extraCalls} 次。</p>
       <p class="note">这些组合仅复用了 52 个分句，全部有逗号，不能当作独立的新题。探索组未经上线验证。</p>
       </section>`;
}

function retrieval(rows) {
    const ranks = ranking(compare);
    const list = Object.keys(labels).filter(k=>k!=='B15');
    const keys = expanded ? Object.keys(labels) : [...new Set([...Object.keys(labels).slice(0,10), compare])];
    const t = STUDY.timing;
    const header = `<section class="block"><div class="row"><h2>完整混合检索与对照组</h2>
        ${select('compare',Object.fromEntries(list.map(k=>[k, labels[k]])),compare,'对照配置')}</div>
        ${metrics(parts(rows,ranks),'完整混合（BM25 + FAISS + 规则）',labels[compare])}
        <p class="note">正负号表示完整混合相对所选对照多通过或少通过的题数。留空衡量是否返回候选，和模型最终作答分开统计。</p>
        </section>`;
    const changed = c => passed(c,full[c.i]) !== passed(c,ranks[c.i]);
    const criteria = {
        diff:changed, win:c=>changed(c)&&passed(c,full[c.i]), loss:c=>changed(c)&&!passed(c,full[c.i]),
        fail:c=>!passed(c,full[c.i]), all:()=>true
    };
    const selected = rows.filter(c=>(kind==='all' || kind===c.group) && criteria[outcome](c));
    const groups = [...new Set(rows.map(r=>r.group))];
    const details = `<section class="block"><div class="row"><h2>逐题对照</h2><div class="tools">
        ${select('kind',{all:'所有题型',...Object.fromEntries(groups.map(x=>[x,x]))},kind,'题型')}
        ${select('outcome',{diff:'通过状态改变',win:'完整组新增通过',loss:'完整组新增失败',fail:'完整组未通过',all:'全部题目'},outcome,'筛选结果')}</div></div>
        ${pager(selected,c=>`<div class="note">${esc(c.group)} · 样本 ${c.i+1}</div><h3>${esc(c.query)}</h3>
         <p>标注目标　${ids(c.targets)}</p><div class="split">${[[full,'完整混合'],[ranks,labels[compare]]].map(([hits, title])=>
          `<div><b>${title}　</b>${status(passed(c,hits[c.i]))}${titles(hits[c.i],c.targets)}</div>`).join('')}</div>${pathDetail(c)}`)}
        </section>`;
    const grid = keys.map(k=>{
        const hits=ranking(k), one=rows.filter(c=>c.targets.length===1);
        const breakdown = parts(rows,hits).map(p=>p[2]+'/'+p[3]);
        const title = k === 'B15' ? '<b>完整混合</b>' : `<button data-compare="${k}">${labels[k]}</button>`;
        return tr([title, breakdown[0],sum(one,c=>hits[c.i].includes(c.targets[0]))+'/'+one.length,breakdown[1],breakdown[2]],k===compare);
    });
    return header + details + `<section class="block"><div class="row"><h2>各配置通过题数</h2>
        <button id="expand" class="textbtn">${expanded?'收起其他组合':'查看全部 21 组和 2 组探索'}</button></div>
        <p class="note">选择配置名称可切换上方对照。融合补位从限定筛选后的融合候选中补齐。分句补位在整句有结果时优先保留整句与两个分句的首条。</p>
        ${table(['配置','单题首条','单题前三','双主题前三','超范围留空'],grid)}
        </section>${set==='挑战'?combinations():''}<section class="block"><h2>检索耗时</h2>
        ${table(['实际服务路径','中位数','P95','查询次数'],['B14','B15'].map(k=>tr([k==='B14'?'默认轻量':'完整混合',
           ...t[k].overall.map(v=>v.toFixed(2)+' ms'),t[k].count])))}
        <p class="note">同一台机器，全部 ${cases.length} 道题，预热后交错运行 ${t.B15.runs.length} 轮。仅含检索，不含模型生成、网络和建库。</p></section>`;
}

function status(ok) { return ok ? '<span class="good">通过</span>' : '<span class="bad">未通过</span>'; }

function tools(){
    const {items, outcomes} = STUDY.tools[set];
    const rows = items.map((it,i)=>({...it,i}));
    const valid = rows.filter(r=>r.valid), bad = rows.filter(r=>!r.valid);
    const n = (arr,k) => sum(arr,c=>outcomes[k][c.i]===c.valid);
    const summary = [['有效任务放行',valid],['错误参数拦截',bad],['合计判定正确',rows]]
        .map(([label,arr])=>[label,n(arr,'full'),n(arr,toolKey),arr.length]);
    const selected = rows.filter(r=>{
        const ok=outcomes.full[r.i]===r.valid;
        return toolFilter==='all'||(toolFilter==='error'&&!ok)||(toolFilter==='diff'&&outcomes.full[r.i]!==outcomes[toolKey][r.i]);
    });
    const checks = STUDY.citations;
    const supported = sum(checks,r=>r.expected==='invalid');
    return `<section class="block"><div class="row"><h2>工具参数回放</h2>
        ${select('toolKey',Object.fromEntries(Object.entries(STUDY.toolLabels).filter(([k])=>k!=='full')),toolKey,'对照配置')}</div>
        ${metrics(summary,'完整校验',STUDY.toolLabels[toolKey])}
        <p class="note">每题直接给工具参数。只测试参数能否通过，未调用模型选择工具，也没有写入日历。</p>
        ${table(['校验配置','放行有效任务','拦截错误任务','误放','误拒'],Object.entries(STUDY.toolLabels).map(([k,name])=>
          tr([name,n(valid,k)+'/'+valid.length,n(bad,k)+'/'+bad.length,bad.length-n(bad,k),valid.length-n(valid,k)],k===toolKey)))}
        </section><section class="block"><div class="row"><h2>工具明细</h2>
        ${select('toolFilter',{error:'完整组误放或误拒',diff:'两组不同',all:'全部题目'},toolFilter,'筛选工具')}</div>
        ${pager(selected,r=>`<div class="note">${r.tool}　·　样本 ${r.i+1}</div>
          <h3>${esc(r.message)}</h3><p>预期${r.valid?'放行':'拦截'}　·　完整组${outcomes.full[r.i]?'放行':'拦截'}　·　对照组${outcomes[toolKey][r.i]?'放行':'拦截'}</p>
          <code>${esc(JSON.stringify(r.args))}</code>`)}
        </section><section class="block"><h2>引用编号</h2>
        <p>原有 ${checks.length} 条样本中，启用校验时 ${sum(checks,r=>r.expected===r.observed)} 条状态符合预期。停用后，${supported} 条含越界编号的回复均会被放行。</p>
        <p class="note">这一项只校验编号是否存在。引用内容与答案是否一致需要单独核对。</p></section>`;
}

function gateDetails(gate) {
    const usable = gate.filter(v => cases[v.i].targets.some(n=>v.refs.includes(n)));
    const beyond = gate.filter(v=>!cases[v.i].targets.length);
    const refused = usable.filter(v=>v.decision==='不足');
    const allowed = beyond.filter(v=>v.decision==='足够');
    const errors = (rows, title, count) => `<details class="path"><summary>${title}　${rows.length} / ${count}</summary>
      ${rows.map(v=>`<div class="excerpt"><p class="note">样本 ${v.i+1}　·　${esc(cases[v.i].group)}
          ${cases[v.i].truth?'　·　标注为“'+esc(cases[v.i].truth)+'”':''}</p>
          <h3>${esc(cases[v.i].query)}</h3>
          ${v.refs.map(n=>`<p><b>${name(n)}</b>　${esc(EXTRA.abstracts[n-1])}</p>`).join('')}</div>`).join('')}
      </details>`;
    return errors(allowed,'单字复核误放的超范围题',beyond.length) +
           errors(refused,'找到目标后被单字复核误拒的题',usable.length);
}

function model(){
    const systems={none:'无检索',B0:'基础 BM25',B14:'默认轻量',B15:'完整混合'};
    const summary=Object.entries(systems).map(([k,name])=>{
        const raw=MODEL_STUDY.trials[k], simple=PLAIN_STUDY.trials[k];
        const correct=v=>cases[v.i].truth===v.decision;
        return tr([name,sum(simple,correct)+'/'+simple.length,sum(raw,correct)+'/'+raw.length,
         sum(raw,v=>v.decision==='编号无效'),sum(raw,v=>v.decision==='insufficient'),
         sum(raw,v=>correct(v)&&cases[v.i].targets.includes(v.cited))],k==='B15');
    });
    const gate=PLAIN_STUDY.trials.gate;
    const first=MODEL_STUDY.trials.gate;
    const records=PLAIN_STUDY.trials.none;
    return `<section class="block"><h2>${esc(PLAIN_STUDY.model)} · ${records.length} 道事实判断</h2>
      <p>同一套题，13 对、13 错。先要求判断并按依据附引用，再单独要求单字判断。相同请求在同一轮内共用回答。</p>
      ${table(['配置','单字正确','带引用指令有效正确','编号无效','提前拦截','正确且引中目标'],summary)}
      <p class="note">带引用指令时，只要编号无效就计为未通过，无法据此推断原始判断对错。没有资料时仍可回答，但不应标编号。</p>
      ${pager(records,r=>`<div class="note">标注答案　${cases[r.i].truth}</div><h3>${esc(cases[r.i].query)}</h3>
        ${table(['配置','单字判断','带引用指令','引用目标'],Object.entries(systems).map(([k,n])=>{
           const item=MODEL_STUDY.trials[k].find(x=>x.i===r.i);
           const dec=v=>v.decision==='insufficient'?'资料不足':esc(v.decision);
           return tr([n,dec(PLAIN_STUDY.trials[k].find(x=>x.i===r.i)),dec(item),item.cited?(cases[r.i].targets.includes(item.cited)?'是':'否'):'—']);
        }))}`)}</section>
      <section class="block"><h2>探索组 · 用模型复核候选证据</h2>
      <p>使用完整混合的前三条候选，另外询问模型片段能否回答问题。此处只看它是否认为证据够用。</p>
      ${table(['复核指令','题组','足够','不足','无候选','其他'],[[gate,'单字'],[first,'附编号']].flatMap(([batch,l])=>
        ['口语','判断','超范围'].map(g=>{
          const arr=batch.filter(v=>cases[v.i].group===g);
          const counts=['足够','不足','无候选'].map(key=>sum(arr,v=>v.decision===key));
          return tr([l,g,...counts,arr.length-counts.reduce((a,b)=>a+b,0)]);
        })))}
        <p class="note">超范围题应判为不足。能够从原文反驳错误陈述，也算证据足够。其他项含未能解析的结果，单独统计。</p>
        ${gateDetails(gate)}
        </section>`;
}

function missing(rows) {
    const one=rows.filter(r=>r.targets.length===1);
    const sub=k=>one.filter(r=>ranking(k)[r.i].includes(r.targets[0]));
    const clear=k=>sum(sub(k),r=>EXTRA.missing[k][r.i].length===0);
    const diff=sub(missingKey).filter(r=>EXTRA.missing[missingKey][r.i].length);
    return `<section class="block"><h2>移除唯一标注目标后，会返回其他资料吗？</h2>
        <p>逐条移除公开问答并重建 25 条资料的知识库。只统计原先已在前三找到目标的单主题题目。</p>
        ${table(['配置','原本命中','移除后留空','仍返回其他候选'],['B14','B15'].map(k=>
          tr([k==='B14'?'默认轻量':'完整混合',sub(k).length+'/'+one.length,clear(k),sub(k).length-clear(k)],k===missingKey)))}
        <p class="note">其他资料可能与问题部分相关。这里测的是候选是否消失，不能直接换算成生成错误率。</p></section>
        <section class="block"><div class="row"><h2>仍有候选的题目</h2>
        ${select('missingKey',{B15:'完整混合',B14:'默认轻量'},missingKey,'检索版本')}</div>
        ${pager(diff,c=>`<h3>${esc(c.query)}</h3><p>移除的条目　${ids(c.targets)}</p>
          <div class="split"><div><b>移除之前</b>${titles(ranking(missingKey)[c.i],c.targets)}</div>
          <div><b>移除之后</b>${titles(EXTRA.missing[missingKey][c.i],[])}</div></div>`)}
        </section>`;
}
function render(focus) {
    $('sample').hidden=tab==='model';
    document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.tab===tab)));
    document.querySelectorAll('[data-set]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.set===set)));
    const subset=cases.filter(c=>c.dataset===set);
    $('view').innerHTML=({retrieval,tools,model,missing})[tab](subset);
    if (focus && $(focus)) $(focus).focus({preventScroll:true});
}
function choose(k) {
    compare=k;
    const change=cases.some(c=>c.dataset===set && passed(c,full[c.i])!==passed(c,ranking(k)[c.i]));
    outcome=change?'diff':'all';
    kind='all';
}
document.addEventListener('click',e=>{
    const b=e.target.closest('button');
    if (!b || b.disabled) return;
    const data=b.dataset;
    if (b.id==='next' || b.id==='prev') {
        cursor+= b.id==='next'?1:-1;
        return render(b.id);
    }
    cursor=0;
    if (data.tab) tab=data.tab;
    if (data.set) {
        set=data.set;
        choose(compare);
        toolFilter=set==='挑战'?'error':'diff';
    }
    if (b.id==='expand') expanded=!expanded;
    if (data.compare) choose(data.compare);
    render(data.compare?'compare':b.id);
    if(data.compare) $('view').scrollIntoView({block:'start'});
});
document.addEventListener('change',e=>{
    const {id,value}=e.target;
    cursor=0;
    if (id==='compare') choose(value);
    if (id==='kind') kind=value;
    if (id==='outcome') outcome=value;
    if (id==='jump') cursor=Number(value);
    if (id==='toolKey') toolKey=value;
    if (id==='toolFilter') toolFilter=value;
    if (id==='missingKey') missingKey=value;
    render(id);
});
render();
})();
