// Only local templates supply markup and actions. Answers never supply raw HTML or URLs.
function learningMarkdown(source){
  const inline=s=>esc(s).replace(/`([^`]+)`|\*\*([^*]+)\*\*/g,
    (_,code,strong)=>code?'<code>'+code+'</code>':'<strong>'+strong+'</strong>');
  const rows=source.split(/\r?\n/), html=[];
  const numbered=/^\s*(\d{1,6})[.)]\s+(.+)$/;
  const cells=s=>s.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
  for(let i=0;i<rows.length;){
    const line=rows[i++], trimmed=line.trim();
    if(!trimmed)continue;
    if(trimmed.startsWith('~~~')||trimmed.startsWith('```')){
      const start=i;
      while(i<rows.length&&!rows[i].trim().startsWith(trimmed.slice(0,3)))i++;
      html.push('<pre>'+esc(rows.slice(start,i).join('\n'))+'</pre>');
      i++;continue;
    }
    if(line.includes('|')&&rows[i]?.includes('|')&&cells(rows[i]).every(s=>/^:?-{3,}:?$/.test(s))){
      const row=(s,tag)=>'<tr>'+cells(s).map(v=>'<'+tag+'>'+inline(v)+'</'+tag+'>').join('')+'</tr>';
      html.push('<div class="learn-table"><table><thead>'+row(line,'th')+'</thead><tbody>');
      i++;
      while(i<rows.length&&rows[i].includes('|'))html.push(row(rows[i++],'td'));
      html.push('</tbody></table></div>');continue;
    }
    if(numbered.test(line)){
      html.push('<ol>');
      let item=numbered.exec(line);
      while(item){
        html.push('<li value="'+item[1]+'">'+inline(item[2])+'</li>');
        item=numbered.exec(rows[i]);
        if(item)i++;
      }
      html.push('</ol>');
      continue;
    }
    if(/^#{1,6} /.test(line))html.push('<h3>'+inline(line.replace(/^#+ +/,''))+'</h3>');
    else if(/^> /.test(line))html.push('<blockquote>'+inline(line.slice(2))+'</blockquote>');
    else if(/^(-{3,}|\*{3,})$/.test(trimmed))html.push('<hr>');
    else if(/^[-*+] /.test(trimmed))html.push('<div class="learn-point">'+inline(trimmed.slice(2))+'</div>');
    else html.push('<p>'+inline(line)+'</p>');
  }
  return html.join('');
}

function learnButton(action,text,symbol='',style='',id='',tip=''){
  return `<button type="button" data-learn="${action}" data-id="${esc(id)}" class="${style}" ${tip?`title="${esc(tip)}"`:''}>${symbol?icon(symbol):''}${esc(text)}</button>`;
}

function learningNodeTitle(space,node){
  // An empty main conversation and pre-title notebooks used a fixed "主线" label.
  return !node.parent&&!node.titleSource&&node.title==='主线'?space.name:node.title;
}

// Flat traversal keeps deeply nested conversations out of both the DOM and JS call stack.
function learningIndex(space){
  const children=new Map(), anchors=new Map(), pending=new Set(), tree=[], counts=new Map();
  function append(map,key,n){
    if(!map.has(key))map.set(key,[]);
    map.get(key).push(n);
  }
  for(const n of Object.values(space.nodes)){
    if(n.parent){append(children,n.parent,n);append(anchors,n.anchor,n);}
    if(n.messages.some(m=>m.status==='pending'))pending.add(n.id);
  }
  const stack=[[space.nodes[space.root],0]];
  while(stack.length){
    const [node,depth]=stack.pop(), list=children.get(node.id)||[];
    tree.push({node,depth});
    for(let i=list.length-1;i>=0;i--)stack.push([list[i],depth+1]);
  }
  for(let i=tree.length-1;i>0;i--){
    const {node}=tree[i];
    const ready=node.messages.some(m=>m.kind==='ask'&&m.status==='done');
    counts.set(node.parent,(counts.get(node.parent)||0)+(counts.get(node.id)||0)+Number(ready));
  }
  const waiting=new Set((space.approvals||[]).map(r=>r.node));
  return {tree,counts,pending,anchors,waiting,progress:space.progress,rootTitle:learningNodeTitle(space,space.nodes[space.root])};
}

function learningOutline(index,current){
  return index.tree.map(({node:n,depth})=>{
    const label=depth?n.title:index.rootTitle, pending=index.pending.has(n.id);
    const error=!pending&&n.messages.at(-1)?.status==='error';
    return `<button type="button" data-learn="node" data-id="${esc(n.id)}" aria-current="${n.id===current}"
      title="${esc(label)}" style="--level:${Math.min(depth,9)}">
      ${depth?'<span class="learn-elbow"></span>':icon('layers',15)}
      ${depth>9?`<small>${depth} 层</small>`:''}<span class="learn-node-title">${esc(label)}</span>
      ${index.waiting.has(n.id)?'<small>等待确认</small>':pending?'<u class="running" aria-label="回答中"></u>':error?'<u class="blocked" aria-label="回答失败"></u>':''}
    </button>`;
  }).join('');
}

function learningChild(n,expanded){
  const questions=n.messages.filter(m=>m.kind==='ask');
  const open=expanded.has(n.id);
  return `<div class="learn-child">
    ${learnButton('node',n.title,'right','',n.id,questions[0]?.question)}
    ${questions.length>1?`<button type="button" data-learn="questions" data-id="${esc(n.id)}" aria-expanded="${open}">
      ${questions.length} 个问题 ${icon('down',13)}</button>
      <div class="learn-questions" ${open?'':'hidden'}>${questions.map((q,i)=>
        `<button type="button" data-learn="locate" data-id="${esc(n.id)}" data-message-id="${esc(q.id)}">
          <small>${i+1}</small><span>${esc(q.question)}</span></button>`).join('')}
      </div>`:''}
  </div>`;
}

