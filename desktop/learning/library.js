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
