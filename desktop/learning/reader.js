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
  function refresh(reply){
    const next=reply.unchanged?{...space,progress:reply.progress,approvals:reply.approvals}:reply;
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
    const latest=reply.unchanged?
      {...index,progress:next.progress,waiting:new Set((next.approvals||[]).map(r=>r.node))}:
      learningIndex(next);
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
    if(index.pending.size===latest.pending.size&&![...index.pending].some(changedStatus)){
      space.version=next.version;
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
        const next=await rpc({op:'learningPoll',space:space.id,since:space.version||''});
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
