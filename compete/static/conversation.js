'use strict';
// 只按允许的标记创建节点，不把回复当成 HTML，禁止远程图片和任意链接。
const parser = window.markdownit({html:false,linkify:false,breaks:true,maxNesting:12});
const mathPattern = /^(?:\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$|\\\((.+?)\\\)|\\\[([\s\S]+?)\\\])/;
parser.inline.ruler.before('escape','formula',(state,silent) => {
    const m = state.src.slice(state.pos).match(mathPattern);
    if (!m || m[0].length > 512) return false;
    if (silent) { state.pos+=m[0].length; return true; }
    const token = state.push('formula','math',0);
    token.content = m.slice(1).find(Boolean);
    token.block = !!(m[1] || m[4]);
    state.pos += m[0].length;
    return true;
});
function answerBlock(text) {
    const block = el('div','','answer');
    const tags = new Set('p strong em s h1 h2 h3 h4 h5 h6 ol ul li table thead tbody tr th td blockquote'.split(' '));
    function paint(tokens,root) {
        const stack=[root];
        for (const t of tokens) {
            const parent = stack.at(-1);
            if (t.nesting === -1) { if (stack.length>1) stack.pop(); continue; }
            if (t.nesting === 1) {
                const node = el(tags.has(t.tag)?t.tag:'span','');
                if (t.tag==='table') {
                    const wrap = el('div','','tableScroll');
                    wrap.append(node); parent.append(wrap);
                } else parent.append(node);
                if (t.tag==='ol' && t.attrGet('start')) node.start=Number(t.attrGet('start'));
                stack.push(node);
            } else if (t.type==='inline') paint(t.children,parent);
            else if (t.type==='formula') {
                const math = el('span','','math');
                try {
                    katex.render(t.content,math,{output:'mathml',displayMode:t.block,trust:false,maxExpand:100,maxSize:8,strict:'error'});
                    parent.append(math);
                } catch { parent.append(t.content); }
            } else if (['softbreak','hardbreak'].includes(t.type)) parent.append(el('br',''));
            else if (['fence','code_block','code_inline'].includes(t.type)) parent.append(el(t.type==='code_inline'?'code':'pre',t.content));
            else if (t.type==='hr') parent.append(el('hr',''));
            else parent.append(document.createTextNode(t.content));
        }
    }
    try { paint(parser.parse(text.replace(/^•\s+/gm,'- '),{}),block); }
    catch { block.textContent=text; }
    return block;
}

let uploads=[];
function showUploads() {
    $('tray').hidden = !uploads.length;
    $('tray').replaceChildren(...uploads.map((file,i)=>{
        const chip=button(file.name+'  ×',()=>{ if(!busy){ uploads.splice(i,1); showUploads(); } });
        chip.type='button';
        chip.title='移除 '+file.name;
        return chip;
    }));
    if(uploads.length) $('tray').append(el('small','可直接发送。原件留在本机，在线时仅提供提取的指标或药名。'+
        (preference.archive && !selected().length?'本人报告将自动归档。':'当前不自动归档。')));
}
function clearUploads() { uploads=[]; showUploads(); $('upload').value=''; }
function addUploads(files) {
    if(busy) return;
    const all=uploads.concat([...files]);
    if(all.length>5 || all.some(f=>!f.size || f.size>8000000) || all.reduce((s,f)=>s+f.size,0)>10000000)
        return notice('一次最多 5 份，每份 8 MB，总共 10 MB。');
    uploads=all; showUploads(); $('question').focus();
}
$('attach').onclick=()=>$('upload').click();
$('upload').onchange=e=>{ addUploads(e.target.files); e.target.value=''; };
document.addEventListener('paste',e=>{
    if (!document.querySelector('dialog[open]') && e.clipboardData.files.length) {
        e.preventDefault(); addUploads(e.clipboardData.files);
    }
});
for (const name of ['dragover','drop']) document.addEventListener(name,e=>{
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    if (document.querySelector('dialog[open]')) return;
    $('composer').classList.toggle('drag',name==='dragover');
    if(name==='drop') addUploads(e.dataTransfer.files);
});
document.addEventListener('dragleave',e=>{ if(!e.relatedTarget) $('composer').classList.remove('drag'); });
async function sendAttachments(body){
    const form=new FormData();
    form.append('body',JSON.stringify(body));
    for(const file of uploads) form.append('files',file);
    const res=await healthFetch('/api/personal/attachments',{method:'POST',body:form});
    if(res.status===413) throw new Error('附件过大，请分批发送。');
    const data=await res.json();
    if (!res.ok) throw new Error(data.error || '解析失败');
    clearUploads();
    return data;
}
async function downloadOriginal(item){
    if(!confirm('原件含健康信息，将以明文下载到此设备。继续吗？')) return;
    const res=await healthFetch('/api/personal/original/'+encodeURIComponent(item.id));
    if(!res.ok) throw new Error('请解锁档案并核对原件。');
    const a=el('a','');
    a.href=URL.createObjectURL(await res.blob());
    a.download='检验报告'+item.original;
    a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
function reportPanel(d) {
    const panel=el('section','','reading');
    panel.append(el('strong','附件 '+d.index+' · '+d.kind),el('small',(d.date || '日期待核对')+(d.ocr?' · 图片识别，请对照原件':'')));
    if(d.rows.length) {
        const wrap=el('div','','tableScroll'), table=el('table',''), head=el('tr','');
        for(const name of ['项目','结果','原件范围','对照','与上次相比']) head.append(el('th',name));
        table.append(head);
        for(const v of d.rows){
            const row=el('tr','');
            for(const text of [v.label,v.value+' '+v.unit,v.reference||'—',v.verified?v.flag:'待核对',v.change||'—'])
                row.append(el('td',text,['偏高','偏低','待核对'].includes(text)?'flag':''));
            table.append(row);
        }
        wrap.append(table); panel.append(wrap);
    }
    const detail=el('details','');
    detail.append(el('summary','核对本机原文'+(d.skipped?' · '+d.skipped+' 行未转为测量':'')+'（前 4000 字）'),el('pre',d.preview));
    const note=el('small',d.notice);
    panel.append(detail,note);
    if(d.id){
        const undo=button('撤销本次归档',()=>task(async()=>{
            if(!confirm('移除这份原件和本次新增且未修改的测量？')) return;
            await api('personal/library',{action:'delete',id:d.id,confirmed:true});
            note.textContent='已撤销归档，保留手动修改的测量。'; undo.remove();
        }));
        panel.append(undo);
    }
    return panel;
}