function learningCopy(message,role){
  const label=role==='question'?'复制问题':'复制回答';
  return `<button type="button" class="mini" title="${label}" aria-label="${label}" data-learn="copy-${role}" data-id="${esc(message.id)}">
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
      <rect x="8" y="8" width="13" height="13" rx="3"/><path d="M15 8V6a3 3 0 0 0-3-3H6a3 3 0 0 0-3 3v6a3 3 0 0 0 3 3h2"/>
    </svg></button>`;
}

function learningElapsed(created){
  const seconds=Math.floor((Date.now()-Date.parse(created))/1000);
  if(!(seconds>=3))return '';
  return seconds<60?seconds+' 秒':Math.floor(seconds/60)+' 分 '+seconds%60+' 秒';
}

function learningPending(m,progress,waiting){
  const label=waiting?'等待确认':progress?.label||(m.kind==='summary'?'正在整理总结':'正在处理');
  return `${progress?.commentary?`<div class="learn-message learn-commentary">${learningMarkdown(progress.commentary)}</div>`:''}
    <div class="row learn-activity">
      <span role="status" class="${waiting?'':'learn-shimmer'}">${esc(label)}</span>
      <small aria-hidden="true">${esc(learningElapsed(m.created))}</small>
    </div>
    ${!waiting&&progress?.detail?`<p>${esc(progress.detail)}</p>`:''}`;
}

function learningFailure(m){
  const titles={
    usageLimitExceeded:'已达到 Codex 使用限额',rateLimitExceeded:'已达到请求频率上限',
    contextWindowExceeded:'已超出模型的上下文窗口',sessionBudgetExceeded:'已达到会话预算上限',
    projectSpendLimitExceeded:'已达到项目支出上限',organizationSpendLimitExceeded:'已达到组织支出上限',
    apiKeySpendLimitExceeded:'已达到 API 密钥支出上限',serverOverloaded:'服务器繁忙',
    unauthorized:'身份验证失败',modelNotFound:'找不到所选模型',sandboxError:'沙箱执行出错',
    httpConnectionFailed:'连接失败',responseStreamDisconnected:'连接已断开'
  };
  const title=Object.hasOwn(titles,m.errorCode)?titles[m.errorCode]:'';
  const date=Number.isSafeInteger(m.resetAt)?new Date(m.resetAt*1000):null;
  const reset=date&&Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',
    {month:'long',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'';
  return `<div class="learn-error" role="alert">
    <svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
      <circle cx="10" cy="10" r="8"/><path d="M10 6v4.5m0 3v.25" stroke-linecap="round"/></svg>
    <div>${title?`<strong>${esc(title)}</strong>`:''}
      <p>${esc(m.error||'未能完成这次回答')}</p>
      ${reset?`<small>额度重置时间为 <time datetime="${date.toISOString()}">${esc(reset)}</time></small>`:''}
      ${learnButton('retry','重试','refresh','light',m.id)}
    </div></div>`;
}

function learningEntry(m,index,expanded,waiting){
  const summary=m.kind==='summary', children=index.anchors.get(m.id)||[];
  let content;
  if(m.status==='pending'){
    content=`<div class="learn-pending">${learningPending(m,index.progress?.[m.id],waiting)}</div>`;
  }else if(m.status==='stopped'){
    content=`<div class="row learn-stopped"><small role="status">已停止生成</small>
      ${learnButton('retry','重试','refresh','link',m.id)}</div>`;
  }else if(m.status==='error'){
    content=learningFailure(m);
  }else{
    content=`<div class="learn-answer learn-message" aria-label="Codex 回复" data-answer="${esc(m.id)}">${learningMarkdown(m.answer)}</div>
      <div class="row learn-entry-tools">
        ${learningCopy(m,'answer')}
        ${learnButton('fork','分支追问','branch','link',m.id,'可先选中回答中的一段文字')}
        ${m.model?`<small>${esc(receiptLabel({actual:m.model,requested:m.options?.model,requestedEffort:m.options?.effort}))}</small>`:''}
        ${(m.options?.skills||[]).map(s=>`<small>$${esc(s.name)}</small>`).join('')}
      </div>
      ${children.length?`<div class="learn-children">${children.map(n=>learningChild(n,expanded)).join('')}</div>`:''}`;
  }
  const question=m.question||(summary?'总结当前会话和全部子分支':'');
  return `<article class="learn-entry" data-message="${esc(m.id)}">
    <div class="learn-user-wrap">
      <div class="learn-user learn-message" aria-label="我的提问">${learningMarkdown(question)}</div>
      <div class="learn-user-actions">
        ${m.created?`<time datetime="${esc(m.created)}">${esc(m.created.slice(11,16))}</time>`:''}
        ${learningCopy(m,'question')}
      </div>
    </div>
    ${summary?`<small class="learn-scope">${icon('spark',14)}分支总结 · ${m.scope?'包含 '+esc(m.scope)+' 个子分支':'仅当前会话'}</small>`:''}
    ${content}
  </article>`;
}

function learningTrash(action,label,id=''){
  return `<button type="button" class="mini learn-trash" data-learn="${action}" data-id="${esc(id)}"
    title="${label}" aria-label="${label}">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
      stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M3 6h18M9 6V3h6v3m-10 0 1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>
    </svg></button>`;
}

function learningDescendants(tree,id){
  // Preorder makes all descendants contiguous, including unfinished conversations.
  const start=tree.findIndex(row=>row.node.id===id), ids=[];
  if(start<0)throw Error('找不到要删除的分支');
  for(let i=start+1;i<tree.length&&tree[i].depth>tree[start].depth;i++)ids.push(tree[i].node.id);
  return ids;
}

function learningDeletePrompt({name,count,parent,whole}){
  const title=whole?'删除学习空间':'删除分支';
  return `<h2 id="learn-delete-title">${title}「${esc(name)}」？</h2>
    ${whole?`<p>将永久删除主线和全部 ${count} 个分支的学习记录。项目目录和工作文件会保留。</p>`:
      count?`<label><input type="radio" name="delete-mode" value="promote" checked>
        <span>只删除当前分支<small>保留全部 ${count} 个下级分支。直接子分支移到「${esc(parent)}」下，后续层级不变。</small></span></label>
      <label><input type="radio" name="delete-mode" value="subtree">
        <span>连同下级一起删除<small>删除当前分支和全部 ${count} 个下级分支，共 ${count+1} 个会话。</small></span></label>`:
        '<p>将永久删除这个分支中的全部问答。</p>'}
    <p>删除后无法恢复。</p>
    <div class="actions">${learnButton('cancel-delete','取消','','light')}
      ${learnButton('confirm-delete',whole?'删除空间':'删除分支','','learn-danger')}</div>`;
}

function learningLibrary(spaces,archive){
  const visible=spaces.filter(s=>!!s.archived===archive), archived=spaces.filter(s=>s.archived).length;
  const example=!archive&&!spaces.some(s=>s.example);
  return `<section class="wrap learn-library">
    <div class="heading">
      <div><h1>${archive?'已归档':'学习空间'}</h1><p>${archive?'恢复空间即可继续学习。':'沿主线阅读，遇到想深挖的概念，另开分支追问。'}</p></div>
      <div class="row">
        ${archive?learnButton('home','返回学习空间','back'):archived?learnButton('archived','已归档 · '+archived,'archive'):''}
        ${archive?'':learnButton('new','新建空间','plus','primary')}
      </div>
    </div>
    ${visible.map(s=>`<div class="row learn-shelf">
      <span class="emblem">${icon('branch',19)}</span>
      ${archive?'<div class="learn-label">':`<button type="button" data-learn="open" class="learn-label" data-id="${esc(s.id)}">`}
        <strong>${esc(s.name)} ${s.example?'<em>示例</em>':''}</strong>
        <small>${esc(s.count)} 个分支 · 上次读到 ${esc(s.activeTitle)}${s.project?' · '+esc(s.project.name):''}</small>
      ${archive?'</div>':'</button>'}
      <small class="learn-date">${esc(s.updated.slice(0,10))}</small>
      ${archive?learnButton('restore','恢复','refresh','light',s.id):
        `<button data-learn="rename" class="mini" aria-label="重命名" title="重命名" data-id="${esc(s.id)}">${icon('edit')}</button>
         <button data-learn="archive" class="mini" aria-label="归档" title="归档" data-id="${esc(s.id)}">${icon('archive')}</button>`}
      ${learningTrash('delete-space','删除学习空间',s.id)}
    </div>`).join('')}
    ${!visible.length&&!example?'<p class="empty">这里还没有学习空间</p>':''}
    ${example?`<div class="learn-example">
      <div><h2>${icon('branch',18)}OnlinePS 在 AML 中的定位</h2>
        <p>从一条短视频的推荐过程出发。点开「FID 是什么？」深入追问，再回到主线继续读。</p></div>
      ${learnButton('example','打开示例','right','light')}
    </div>`:''}
  </section>`;
}

function learningOptions(saved){
  return {model:saved?.model||'',effort:saved?.effort||'',skills:[]};
}

function learningForm(draft){
  return `<section class="wrap learn-form">
    <div><h1>新建学习空间</h1><p>从一个问题开始，随时可以在回答中选一段话，分支追问。</p></div>
    <label class="field">空间名称<input id="learn-name" maxlength="80" autocomplete="off" value="${esc(draft.name)}" placeholder="想学什么？"></label>
    <div class="field"><label for="learn-first">第一个问题（可选）</label>
      <div class="compose"><div class="compose-inner">
        <textarea id="learn-first" maxlength="12000" rows="3" placeholder="可以先请 Codex 列出学习主线…">${esc(draft.question)}</textarea>
        <div id="first-tools"></div>
      </div></div>
    </div>
    <div class="learn-project">
      ${draft.options?`<label class="field">关联项目目录（可选）
        <select id="learn-project"><option value="">不关联项目</option>
          ${draft.options.map((o,i)=>`<option value="${i}" ${draft.selected===String(i)?'selected':''}>${esc(o.name+' · '+o.root)}</option>`).join('')}
        </select></label>
        <small>${draft.options.length?'Codex 将在所选目录工作，按其权限和审批策略执行命令、联网或修改文件。':'未找到可用目录，仍可直接学习。'}</small>`:
        `${learnButton('project','关联项目','folder','light')}<small>可选，仅在需要结合本地代码学习时使用。</small>`}
    </div>
    <div class="actions">${learnButton('home','取消')}${learnButton('create','创建空间','','primary')}</div>
  </section>`;
}

function learningController({main,get,rpc,notify,execute}){
  const tools=createLearningTools({main,get,rpc,notify});
  const reader=learningReader({main,get,rpc,notify,tools,askDelete});
  let mode='list', active=false, spaces=[], draft={}, opened='';
  let deletion;
  function cancelDelete(){
    const dialog=get('dialog.learn-delete');
    dialog?.close();dialog?.remove();deletion=null;
  }
  function askDelete(info,remove){
    const dialog=main.ownerDocument.createElement('dialog');
    dialog.className='learn-delete';
    dialog.setAttribute('aria-labelledby','learn-delete-title');
    dialog.innerHTML=learningDeletePrompt(info);
    dialog.addEventListener('cancel',cancelDelete);
    main.append(dialog);
    deletion=remove;
    dialog.showModal();
    dialog.querySelector('[data-learn=cancel-delete]').focus();
  }
  async function deleteSpace(id){
    const book=await rpc({op:'learningGet',space:id});
    if(!active)return;
    const nodes=Object.keys(book.nodes);
    if(learningIndex(book).pending.size)throw Error('空间内还有会话正在回答，请先停止或等待完成');
    askDelete({whole:true,name:book.name,count:nodes.length-1},async()=>{
      await rpc({op:'learningDeleteSpace',space:id,name:book.name,nodes,confirm:true});
      reader.forget(nodes);
      await library(mode==='archived'&&spaces.filter(s=>s.archived).length>1);
      notify('学习空间已删除');
    });
  }
  async function library(archive=false){
    const data=await rpc({op:'learningList'});
    if(!active)return;
    mode=archive?'archived':'list';
    spaces=data.spaces;
    tools.destroy();
    main.innerHTML=learningLibrary(spaces,archive);
    main.scrollTop=0;
  }
  async function home(){
    active=true;
    if(mode==='reading')await reader.pause();
    await library();
  }
  function editName(button,id){
    if(get('#learn-title'))return get('#learn-title').focus();
    const row=button.closest('.learn-shelf');
    row.innerHTML=`<label class="learn-rename">
        <input id="learn-title" aria-label="新的空间名称" maxlength="80" value="${esc(spaces.find(s=>s.id===id).name)}">
        ${learnButton('save-name','保存','','primary',id)}${learnButton('home','取消')}</label>`;
    get('#learn-title').select();
  }
  function selectedProject(){
    const selected=draft.options?.[get('#learn-project')?.value];
    return selected?{id:selected.id,root:selected.root}:null;
  }
  function form(){
    mode='new';
    tools.destroy();
    main.innerHTML=learningForm(draft);
    tools.mount({host:get('#first-tools'),input:get('#learn-first'),options:draft.params,
      source:()=>({project:selectedProject()})});
    main.scrollTop=0;
    get('#learn-name').focus();
  }
  async function enter(request){
    const data=await rpc(request);
    mode='reading';opened=data.id;
    if(active)reader.open(data,data.active,request.op==='learningNew'&&!request.question?draft.params:null);
  }
  async function action(button){
    const {learn,id}=button.dataset;
    switch(learn){
      case 'home':return home();
      case 'archived':return library(true);
      case 'delete-space':return deleteSpace(id);
      case 'cancel-delete':return cancelDelete();
      case 'confirm-delete':{
        const choice=get('.learn-delete input:checked')?.value||'subtree', remove=deletion;
        cancelDelete();
        return remove(choice);
      }
      case 'rename':return editName(button,id);
      case 'save-name':{
        const name=get('#learn-title').value.trim();
        if(!name)throw Error('请填写空间名称');
        await rpc({op:'learningRename',space:id,name});
        return library();
      }
      case 'archive':case 'restore':{
        const archived=learn==='archive';
        await rpc({op:'learningArchive',space:id,archived});
        await library(!archived&&spaces.filter(s=>s.archived).length>1);
        notify(archived?'空间已归档，可在「已归档」中恢复':'空间已恢复');
        return;
      }
      case 'new':draft={params:learningOptions()};return form();
      case 'project':{
        const {catalog}=await rpc({op:'catalog'});
        draft.options=catalog.flatMap(p=>p.roots.map(root=>({name:p.name,id:p.id,root})));
        if(active){
          form();
          get('#learn-project').focus();
        }
        return;
      }
      case 'create':{
        const name=get('#learn-name').value.trim(),question=get('#learn-first').value.trim();
        if(!name)throw Error('请填写空间名称');
        await enter({op:'learningNew',name,project:selectedProject(),question,options:tools.selection()});
        draft={};return;
      }
      case 'open':return enter({op:'learningGet',space:id});
      case 'example':return enter({op:'learningExample'});
      default:if(mode==='reading')return reader.action(learn,id,button);
    }
  }
  main.addEventListener('input',({target:t})=>{
    if(t.id==='learn-name')draft.name=t.value;
    if(t.id==='learn-first')draft.question=t.value;
    if(t.id==='learn-project')draft.selected=t.value;
  });
  main.addEventListener('click',e=>{
    const button=e.target.closest('button[data-learn]');
    if(!e.isTrusted||!active||!button||button.disabled)return;
    execute(()=>action(button));
  });
  main.addEventListener('keydown',e=>{
    if(!active||!e.isTrusted||e.defaultPrevented||e.isComposing||e.keyCode===229||
       e.key!=='Enter'||e.repeat||e.shiftKey||e.altKey)return;
    const submit=e.target.id==='learn-node-title'?'save-node-title':
      e.target.id==='learn-title'?'save-name':e.target.id==='learn-question'?'send':
      (e.metaKey||e.ctrlKey)&&['learn-first','learn-name'].includes(e.target.id)?'create':null;
    if(!submit)return;
    e.preventDefault();
    const button=get(`[data-learn="${submit}"]`);
    if(button&&!button.disabled)execute(()=>action(button));
  });
  return {
    home,
    async show(){
      active=true;
      if(mode==='reading')return enter({op:'learningGet',space:opened});
      if(mode==='new')return form();
      return library(mode==='archived');
    },
    pause(){
      active=false;
      cancelDelete();
      tools.destroy();
      if(mode==='reading')reader.pause();
    },
    escape(){
      if(deletion){cancelDelete();return true;}
      if(tools.escape())return true;
      if(mode==='reading')return reader.escape();
      if(mode==='new'||get('#learn-title')){execute(home);return true;}
      return false;
    }
  };
}

// Explicit command for a custom focus, plus common standalone requests. Do not
// reroute ordinary follow-ups that happen to mention an earlier summary.
function requestsLearningSummary(text){
  const value=text.trim();
  return /^\/总结(?:\s|$)/.test(value)||
    /^(?:请|麻烦)?(?:你)?(?:帮我|给我)?(?:总结|汇总|小结)(?:一下|下)?(?:当前|本次|这次|刚才|之前|我们|全部|所有|目前|所学|以上|本分支|这段|[。！!？?\s]*$)/.test(value);
}

function learningDestination({fork,newBranch},text,anchor){
  if(fork)return 'fork';
  if(requestsLearningSummary(text))return 'summary';
  return newBranch&&anchor?'branch':'stay';
}

function learningReader({main,get,rpc,notify,tools,askDelete}){
  let space, node, index, selection, live=false, revision=0, timer, saveTimer;
  let saving=Promise.resolve(), mapView=true, folded=false;
  const graph=createLearningGraph(), splitter=createLearningSplitter();
  // Keep the main question intact while drafting a side question, even across tab switches.
  const drafts=new Map(), expanded=new Set();
  function forget(ids){
    for(const id of ids){drafts.delete(id);expanded.delete(id);}
    if(!live&&node&&ids.includes(node.id))space=node=index=null;
  }
  function draft(){
    if(!drafts.has(node.id))drafts.set(node.id,{text:'',fork:null,newBranch:false,params:learningOptions(space.preferences)});
    return drafts.get(node.id);
  }
  function save(target,activate=false){
    const payload={op:'learningPosition',space:space.id,node:target.id,scroll:target.scroll,activate};
    saving=saving.then(()=>rpc(payload)).catch(e=>notify('阅读位置未保存 · '+e.message,true));
    return saving;
  }
  function flush(){
    clearTimeout(saveTimer);
    const scroll=get('#learn-scroll');
    if(scroll?.clientHeight)node.scroll=Math.max(0,Math.round(scroll.scrollTop));
    return save(node);
  }
  function pause(){
    if(!live)return saving;
    live=false;revision++;clearTimeout(timer);graph.destroy();splitter.destroy();tools.destroy();
    selection=null;
    return flush();
  }
  function refresh(next){
    if(!next.nodes[node.id])return open(next);
    const view=get('#learn-scroll'), pos=view.scrollTop;
    const atEnd=view.scrollHeight-view.clientHeight-pos<=8;
    function follow(){
      // Let the status or error grow above the composer. Keep the start of
      // a long reply visible, and never jump when someone scrolled up to read.
      if(!atEnd)return;
      const last=get('.learn-entry:last-child');
      if(last)view.scrollTop+=Math.max(0,last.getBoundingClientRect().top-view.getBoundingClientRect().top);
    }
    const latest=learningIndex(next);
    const changedStatus=id=>!latest.pending.has(id)||index.waiting.has(id)!==latest.waiting.has(id);
    learningApprovals(get('#learn-approvals'),next,node,rpc,notify);
    // Leave drafts, selection, approval fields and the map intact on activity ticks.
    const pending=get('.learn-pending'), msg=node.messages.at(-1);
    if(pending&&!changedStatus(node.id)){
      const progress=next.progress?.[msg.id];
      if(JSON.stringify(progress)!==JSON.stringify(space.progress?.[msg.id])){
        pending.innerHTML=learningPending(msg,progress,latest.waiting.has(node.id));
      }else pending.querySelector('.learn-activity small').textContent=learningElapsed(msg.created);
    }
    if(![...index.pending].some(changedStatus)){
      space.approvals=next.approvals;
      space.progress=index.progress=next.progress;
      follow();
      return;
    }
    const changed=index.pending.has(node.id)&&changedStatus(node.id);
    // Keep the current local cursor. Reading progress may still be queued for saving.
    for(const n of Object.values(next.nodes))if(space.nodes[n.id])n.scroll=space.nodes[n.id].scroll;
    space=next;index=latest;node=space.nodes[node.id];
    get('.learn-tree').innerHTML=learningOutline(index,node.id);
    graph.update(space,node.id);
    if(!get('#learn-node-title'))showTitle();
    if(changed){
      get('#learn-log').innerHTML=transcript();
      view.scrollTop=pos;
    }
    controls();
    follow();
  }
  async function stop(button){
    const message=node.messages.at(-1);
    if(message?.status!=='pending')return;
    clearTimeout(timer);
    const mark=++revision;
    button.disabled=true;
    try{
      await rpc({op:'learningStop',space:space.id,node:node.id,message:message.id});
      const next=await rpc({op:'learningGet',space:space.id});
      if(!live||mark!==revision)return;
      refresh(next);
      get('#learn-question').focus({preventScroll:true});
    }finally{
      button.disabled=false;
      if(live&&mark===revision)poll();
    }
  }
  function poll(){
    clearTimeout(timer);
    if(!live||!index.pending.size)return;
    const mark=revision;
    timer=setTimeout(async()=>{
      try{
        const next=await rpc({op:'learningGet',space:space.id});
        if(!live||mark!==revision)return;
        refresh(next);
      }catch(e){
        if(live&&mark===revision)notify(e.message,true);
      }
      if(live&&mark===revision)poll();
    },1000);
  }
  function transcript(){
    if(!node.messages.length)return `<div class="learn-start"><h2>${esc(space.name)}</h2>
      <p>在下方写下第一个问题。收到回答后，点「分支追问」就能另开会话，保留这里的阅读位置。</p></div>`;
    return node.messages.map(m=>learningEntry(m,index,expanded,index.waiting.has(node.id))).join('');
  }
  function destination(){
    return learningDestination(draft(),get('#learn-question').value,latestAnswer(node));
  }
  function controls(){
    const {fork}=draft(), pending=index.pending.has(node.id);
    const input=get('#learn-question'), mode=destination();
    const summary=get('[data-learn="summary"]');
    const count=index.counts.get(node.id)||0;
    summary.innerHTML=icon('spark')+(count?'总结 · 含 '+count+' 个分支':'总结');
    summary.disabled=!!fork||pending||!node.messages.some(m=>m.status==='done');
    for(const button of main.querySelectorAll('[data-learn="retry"]'))button.disabled=pending;
    const send=get('[data-learn="send"]'), target=get('#learn-target');
    get('[data-learn="stop"]').hidden=!pending;
    send.hidden=pending&&!fork&&mode!=='branch';
    send.disabled=send.hidden||!input.value.trim();
    send.setAttribute('aria-label',mode==='branch'||fork?'新建分支并发送':mode==='summary'?'总结':'发送');
    target.hidden=!!fork||mode==='summary'||!latestAnswer(node);
    target.value=mode==='branch'?'branch':'stay';
    input.placeholder=fork?'从引用的回答继续追问…':mode==='branch'?'提问将在右侧新建分支，输入 $ 选择技能…':
      !node.messages.length?'提问，输入 $ 选择技能…':'继续当前会话…';
    const hint=get('#learn-mode');
    hint.textContent=fork?'新建分支':index.waiting.has(node.id)?'等待确认':!pending&&mode==='summary'?'总结当前会话和已完成的子分支':'';
    hint.hidden=!hint.textContent;
  }
  function composer(){
    const {fork,text}=draft(), input=get('#learn-question');
    const target=get('#learn-context');
    target.innerHTML=fork?`<div class="row learn-quote">
      ${icon('branch')}<span>${esc(fork.quote||node.messages.find(m=>m.id===fork.anchor)?.question)}</span>
      ${learnButton('cancel-fork','取消分支','close','mini')}
    </div>`:'';
    input.value=fork?fork.text:text;
    tools.mount({host:get('#learn-tools'),input,options:draft().params,
      source:()=>({space:space.id,summary:destination()==='summary'})});
    controls();
  }
  function source(){
    if(!node.parent)return '';
    const origin=space.nodes[node.parent].messages.find(m=>m.id===node.anchor);
    return `<div class="learn-source">
      ${learnButton('source','查看分叉处','branch','link')}
      <span>${esc(node.quote||origin?.question)}</span></div>`;
  }
  function heading(){
    const title=learningNodeTitle(space,node);
    return `<strong title="${esc(title)}">${esc(title)}</strong>
      <button type="button" class="mini" data-learn="rename-node" aria-label="重命名会话" title="重命名会话">${icon('edit',15)}</button>
      ${node.parent?learningTrash('delete-node','删除分支'):''}`;
  }
  function deleteNode(){
    const {id,parent}=node, sid=space.id;
    if(!parent)throw Error('主线只能随整个空间一起删除');
    const descendants=learningDescendants(index.tree,id);
    if([id,...descendants].some(key=>index.pending.has(key)))throw Error('分支内还有会话正在回答，请先停止或等待完成');
    askDelete({name:node.title,count:descendants.length,parent:learningNodeTitle(space,space.nodes[parent])},async mode=>{
      clearTimeout(timer);clearTimeout(saveTimer);
      const mark=++revision;
      try{
        await saving;
        const next=await rpc({op:'learningDeleteNode',space:sid,node:id,parent,mode,descendants,confirm:true});
        forget(mode==='subtree'?[id,...descendants]:[id]);
        if(!live||mark!==revision)return;
        open(next,parent);
        if(next.active!==parent)await save(node,true);
        notify(mode==='promote'?'已删除当前分支，保留所有下级分支':'已删除 '+(descendants.length+1)+' 个分支');
      }finally{
        if(live&&mark===revision)poll();
      }
    });
  }
  function showTitle(){
    get('.learn-node-heading').innerHTML=heading();
  }
  function editTitle(){
    get('.learn-node-heading').innerHTML=`
      <input id="learn-node-title" aria-label="会话标题" maxlength="80" autocomplete="off" value="${esc(learningNodeTitle(space,node))}">
      <button type="button" class="mini" data-learn="save-node-title" aria-label="保存标题" title="保存标题（Enter）">${icon('check')}</button>
      <button type="button" class="mini" data-learn="cancel-node-title" aria-label="取消改名" title="取消改名（Esc）">${icon('close')}</button>`;
    get('#learn-node-title').select();
  }
  function cancelTitle(){
    showTitle();
    get('[data-learn=rename-node]').focus({preventScroll:true});
  }
  async function saveTitle(){
    const input=get('#learn-node-title'), title=input.value.trim();
    if(!title){input.focus();throw Error('请填写会话标题');}
    // Discard an older in-flight snapshot while the rename is being saved.
    const mark=++revision;
    clearTimeout(timer);
    input.readOnly=true;
    try{
      const reply=await rpc({op:'learningRenameNode',space:space.id,node:node.id,title});
      if(!live||mark!==revision)return;
      node.title=reply.title;node.titleSource='manual';
      index=learningIndex(space);
      get('.learn-tree').innerHTML=learningOutline(index,node.id);
      graph.update(space,node.id);
      cancelTitle();
    }finally{
      input.readOnly=false;
      if(live&&mark===revision)poll();
    }
  }
  function open(data,current=data.active,initial=null){
    clearTimeout(saveTimer);splitter.destroy();tools.destroy();
    live=true;revision++;selection=null;
    space=data;node=data.nodes[current];index=learningIndex(data);
    if(initial)draft().params=initial;
    const parent=space.nodes[node.parent];
    main.innerHTML=`<div class="learn-room${mapView?' learn-map':''}${folded?' learn-folded':''}">
      <aside class="learn-aside">
        <div class="learn-book">
          <div class="row learn-book-actions">
            ${learnButton('home','学习空间','back')}<i></i>
            <div class="learn-views" role="group" aria-label="分支展示">
              <button data-learn="map" aria-pressed="${mapView}">${icon('branch',15)}导图</button>
              <button data-learn="list" aria-pressed="${!mapView}">列表</button>
            </div>
            ${learnButton('expand-map','展开','','mini','','展开导图')}
          </div>
          <div class="row learn-name"><h2 title="${esc(space.name)}">${esc(space.name)}</h2><i></i>
            <small>${index.tree.length} 个会话</small></div>
          ${space.project?`<small title="${esc(space.project.root)}">${icon('folder',14)}${esc(space.project.name)}</small>`:''}
        </div>
        <div id="learn-graph"></div>
        <nav class="learn-tree" aria-label="分支树">${learningOutline(index,node.id)}</nav>
      </aside>
      <div class="learn-splitter" role="separator" aria-label="调整导航与会话宽度" aria-orientation="vertical" tabindex="0"></div>
      <button type="button" class="learn-shade" data-learn="toggle" aria-label="收起分支树"></button>
      <div class="learn-reading">
        <div class="row learn-bar">
          ${learnButton('toggle','','space','learn-toggle','','展开或收起会话导航')}
          ${parent?learnButton('parent',parent.parent?'返回上级':'回到主线','back','',parent.id,learningNodeTitle(space,parent)):'<small>主线</small>'}
          <div class="learn-node-heading">${heading()}</div>
          ${learnButton('summary','总结','spark','light','','仅总结当前会话及全部子分支中已完成的问答')}
        </div>
        <div id="learn-scroll" tabindex="0" aria-label="阅读区">
          <div class="learn-column">${source()}<div id="learn-log">${transcript()}</div></div>
        </div>
        <div id="learn-approvals" aria-live="polite"></div>
        <div class="learn-foot">
          <div class="compose learn-column">
            <div id="learn-selection"></div>
            <div class="compose-inner">
              <div id="learn-context"></div>
              <textarea id="learn-question" rows="2" aria-label="输入学习问题" maxlength="12000"></textarea>
              <div class="row learn-input-actions">
                <div id="learn-tools"></div>
                <small id="learn-mode"></small>
                <select id="learn-target" aria-label="发送到" title="新分支继承到当前会话最后一条已完成的回答">
                  <option value="stay">本会话</option><option value="branch">新分支</option>
                </select>
                ${learnButton('send','','send','primary send','','Enter 发送 · Shift + Enter 换行')}
                <button type="button" class="primary send" data-learn="stop" title="停止生成" aria-label="停止生成" hidden>
                  <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="2" y="2" width="12" height="12" rx="2"/></svg>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>`;
    splitter.mount(get('.learn-room'));
    graph.mount(get('#learn-graph'),space,current);
    learningApprovals(get('#learn-approvals'),space,node,rpc,notify);
    composer();
    main.scrollTop=0;
    const scroll=get('#learn-scroll');
    scroll.scrollTop=node.scroll;
    scroll.addEventListener('scroll',()=>{
      if(!live||scroll!==get('#learn-scroll')||!scroll.clientHeight)return;
      node.scroll=Math.max(0,Math.round(scroll.scrollTop));
      clearTimeout(saveTimer);
      saveTimer=setTimeout(()=>save(node),400);
    });
    const here=get('.learn-tree [aria-current=true]');
    here?.scrollIntoView({block:'nearest'});
    if(!node.messages.length)get('#learn-question').focus({preventScroll:true});
    poll();
  }
  function displayMap(on){
    mapView=on;
    get('.learn-room').classList.toggle('learn-map',on);
    splitter.refresh();
    get('[data-learn=map]').setAttribute('aria-pressed',String(on));
    get('[data-learn=list]').setAttribute('aria-pressed',String(!on));
    if(!on){
      enlarge(false);
      get('.learn-tree [aria-current=true]')?.scrollIntoView({block:'nearest'});
    }
  }
  function enlarge(on){
    get('.learn-room').classList.toggle('learn-max',on);
    splitter.refresh();
    const button=get('[data-learn=expand-map]');
    button.textContent=on?'还原':'展开';
    button.title=on?'还原分栏':'展开导图';
  }
  function toggle(){
    const room=get('.learn-room');
    if(get('.learn-max'))return enlarge(false);
    if(main.clientWidth<=870){
      room.classList.toggle('learn-expanded');
      if(!mapView)get('.learn-tree [aria-current=true]')?.scrollIntoView({block:'nearest'});
    }else{
      folded=!folded;
      room.classList.toggle('learn-folded',folded);
      room.classList.remove('learn-expanded');
    }
    splitter.refresh();
  }
  function latestAnswer(n){
    return n.messages.findLast(m=>m.status==='done');
  }
  async function branchFrom(id){
    const last=latestAnswer(space.nodes[id]);
    if(!last)throw Error('请等第一条回答完成再分叉');
    await navigate(id);
    if(live)startFork(last.id);
  }
  async function navigate(id,anchor){
    await flush();
    if(!live)return;
    open(space,id);
    if(anchor){
      const entry=[...main.querySelectorAll('[data-message]')].find(e=>e.dataset.message===anchor);
      if(entry){
        entry.scrollIntoView({block:'start'});
        node.scroll=Math.round(get('#learn-scroll').scrollTop);
      }
    }
    await save(node,true);
  }
  async function submit(learn,id){
    const {fork}=draft();
    let request={space:space.id,node:node.id};
    if(learn==='send'){
      const question=get('#learn-question').value.trim();
      if(!question)return;
      const mode=destination();
      if(mode==='fork'||mode==='branch'){
        request={...request,op:'learningFork',question,anchor:fork?.anchor||latestAnswer(node).id,quote:fork?.quote||''};
      }else request={...request,op:mode==='summary'?'learningSummary':'learningAsk',question};
    }else if(learn==='summary')request={...request,op:'learningSummary'};
    else request={...request,op:'learningRetry',message:id};
    if(learn!=='retry')request.options=tools.selection();
    clearTimeout(timer);revision++;
    const input=get('#learn-question'),toolbar=get('#learn-tools');
    input.readOnly=true;toolbar.inert=true;
    try{
      await flush();
      const next=await rpc(request);
      if(learn!=='retry')draft().params.skills=[];
      if(learn==='send'){
        if(fork)draft().fork=null;
        else {draft().text='';draft().newBranch=false;}
      }
      if(!live)return;
      const created=request.op==='learningFork';
      open(next,created?next.active:node.id);
      if(!created){
        get('.learn-entry:last-child')?.scrollIntoView({block:'start'});
      }
    }finally{input.readOnly=false;toolbar.inert=false;poll();}
  }
  function resetSelection(){
    selection=null;
    get('#learn-selection')?.replaceChildren();
  }
  function startFork(anchor){
    const {fork}=draft();
    if(fork&&fork.text&&fork.anchor!==anchor)throw Error('请先发送或取消正在编辑的分支追问');
    const quote=selection?.anchor===anchor?selection.quote:'';
    if(quote.length>4000)throw Error('请缩短引用到 4,000 字以内');
    draft().fork={anchor,quote,text:fork?.text||''};
    resetSelection();composer();
    get('#learn-question').focus({preventScroll:true});
  }
  function cancelFork(){
    draft().fork=null;composer();
    get('#learn-question').focus({preventScroll:true});
  }
  main.addEventListener('change',({target:t})=>{
    if(!live||t.id!=='learn-target')return;
    draft().newBranch=t.value==='branch';
    controls();
    get('#learn-question').focus({preventScroll:true});
  });
  main.addEventListener('input',({target:t})=>{
    if(!live||t.id!=='learn-question')return;
    (draft().fork||draft()).text=t.value;
    controls();
  });
  main.addEventListener('mouseup',e=>{
    if(!live||!e.isTrusted||e.target.closest('[data-learn="fork"]'))return;
    resetSelection();
    const answer=e.target.closest('[data-answer]');
    if(!answer)return;
    const selected=main.getRootNode().getSelection?.()||main.ownerDocument.getSelection();
    const quote=selected?.toString().trim();
    if(!quote||!answer.contains(selected.anchorNode)||!answer.contains(selected.focusNode))return;
    selection={anchor:answer.dataset.answer,quote};
    get('#learn-selection').innerHTML=learnButton('fork','引用选中内容追问','branch','light',selection.anchor);
  });
  return {
    open,pause,forget,
    action(learn,id,button){
      if(!live)return;
      switch(learn){
        case 'copy-question':case 'copy-answer':{
          const message=node.messages.find(m=>m.id===id);
          const text=learn==='copy-question'?message.question:message.answer;
          return main.ownerDocument.defaultView.navigator.clipboard.writeText(text)
            .then(()=>notify('已复制')).catch(()=>notify('未能访问剪贴板，请选中文字复制',true));
        }
        case 'delete-node':return deleteNode();
        case 'rename-node':return editTitle();
        case 'save-node-title':return saveTitle();
        case 'cancel-node-title':return cancelTitle();
        case 'map':case 'list':return displayMap(learn==='map');
        case 'expand-map':return enlarge(!get('.learn-max'));
        case 'graph-fork':return branchFrom(id);
        case 'toggle':return toggle();
        case 'node':return navigate(id);
        case 'locate':return navigate(id,button.dataset.messageId);
        case 'questions':{
          if(expanded.has(id))expanded.delete(id);else expanded.add(id);
          button.setAttribute('aria-expanded',String(expanded.has(id)));
          button.nextElementSibling.hidden=!expanded.has(id);
          return;
        }
        case 'parent':return navigate(node.parent);
        case 'source':return navigate(node.parent,node.anchor);
        case 'fork':return startFork(id);
        case 'cancel-fork':return cancelFork();
        case 'stop':return stop(button);
        case 'send':case 'summary':case 'retry':return submit(learn,id);
      }
    },
    escape(){
      if(!live)return false;
      if(get('#learn-node-title')){cancelTitle();return true;}
      if(splitter.escape()||graph.escape())return true;
      if(get('.learn-max'))enlarge(false);
      else if(get('.learn-expanded'))toggle();
      else if(selection)resetSelection();
      else if(draft().fork)cancelFork();
      else return false;
      return true;
    }
  };
}

// Render requests outside the transcript. Never replace an active response on an unchanged poll.
function learningApprovals(host,space,node,rpc,notify){
  const pending=space.approvals||[];
  // Preserve input and focus on this branch when a sibling starts or finishes a request.
  const active=new Set(pending.map(r=>r.id));
  const existing=new Set();
  for(const card of [...host.children]){
    if(active.has(card.dataset.request))existing.add(card.dataset.request);
    else card.remove();
  }
  const labels={accept:'允许一次',acceptForSession:'本次会话允许',decline:'拒绝',cancel:'取消',
    turn:'本轮允许',session:'本次会话允许',submit:'提交回答'};
  for(const request of pending){
    if(existing.has(request.id))continue;
    const {method,params:p,choices}=request;
    const card=host.ownerDocument.createElement('section');
    card.className='learn-column learn-request';
    card.dataset.request=request.id;
    if(request.node===node.id)host.prepend(card);else host.append(card);
    if(request.node!==node.id){
      const name=space.nodes[request.node]?.title||'主线';
      card.innerHTML=learnButton('node','等待确认 · '+name,'branch','link',request.node);
      continue;
    }
    const input=method==='item/tool/requestUserInput', mcp=method==='mcpServer/elicitation/request';
    const title=input?'请补充信息':mcp?'来自 '+p.serverName+' 的请求':
      method.includes('fileChange')?'允许修改文件？':method.includes('permissions')?'授予额外权限？':'允许执行操作？';
    const fields={kind:'操作类型',command:'命令',cwd:'工作目录',grantRoot:'授权目录',networkApprovalContext:'网络访问',
      additionalPermissions:'额外权限',permissions:'权限',url:'地址',requestedSchema:'表单格式'};
    const detail=Object.keys(fields).filter(k=>p[k]!=null)
      .map(k=>fields[k]+' · '+(typeof p[k]==='string'?p[k]:JSON.stringify(p[k],null,2))).join('\n');
    card.innerHTML='<strong>'+esc(title)+'</strong><p>'+esc(p.reason||p.message||p.description||'')+'</p>'+
      (detail?'<pre dir="ltr">'+esc(detail)+'</pre>':'')+
      (input?p.questions.map((q,i)=>'<label>'+esc(q.question)+
        '<input autocomplete="off" type="'+(q.isSecret?'password':'text')+'" list="learn-choices-'+i+'"></label>'+
        '<datalist id="learn-choices-'+i+'">'+(q.options||[]).map(o=>'<option value="'+esc(o.label)+'">'+esc(o.description||'')+'</option>').join('')+'</datalist>').join(''):'')+
      (mcp&&p.mode!=='url'&&choices.includes('accept')?'<label>按上方表单填写 JSON 对象<textarea autocomplete="off">{}</textarea></label>':'')+
      '<div class="row">'+choices.map((c,i)=>{
        const label=typeof c==='string'?(mcp&&c==='accept'?'确认':labels[c]):'保存以下规则 · '+JSON.stringify(c);
        return '<button type="button" class="light" data-response="'+i+'">'+esc(label)+'</button>';
      }).join('')+'</div>';
    card.addEventListener('click',async event=>{
      const button=event.target.closest('[data-response]');
      if(!button||!event.isTrusted||card.inert)return;
      const choice=Number(button.dataset.response);
      try{
        card.inert=true;
        let values={};
        if(input&&choices[choice]==='submit'){
          const fields=card.querySelectorAll('input');
          values=Object.fromEntries(p.questions.map((q,i)=>[q.id,fields[i].value]));
        }
        if(mcp&&choices[choice]==='accept'&&card.querySelector('textarea')){
          values=JSON.parse(card.querySelector('textarea').value);
        }
        await rpc({op:'learningRespond',space:space.id,node:node.id,message:request.message,
                   request:request.id,choice,values});
        space.approvals=(space.approvals||[]).filter(r=>r.id!==request.id);
        card.remove();
      }catch(error){card.inert=false;notify(error.message,true);}
    });
  }
}
