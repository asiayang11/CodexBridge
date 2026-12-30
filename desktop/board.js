// All user, repository and worker strings pass through esc before entering markup.
const esc = text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lines={
  chat:'<path d="M21 11.5a9 9 0 0 1-9.5 9 10 10 0 0 1-4-.9L3 21l1.4-4.4a9 9 0 1 1 16.6-5.1Z"/><path d="M8 10h8M8 14h5"/>',
  send:'<path d="M12 20V4m-7 7 7-7 7 7"/>',
  spark:'<path d="m10 3 2.3 6.7L19 12l-6.7 2.3L10 21l-2.3-6.7L1 12l6.7-2.3L10 3Zm9-2v6m-3-3h6"/>',
  layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
  plus:'<path d="M5 12h14M12 5v14"/>',
  search:'<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
  archive:'<path d="M3 4h18v4H3zM5 8v12h14V8m-9 4h4"/>',
  close:'<path d="m6 6 12 12M6 18 18 6"/>',
  folder:'<path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18"/>',
  board:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16M15 4v16"/>',
  down:'<path d="m6 9 6 6 6-6"/>',right:'<path d="m9 6 6 6-6 6"/>',
  back:'<path d="m10 5-7 7 7 7M3 12h18"/>',
  refresh:'<path d="M20 11a8 8 0 1 0-2 6M20 5v6h-6"/>',
  edit:'<path d="m15 5 4 4M4 20l5-1L21 7l-4-4L5 15z"/>',
  check:'<path d="m4 12 5 5L20 6"/>',
  branch:'<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M6 8.5v7M18 8.5V11a3 3 0 0 1-3 3h-5a4 4 0 0 0-3 2"/>',
  space:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>'
};
function icon(name,size=16) {return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${lines[name]}</svg>`;}
function btn(action,label,symbol='',tone='',id='',disabled=false) {
  return `<button type="button" class="${tone}" data-act="${action}" data-id="${esc(id)}" ${disabled?'disabled':''}>${symbol?icon(symbol):''}${esc(label)}</button>`;
}
function mini(action,tip,symbol,id='') {
  return `<button type="button" class="mini" title="${esc(tip)}" aria-label="${esc(tip)}" data-act="${action}" data-id="${esc(id)}">${icon(symbol,17)}</button>`;
}
const baseName=p=>p.split('/').pop();
const states={todo:'待规划',planning:'规划中',planned:'待审方案',running:'执行中',review:'自测通过',access_confirmed:'访问成功（人工确认）',blocked:'阻塞',stale:'待复核'};
const lanes=['待规划','进行中','待验收','已完成'];
function stage(f){
  const tasks=Object.values(f.tasks);
  if(f.accepted)return 3;
  if(f.planning?.status==='blocked')return 1;
  if(tasks.length && tasks.every(t=>t.state==='review'))return 2;
  return f.planning||tasks.some(t=>t.state!=='todo')?1:0;
}
function involved(f){
  return [...new Set([...Object.keys(f.tasks),...(f.planning?.candidates||[]).map(c=>c.target),
    ...(f.planning?.findings||[]).map(r=>r.target)])];
}
function createBoard(root,rpc,close){
  const get=s=>root.querySelector(s);
  const all=s=>Array.from(root.querySelectorAll(s));
  let spaces=[],catalog=[],space=null,features={},projects=[],capabilities=[],capabilityState={},screen='home',focusId='',busy=false,poll=0;
  let epoch=0,active=true,noticeTimer,query='',filter='',lastCatalog=null;
  let studying=false,resumeStudy=false;
  root.innerHTML=`<div class="app"><header>
    <button data-act="home" class="crumb" title="返回当前应用的空间列表">${icon('layers',20)}<span>${esc(title)}</span></button>
    <nav class="apps" aria-label="切换应用">
      <button data-act="collaborate" aria-pressed="true">${icon('board')}项目协作</button>
      <button data-act="learn" aria-pressed="false">${icon('branch')}分支学习</button>
    </nav>
    <div id="project-context"></div><i></i>${mini('exit','返回 Codex','close')}
    </header><main></main><main id="learn-main" hidden></main>
    <div id="layer"></div><div id="notice" role="status"></div></div>`;
  const main=get('main'),layer=get('#layer'),toast=get('#notice');
  function switchPanel(name){
    screen=name;
    all('.tab').forEach(el=>el.classList.toggle('on',el.dataset.act===(name==='board'?'tasks':name)));
    get('.workspace').classList.toggle('chatting',screen==='chat');
    get('#filter').hidden=screen==='closed';
    get('#q').placeholder=screen==='closed'?'搜索已关闭需求':screen==='projects'?'搜索项目、能力或接口':'搜索需求或项目';
    render();
    if(screen==='chat')talk.redraw();
  }
  const talk=conversationController({get,rpc,space:()=>space,features:()=>features,notify,
    showChat(){dismiss();switchPanel('chat');},
    async reload(){load(await rpc({op:'list',space:space.id}));render();},
    openForm:p=>form('',false,p),openFeature:detail,values:formValues,fill:fillDraft,
    confirmWrite(p){focusId=p.fid;return confirmation(p.action,'',p);}});
  function notify(message,danger=false){
    clearTimeout(noticeTimer);toast.textContent=message;
    toast.className=danger?'bad':'ok';
    noticeTimer=setTimeout(()=>toast.className='',danger?7000:3000);
  }
  const studyMain=get('#learn-main');
  const study=learningController({main:studyMain,get,rpc,notify,execute});
  function header(extra=''){
    get('#project-context').innerHTML=extra?icon('right',14)+extra:'';
  }
  async function application(learn){
    if(learn===studying||layer.childElementCount)return;
    if(studying)study.pause();
    studying=learn;
    epoch++;
    main.hidden=learn;
    studyMain.hidden=!learn;
    get('#project-context').hidden=learn;
    get('[data-act=learn]').setAttribute('aria-pressed',String(learn));
    get('[data-act=collaborate]').setAttribute('aria-pressed',String(!learn));
    if(learn)return study.show();
    if(!main.childElementCount)return home();
    if(screen==='home')return home();
    // Keep the project DOM intact, including unsent prompts and configuration edits.
    if(space&&screen!=='config'){
      load(await rpc({op:'list',space:space.id}));
      render();
    }
  }
  function dismiss(){layer.replaceChildren();main.inert=false;focusId='';}
  function modal(label,body,drawer=false){
    main.inert=true;
    layer.innerHTML=`<div class="veil"><section role="dialog" aria-modal="true" aria-label="${esc(label)}" class="${drawer?'drawer':'modal'}">
      <div class="top"><h2>${esc(label)}</h2>${mini('dismiss','关闭','close')}</div>${body}</section></div>`;
    get('.top button')?.focus({preventScroll:true});
  }
  async function execute(fn){
    if(busy)return;
    busy=true;get('.app').setAttribute('aria-busy','true');
    try{await fn();}catch(e){notify(e.message,true);}
    finally{
      busy=false;get('.app').removeAttribute('aria-busy');
      if(resumeStudy){
        resumeStudy=false;
        if(active&&studying)execute(study.show);
      }
    }
  }
  function page(name){epoch++;screen=name;dismiss();main.scrollTop=0;query='';filter='';}
  let choices=[],defaults='',defaultEffort='',settings={},catalogRequest=null,modelError='';
  const stages={default:'空间默认',plan:'分析规划',run:'实现与返工',chat:'协调与汇总',refine:'需求优化'};
  function selection(stage){
    return {model:settings[stage]||settings.default,
      effort:settings.efforts[stage]||(!settings[stage]?settings.efforts.default:'')};
  }
  function baseEffort(model){
    return !model||model===defaults?defaultEffort:choices.find(x=>x.id===model)?.defaultEffort;
  }
  function modelName(stage){
    const {model,effort}=selection(stage);
    return modelLabel(model||defaults||'Codex 默认',effort||baseEffort(model));
  }
  function paintModels(){
    for(const el of all('[data-stage]'))el.textContent=modelName(el.dataset.stage);
  }
  function load(data){
    features=data.features;projects=data.projects;capabilities=data.capabilities||[];
    capabilityState=data.capabilityState||{};settings=data.models;paintModels();
  }
  function fetchModels(refresh=false){
    if(!catalogRequest||refresh)catalogRequest=rpc({op:'models'}).then(r=>{
      choices=r.options;defaults=r.default;defaultEffort=r.defaultEffort;modelError='';paintModels();
    }).catch(e=>{choices=[];defaults='';defaultEffort='';modelError=e.message;catalogRequest=null;paintModels();});
    return catalogRequest;
  }
  function options(rows,value){
    if(value&&!rows.some(o=>o.id===value))rows.push({id:value,label:value+' · 不可用'});
    return rows.map(o=>`<option value="${esc(o.id)}" ${o.id===value?'selected':''}>${esc(o.label)}</option>`).join('');
  }
  function picker(stage,label,model){
    const batch=stage==='turn', inherits=!batch&&stage!=='default';
    const first=inherits?'跟随空间':'跟随 Codex';
    return `<div class="picker" data-picker="${stage}"><strong>${label}</strong>
      <select id="${batch?'turn-model':'model-'+stage}" aria-label="${label}模型">
        ${options([{id:'',label:first},...choices],model)}</select>
      <select id="${batch?'turn-effort':'effort-'+stage}" aria-label="${label}推理强度"></select></div>`;
  }
  function syncPickers(initial=null){
    const spaceModel=get('#model-default')?.value||defaults;
    for(const row of all('[data-picker]')){
      const k=row.dataset.picker,[model,effort]=row.querySelectorAll('select');
      const stage=k!=='turn'&&k!=='default', inherits=stage&&!model.value;
      const fallback=stage?spaceModel:defaults, id=model.value||fallback;
      model.options[0].textContent=(stage?'跟随空间':'跟随 Codex')+(fallback?' · '+fallback:'');
      const levels=choices.find(x=>x.id===id)?.efforts||[];
      const base=(inherits&&get('#effort-default').value)||baseEffort(id);
      const label=(inherits?'跟随空间':'默认')+(base?' · '+effortName(base):'');
      const current=initial?initial[k]:effort.value;
      const value=(initial||levels.includes(current))?current:'';
      effort.innerHTML=options([{id:'',label},...levels.map(id=>({id,label:effortName(id)}))],value);
      effort.disabled=!levels.length&&!value;
    }
  }
  async function modelSettings(){
    await fetchModels(true);
    modal('阶段模型',`<div class="body model-settings"><p>仅应用于「${esc(space.name)}」此后发起的任务。</p>
      ${modelError?`<p class="red">模型清单加载失败 · ${esc(modelError)}</p>`:''}
      <div class="picker headings"><span>阶段</span><span>模型</span><span>推理强度</span></div>
      ${Object.entries(stages).map(([k,label])=>picker(k,label,settings[k])).join('')}
      <small>分析规划只读。确认写入后，按「实现与返工」的设置执行。<br>单独选择模型时，推理强度默认使用该模型的设置。</small>
      </div>${footer('save-models','保存设置')}`);
    syncPickers(settings.efforts);
  }
  async function saveModels(){
    const read=prefix=>Object.fromEntries(Object.keys(stages).map(k=>[k,get('#'+prefix+'-'+k).value]));
    const models={...read('model'),efforts:read('effort')};
    const data=await rpc({op:'setModels',space:space.id,previous:settings,models});
    settings=data.models;paintModels();dismiss();notify('已保存当前空间的模型设置');
  }
  async function home(){
    const data=await rpc({op:'spaces'});spaces=data.spaces;space=null;
    if(!spaces.length)return configure();
    page('home');header();
    main.innerHTML=`<div class="wrap"><div class="heading"><div><h1>我的空间</h1><p>${spaces.length} 个空间</p></div>${btn('new-space','新建空间','plus','primary')}</div>
      <div class="tiles">${spaces.map((s,i)=>`<article class="tile">
      <div class="row"><span class="emblem tint${i%4}">${icon('layers',21)}</span><i></i>${mini('config','空间设置','edit',s.id)}</div>
      <button class="tile-open" data-act="enter" data-id="${esc(s.id)}">${esc(s.name)}</button>
      <p>${s.links.length} 个项目 <b>·</b> ${s.links.reduce((n,l)=>n+l.roots.length,0)} 个目录 <b>·</b> ${s.count} 项需求${s.closedCount?` <b>·</b> ${s.closedCount} 已关闭`:''}</p>
      <div class="pills">${s.links.slice(0,3).map(l=>`<code>${esc(baseName(l.roots[0]))}</code>`).join('')}${s.links.length>3?'…':''}</div></article>`).join('')}</div></div>`;
  }
  async function configure(existing=null){
    page('config');header(`<strong>${existing?'空间设置':'新建空间'}</strong>`);
    const links=new Map((existing?.links||[]).map(l=>[l.id,new Set(l.roots)]));
    lastCatalog={existing,links};
    main.innerHTML=`<div class="wrap setup">
      <div class="heading"><div><h1>${existing?'空间设置':spaces.length?'新建空间':'创建第一个空间'}</h1>
      <p>把一起交付的项目放在同一个看板，按需求分配任务、跟进执行和验收。</p></div></div>
      <div class="split"><section class="library">
      <div class="row"><h2>关联 Codex 项目</h2><span id="total"></span><i></i>${mini('reload-catalog','重新获取项目','refresh')}</div>
      <label class="search">${icon('search')}<input type="search" id="find-project" placeholder="搜索项目或目录" autocomplete="off"></label>
      <div id="library"><div class="empty">正在读取本机项目…</div></div></section>
      <aside class="selection"><label class="field">空间名称<input id="space-name" required maxlength="80" value="${esc(existing?.name||'')}" placeholder="输入空间名称" autocomplete="off"></label>
      <div class="divider"></div><div class="row"><h2>已选项目</h2><i></i><span id="count"></span></div>
      <div id="chosen"></div><div id="warning"></div>
      <div class="actions">${spaces.length?btn('home','取消','','light'):''}${btn('save-space',existing?'保存修改':'创建空间',existing?'check':'plus','primary','',true)}</div>
      </aside></div></div>`;
    get('#space-name').focus();
    fetchProjects();
  }
  async function fetchProjects(){
    const requested=lastCatalog;
    try{
      const reply=await rpc({op:'catalog'});
      if(screen!=='config'||requested!==lastCatalog)return;
      catalog=reply.catalog;
      get('#total').textContent=catalog.length;
      get('#library').innerHTML=catalog.map((p,i)=>`<div class="project" data-p="${i}">
        <div class="row"><label class="check"><input type="checkbox" data-project="${i}"><span class="folder">${icon('folder',19)}</span>
        <span class="clip"><strong>${esc(p.name)}</strong><small title="${esc(p.roots[0])}">${esc(p.roots[0])}</small></span></label>
        ${p.roots.length>1?`<button data-act="expand" data-id="${i}" class="link">${p.roots.length} 个目录 ${icon('down',14)}</button>`:''}</div>
        ${p.roots.length>1?`<div class="roots" hidden>${p.roots.map((r,j)=>`<label class="check"><input type="checkbox" data-root="${i}" data-n="${j}"><span>${esc(r)}</span></label>`).join('')}</div>`:''}</div>`).join('')+'<div id="no-project" class="empty" hidden>没有匹配的项目</div>';
      filterCatalog();updateSelection();
    } catch(err){if(screen==='config'&&requested===lastCatalog)get('#library').innerHTML=`<div class="empty">${esc(err.message)}<br>${btn('reload-catalog','重新获取','refresh','light')}</div>`;}
  }
  function filterCatalog(){
    const q=get('#find-project').value.toLowerCase().trim();
    let count=0;
    all('[data-p]').forEach(row=>{
      const p=catalog[+row.dataset.p];
      row.hidden=![p.name,...p.roots].join(' ').toLowerCase().includes(q);
      if(!row.hidden)count++;
    });
    if(get('#no-project'))get('#no-project').hidden=count>0;
  }
  function updateSelection(){
    const {links}=lastCatalog,roots=new Set(),dup=new Set();
    all('[data-project]').forEach(input=>{
      const p=catalog[+input.dataset.project],set=links.get(p.id);
      input.checked=!!set?.size;input.indeterminate=!!set?.size && set.size<p.roots.length;
      input.closest('.project').classList.toggle('selected',input.checked);
    });
    all('[data-root]').forEach(input=>{
      const p=catalog[+input.dataset.root];input.checked=links.get(p.id)?.has(p.roots[+input.dataset.n])||false;
    });
    get('#chosen').innerHTML=Array.from(links,([id,set])=>{
      const p=catalog.find(x=>x.id===id);
      for(const path of set){if(roots.has(path))dup.add(baseName(path));roots.add(path);}
      return `<div class="row pick"><span class="clip"><strong>${esc(p?.name||'已失效项目')}</strong><small>${esc([...set].map(baseName).join(' · '))}</small></span>${mini('unselect','取消关联','close',id)}</div>`;
    }).join('') || `<div class="hint">${icon('branch',24)}<p>从左侧选择项目。多目录项目可展开，只关联需要的仓库。</p></div>`;
    get('#count').textContent=links.size+' 项 · '+roots.size+' 个目录';
    const removed=lastCatalog.existing?.links.some(l=>l.roots.some(r=>!links.get(l.id)?.has(r)));
    get('#warning').textContent=dup.size?'目录重复：'+[...dup].join('、')+'。展开项目，保留一处关联。':
      removed?'保存后会移除已取消关联仓库在本空间的能力结论和手动补充。':'';
    get('[data-act="save-space"]').disabled=!!dup.size||!get('#space-name').value.trim();
  }
  async function saveSpace(){
    const {existing,links}=lastCatalog;
    const reply=await rpc({...(existing?{op:'spaceEdit',space:existing.id,rev:existing.rev}:{op:'spaceNew'}),
      name:get('#space-name').value.trim(),links:Array.from(links,([id,paths])=>({id,roots:[...paths]}))});
    spaces=reply.spaces;await enter(reply.space);notify(existing?'空间设置已保存':'空间已创建');
  }

  function view(data){
    load(data);space=spaces.find(s=>s.id===data.space);
    if(!space)throw Error("空间已更新，请返回重试");
    page('board');
    header(`<select id="switch" aria-label="切换空间">${spaces.map(s=>`<option value="${esc(s.id)}" ${s.id===space.id?'selected':''}>${esc(s.name)}</option>`).join('')}</select>`);
    main.innerHTML=`<div class="workspace">
      <div class="heading"><div><h1>${esc(space.name)}</h1><p>${space.links.length} 个关联项目 <b>·</b> ${space.links.reduce((n,p)=>n+p.roots.length,0)} 个目录</p></div>
      <div class="row">${btn('models','阶段模型','branch','light')}${btn('config','空间设置','edit','light',space.id)}${btn('new','新建需求','plus','primary')}</div></div>
      <div class="model-strip"><span>规划 <strong data-stage="plan"></strong></span><span>执行 <strong data-stage="run"></strong></span></div>
      <div class="tools"><button class="tab on" data-act="tasks">${icon('board')} 需求看板</button>
      <button class="tab" data-act="chat">${icon('chat')}协调对话</button>
      <button class="tab" data-act="projects">${icon('folder')} 关联项目</button>
      <button class="tab" data-act="closed">${icon('archive')} 已关闭 <span id="closed-count"></span></button><i></i>
      <label class="search compact">${icon('search')}<input type="search" id="q" placeholder="搜索需求或项目"></label>
      <select id="filter" aria-label="按项目筛选"><option value="">全部项目</option>${space.links.map(l=>`<option value="${esc(l.id)}">${esc(projects.find(p=>p.id===l.id)?.label)}</option>`).join('')}</select>
      ${mini('refresh','刷新并核对仓库','refresh')}</div><div id="content"></div>${composeBar()}</div>`;
    render();talk.setup();paintModels();fetchModels();
  }
  async function enter(id){view(await rpc({op:'list',space:id}));}
  function card(fid,f){
    const tasks=Object.entries(f.tasks);
    const urgent=tasks.find(([,t])=>t.state==='blocked'||t.state==='stale');
    const manual=tasks.filter(([,t])=>t.state==='access_confirmed').length;
    const checked=manual&&tasks.every(([,t])=>['planned','access_confirmed'].includes(t.state));
    const p=f.planning, blocked=p?.status==='blocked';
    const info=blocked?'待处理':p?.status==='running'?'自主规划中':checked?(tasks.length-manual)+' 份回执 · '+manual+' 项人工确认':f.accepted?'已验收':f.verification?.passed?'联测通过':f.verification?'联测失败':urgent?states[urgent[1].state]:stage(f)===2?'待联测':tasks.some(([,t])=>t.state==='planned')?'待审方案':'';
    return `<button class="card" data-act="detail" data-id="${esc(fid)}">
      <span class="row"><small>${esc(fid)}</small><i></i>${info?`<em class="${blocked||urgent||info==='联测失败'?'red':''}">${esc(info)}</em>`:''}</span>
      <strong>${esc(f.title)}</strong><span class="abstract">${esc(urgent?.[1].risk||p?.questions?.[0]||(!p?.locked&&p?.step)||f.criteria)}</span>
      <span class="pills">${tasks.length?tasks.map(([k,t])=>`<code title="${esc(k)} · ${states[t.state]}"><u class="${t.state}"></u>${esc(k)}</code>`).join(''):p?(involved(f).map(k=>`<code>${esc(k)}</code>`).join('')||'自主规划'):'待分配项目'}</span></button>`;
  }
  function render(){
    const content=get('#content');if(!content)return;
    const closed=Object.entries(features).filter(([,f])=>f.closed);
    get('#closed-count').textContent=closed.length||'';
    if(screen==='chat'){
      if(!get('#transcript'))content.innerHTML=conversationPane();
      return;
    }
    const q=query.toLowerCase(),sx=content.scrollLeft,sy=content.scrollTop;
    if(screen==='closed'){
      const matches=closed.filter(([id,f])=>[id,f.title,f.description,f.criteria].join(' ').toLowerCase().includes(q))
        .sort(([,a],[,b])=>b.archives.at(-1).closedAt.localeCompare(a.archives.at(-1).closedAt));
      content.innerHTML=`<section class="closed-list">${matches.map(([id,f])=>{
        const round=f.archives.at(-1);
        return `<button class="closed-row" data-act="detail" data-id="${esc(id)}">
          <code>${esc(id)}</code><span><strong>${esc(f.title)}</strong>
          <small>${esc(round.closedAt.slice(0,16).replace('T',' '))} 关闭 · 已解除 ${Object.keys(round.tasks).length} 项任务关联</small></span>
          ${icon('right')}</button>`;
      }).join('')||`<p class="empty">${q?'没有匹配的已关闭需求':'暂无已关闭的需求'}</p>`}</section>`;
      content.scrollTop=sy;
      return;
    }
    if(screen==='projects'){
      const profiles=new Map(capabilities.map(c=>[c.target,c]));
      const groups=new Map(projects.filter(p=>p.roots.length>1).map(p=>[p.id,p]));
      const cards=projects.filter(p=>p.roots.length===1&&(!filter||filter===p.id)).map(p=>{
        const profile=profiles.get(p.target),group=groups.get(p.id),state=capabilityState[p.target];
        const terms=[p.label,p.target,p.roots[0],group?.target,profile?.role,...(profile?.interfaces||[]),state?.note];
        if(!terms.join(' ').toLowerCase().includes(q))return '';
        return projectCapability(p,profile,state||{status:'idle'},group);
      });
      content.innerHTML=`<div class="project-grid">${cards.join('')}</div>`;
      content.scrollTop=sy;
      if(!get('.repo'))content.innerHTML=`<div class="empty">${space.links.length?'没有匹配的项目':'暂未关联项目'}<br>${btn('config','管理关联','edit','light',space.id)}</div>`;
      return;
    }
    const rows=Object.entries(features).reverse().filter(([id,f])=>{
      if(f.closed)return false;
      const keys=involved(f);
      return [id,f.title,f.description,f.criteria,...keys].join(' ').toLowerCase().includes(q) &&
        (!filter||keys.some(k=>projects.some(p=>p.target===k&&p.id===filter)));
    });
    content.innerHTML=`<div class="lanes">${lanes.map((name,i)=>{
      const group=rows.filter(([,f])=>stage(f)===i);
      return `<section class="lane"><div class="row"><u class="phase${i}"></u><strong>${name}</strong><small>${group.length}</small><i></i>${i===0?mini('new','添加需求','plus'):''}</div>
       ${group.map(([id,f])=>card(id,f)).join('')||(i===0?btn('new','添加需求','plus','add-card'):'<div class="ghost">暂无需求</div>')}</section>`;
    }).join('')}</div>`;
    content.scrollLeft=sx;content.scrollTop=sy;
  }
  const opts=(target='')=>projects.map(p=>`<option value="${esc(p.target)}" ${target===p.target?'selected':''}>${esc(p.target)}${p.available?'':' · 目录不可用'}</option>`).join('');
  function openCapability(target){
    const project=projects.find(p=>p.target===target&&p.roots.length===1);
    if(!project||!capabilityState[target])throw Error('项目已变化，请刷新项目列表');
    modal('项目能力 · '+target,capabilityDrawer(project),true);
    paintModels();syncCapability(true);
  }
  function syncCapability(saved=false){
    const panel=get('.capability-detail'),target=panel.dataset.target;
    const input=get('#capability-note'),state=capabilityState[target];
    if(!state||(!saved&&panel.dataset.rev!==state.rev&&input.value!==input.defaultValue)){
      get('#cap-conflict').hidden=false;
      capabilityControls();return;
    }
    if(!saved&&panel.dataset.rev===state.rev)return;
    const project=projects.find(p=>p.target===target);
    const profile=capabilities.find(p=>p.target===target);
    const wasRunning=panel.dataset.state==='running',running=state.status==='running';
    panel.dataset.state=state.status;panel.dataset.rev=state.rev;
    get('.cap-result').innerHTML=capabilityResult(project,profile,state);
    input.defaultValue=input.value=state.note||'';
    get('#cap-note-time').textContent=state.noteUpdated?'上次保存 '+state.noteUpdated.slice(0,16).replace('T',' '):'';
    get('#cap-conflict').hidden=true;
    const analyze=get('[data-act=analyze-capability]');
    analyze.innerHTML=icon('refresh')+(running?'正在分析':profile?'重新生成':'开始分析');
    analyze.disabled=running||!project.available;
    capabilityControls();
    if(wasRunning&&!running)notify(state.status==='failed'?'能力分析失败，请查看原因':'项目能力已更新',state.status==='failed');
  }
  function capabilityControls(){
    const input=get('#capability-note'),running=get('.capability-detail').dataset.state==='running';
    const conflict=!get('#cap-conflict').hidden;
    input.readOnly=running;
    get('#cap-note-count').textContent=input.value.length+' / 4000';
    get('[data-act=clear-capability]').disabled=running||!input.value;
    get('[data-act=save-capability]').disabled=running||conflict||input.value.trim()===input.defaultValue;
    if(conflict)get('[data-act=analyze-capability]').disabled=true;
  }
  async function saveCapability(analyze){
    const {target,rev}=get('.capability-detail').dataset;
    const input=get('#capability-note'),note=input.value.trim();
    epoch++;input.readOnly=true;
    try{
      const reply=await rpc({op:analyze?'analyzeCapability':'saveCapability',space:space.id,target,rev,note,
        ...(analyze?{confirm:true}:{})});
      load(reply);render();syncCapability(true);
      notify(analyze?'已开始只读分析，可关闭详情稍后查看':note?'补充已保存':'补充已清空');
    }finally{capabilityControls();}
  }
  function taskLine(row={}){
    return `<div class="task-line"><div class="row"><select class="target" aria-label="选择执行项目">${opts(row.target)}</select><i></i>${mini('delete-line','移除任务','close')}</div>
      <textarea class="scope" rows="2" placeholder="这个项目负责什么？需要怎样验证？">${esc(row.scope)}</textarea><div class="deps"></div></div>`;
  }
  function deps(){
    const rows=all('.task-line');
    const auto=get('[data-act=autoplan]');
    if(auto){
      auto.disabled=!!rows.length;
      get('#plan-help').textContent=rows.length?'已指定任务。移除全部任务后可改用自主规划。':'只需写需求描述。协调 Agent 将只读分析本空间的仓库，选择项目并核对接口。修改代码前另行确认。';
      get('[data-act=save-feature]').className=rows.length?'primary':'light';
    }
    const names=get('#add-only')?Object.keys(features[focusId].tasks):rows.map(row=>row.querySelector('select').value);
    for(const row of rows){
      const field=row.querySelector('.deps'),val=row.querySelector('select').value;
      const selected=Array.from(field.querySelectorAll('input:checked'),el=>el.value);
      const options=[...new Set(names)].filter(k=>k!==val);
      field.innerHTML=options.length?'实施前等待（可选）'+options.map(k=>`<label><input type="checkbox" value="${esc(k)}" ${selected.includes(k)?'checked':''}>${esc(k)}</label>`).join(''):'';
    }
  }
  function addLine(){
    const used=all('.target').map(x=>x.value);
    const choice=projects.find(p=>!used.includes(p.target)&&p.roots.length===1&&!Object.keys(features[focusId]?.tasks||{}).includes(p.target));
    get('#rows').insertAdjacentHTML('beforeend',taskLine({target:choice?.target}));deps();
    all('.task-line').at(-1).scrollIntoView({block:'nearest'});
  }
  const footer=(action,label,cancel='dismiss')=>`<div class="actions">${btn(cancel,'取消','','light')}${btn(action,label,'','primary')}</div>`;
  function formValues(){
    return {title:get('#feature-name').value.trim(),description:get('#description').value.trim(),
            criteria:get('#criteria').value.trim(),tasks:collect()};
  }
  function fillDraft(p,withTasks){
    if(withTasks&&p.tasks.some(t=>!projects.some(proj=>t.target===proj.target)))throw Error('关联项目已变更，请重新生成草稿');
    get('#feature-name').value=p.title||'';
    get('#criteria').value=p.criteria||'';
    get('#description').value=p.description||'';
    if(withTasks){
      get('#rows').innerHTML=p.tasks.map(t=>taskLine(t)).join('');deps();
      all('.task-line').forEach((row,i)=>row.querySelectorAll('.deps input').forEach(c=>c.checked=p.tasks[i].after.includes(c.value)));
    }
  }
  async function form(fid='',add=false,proposal=null){
    focusId=fid;const f=features[fid];const source=proposal||f;
    const automatic=!f&&!add&&projects.length>0;
    const assigning=f?.archives?.length&&!Object.keys(f.tasks).length&&!add;
    modal(add?'追加项目任务':assigning?fid+' · 重新分析与分配':f?'编辑需求':'新建需求',`<div class="body">
      ${automatic?`<div class="auto-intro"><div class="row"><strong>${icon('branch')}自主规划</strong><small data-stage="plan"></small></div><p id="plan-help"></p></div>`:''}
      ${assigning?'<p>已重新打开。请按当前项目确认分工，保存后再派发只读规划。</p>':''}
      ${add?'<div id="add-only"></div>':`<label class="field">需求名称<input id="feature-name" placeholder="${automatic?'自主规划时可留空':'描述要交付的功能'}" maxlength="140" value="${esc(f?.title)}"></label>
      <label class="field">需求描述<textarea id="description" rows="3" maxlength="12000" placeholder="先写下你想解决的问题、场景或限制，协调 Agent 可以帮你补充细节。"></textarea></label>
      <details class="original" ${source?.original?'':'hidden'}><summary>最初的描述</summary><p class="copy" id="raw-text">${esc(source?.original)}</p></details>
      ${refinePane()}
      <label class="field">共同验收条件<textarea id="criteria" rows="3" placeholder="${automatic?'自主规划时可留空，或补充':'写下'}接口约定、关键场景和通过条件">${esc(f?.criteria)}</textarea></label>`}
      <div class="row"><h3>分配项目任务</h3><i></i>${!add&&projects.length?btn('add-line','添加项目','plus','link'):''}</div>
      <div id="rows"></div>
      ${!projects.length?'<p>可先保存需求，再到空间设置关联项目。</p>':'<p class="tip">指定任务后，先保存需求，再从详情派发只读规划。前置任务只限制实施顺序。</p>'}</div>
      ${automatic?`<div class="actions">${btn('dismiss','取消')}${btn('save-feature','保存需求','','light')}${btn('autoplan','开始自主规划','branch','primary')}</div>`:footer('save-feature',add?'追加任务':'保存需求',f?'back':'dismiss')}`);
    if(add)addLine();
    else {
      if(source)fillDraft(proposal||{...f,tasks:Object.entries(f.tasks).map(([target,t])=>({target,...t}))},true);
      if(automatic&&!source)deps();
      get(automatic&&!source?'#description':'#feature-name').focus();
      paintModels();await talk.setupForm(fid,source);
    }
  }
  function collect(){
    return all('.task-line').map(row=>({target:row.querySelector('select').value,
      scope:row.querySelector('.scope').value.trim(),after:Array.from(row.querySelectorAll('.deps input:checked'),c=>c.value)}));
  }
  async function saveFeature(){
    const tasks=collect();
    if(tasks.some(t=>!t.scope))throw Error('请写明每个项目的任务范围');
    if(get('#add-only')){
      if(tasks.length!==1)throw Error('请添加一个项目任务');
      return mutate({op:'add',...tasks[0]});
    }
    const name=get('#feature-name').value.trim(),criteria=get('#criteria').value.trim();
    if(!name||!criteria)throw Error('请填写需求名称和共同验收条件');
    await mutate({op:focusId?'edit':'new',...formValues(),...talk.meta(focusId)});
  }
  function replan(){
    const f=features[focusId], p=f.planning;
    modal(p?'重新自主规划':'开始自主规划',`<div class="body">
      <h3>${esc(focusId+' · '+f.title)}</h3>
      <p>按当前空间重新选择项目、并行调研并核对接口。本轮只读，修改代码前另行确认。</p>
      <small>分析规划 · ${esc(modelName('plan'))}</small>
      ${p?planningQuestions(p):''}
      <label class="field">补充指令（可选）<textarea rows="4" maxlength="4000" id="plan-guidance" placeholder="说明分工、接口约定，或补充需要核对的项目">${esc(p?.note)}</textarea></label>
      ${p?.locked?`<label class="check"><input type="checkbox" id="reset-tasks">本轮已有执行记录。确认归档旧任务，按当前工作区重新规划。已修改的文件会保留。</label>`:''}
      </div>${footer('autoplan',p?'重新规划':'开始自主规划','back')}`);
    const reset=get('#reset-tasks');
    if(reset){
      const trigger=get('[data-act=autoplan]');
      trigger.disabled=true;
      reset.addEventListener('change',()=>trigger.disabled=!reset.checked);
    }
    get('#plan-guidance').focus();
  }
  function autoplan(){
    const payload={op:'autoplan',confirm:true};
    if(focusId){
      if(get('#reset-tasks')&&!get('#reset-tasks').checked)throw Error('请先确认归档本轮任务');
      return mutate({...payload,note:get('#plan-guidance').value.trim(),reset:!!get('#reset-tasks')?.checked});
    }
    const {title,description,criteria,tasks}=formValues();
    if(tasks.length)throw Error('请移除手动分工后再启动自主规划');
    if(!description)throw Error('请先填写需求描述');
    return mutate({...payload,title,description,criteria,...talk.meta('')});
  }
  function eligibleTargets(f,mode){
    if(f.planning&&(mode==='plan'||f.planning.status!=='ready'))return [];
    return Object.keys(f.tasks).filter(k=>{
      const t=f.tasks[k];
      return mode==='plan'?['todo','stale'].includes(t.state):t.state==='planned' && t.after.every(d=>f.tasks[d]?.state==='review');
    });
  }
  function roundBar(live,index){
    if(!live.archives?.length)return '';
    const options=live.archives.map((r,i)=>`<option value="${i}" ${index===i?'selected':''}>第 ${i+1} 轮 · ${esc(r.closedAt.slice(0,16).replace('T',' '))} ${r.replanned?'重新规划':'关闭'}</option>`).reverse();
    const label=index>=0?'历史记录只读。旧项目、方案和测试结果已与当前需求解除关联。':
      Object.keys(live.tasks).length||live.planning?'':'请按当前空间重新规划，核对方案后才能执行。';
    return `<div class="round-bar row"><label>${live.closed?'已关闭':'需求记录'}
      <select id="round" aria-label="查看需求历史">${live.closed?'':'<option value="-1">当前需求</option>'}${options.join('')}</select></label>
      ${label?`<p>${label}</p>`:''}</div>`;
  }
  function detail(id,index=-1){
    focusId=id;
    const live=features[id];
    if(live.closed&&index<0)index=live.archives.length-1;
    const archive=live.archives?.[index], f=archive||live, items=Object.entries(f.tasks);
    const locked=archive||f.accepted, busyJob=f.planning?.status==='running'||items.some(([,t])=>t.job||['planning','running'].includes(t.state))||f.verification?.token;
    const draft=items.every(([,t])=>t.state==='todo');
    const plan=eligibleTargets(f,'plan'),run=eligibleTargets(f,'run'),verify=stage(f)===2;
    const old=get('.drawer .body')?.scrollTop||0;
    const panels=new Map(all('.drawer .activity').map(el=>[el.dataset.key,el.dataset.selected]));
    const expanded=new Set(all('.drawer [data-event][open]').map(el=>el.closest('.activity').dataset.key+':'+el.dataset.event));
    const filters=new Map(all('.drawer [data-history][aria-pressed=true]').map(el=>
      [el.closest('.activity').dataset.key,el.dataset.history]));
    const openPlans=new Map(all('.drawer [data-plan-item]').map(el=>[el.dataset.planItem,el.open]));
    const original=get('.drawer .original')?.open;
    modal(id+' · 需求详情',`<div class="body">
     ${roundBar(live,index)}
     <h1>${esc(f.title)}</h1>
     ${f.description&&f.description!==f.title?`<p class="copy">${esc(f.description)}</p>`:''}
     ${f.original?`<details class="original" ${original?'open':''}><summary>最初的描述</summary><p class="copy">${esc(f.original)}</p></details>`:''}
     <h3>共同验收条件</h3><p class="copy">${esc(f.criteria)}</p>
     ${f.planning?planningView(f.planning,!locked&&!busyJob):''}
     ${f.planning&&!items.length?'':`<div class="row"><h3>${archive?'历史任务':f.planning?'实施任务':'项目任务'} · ${items.length}</h3><i></i>${locked||f.planning?'':draft?btn('edit',!items.length&&live.archives?'重新分配':'编辑需求','edit','link'):btn('add','追加项目','plus','link')}</div>`}
     ${items.map(([k,t])=>{
       const waiting=t.after.filter(d=>f.tasks[d]?.state!=='review'),idle=!['planning','running'].includes(t.state);
       return `<section class="job"><div class="row"><code>${esc(k)}</code><i></i><em class="${['blocked','stale'].includes(t.state)?'red':''}">${states[t.state]}</em></div>
       <p class="copy">${esc(t.scope)}</p>${t.after.length?`<p>${waiting.length?'实施前等待 '+esc(waiting.join('、')):'前置任务已完成 · '+esc(t.after.join('、'))}</p>`:''}
       ${t.risk?`<p class="warning copy">${esc(t.risk)}</p>`:''}
       <div class="activity" data-key="${esc(k)}" data-selected="${esc(panels.get(k))}">${taskPanels(t,panels.get(k))}</div>
       ${!locked&&idle?`<div class="job-actions">
        ${f.planning?'':btn('plan',t.state==='todo'?'只读规划':'调整方案','','light',k)}
        ${run.includes(k)?btn('run','执行','','primary',k):''}
        ${!waiting.length&&t.plan&&['review','blocked'].includes(t.state)&&(!f.planning||f.planning.status==='ready')?btn('revise','定向返工','','light',k):''}</div>`:''}</section>`;
     }).join('')||(f.planning?'':archive?'<p>本轮未分配项目。</p>':live.archives?'':'<p>还没有任务。编辑需求即可分配项目。</p>')}
     ${f.verification?`<h3>${f.verification.passed?'联测通过':'联测未通过'}</h3><p class="copy">${esc(f.verification.evidence)}</p>`:''}
     </div><div class="actions">
     ${!archive?btn('close-feature','关闭需求','archive','close-feature','',!!busyJob):''}
     ${f.accepted?'<em>已验收</em>':''}
     ${archive?(live.closed?btn('reopen-feature','重新打开','refresh','primary'):btn('current-round','返回当前需求','back','light')):
       `${items.length?btn('summarize','汇总回执','chat','light',id):''}
        ${!items.length&&!f.planning&&projects.length?btn('replan','开始自主规划','branch','primary'):''}
        ${plan.length?btn('plan','只读规划 · '+plan.length,'','primary'):''}
        ${run.length?btn('run','核对并执行 · '+run.length,'','primary'):''}
        ${verify?btn('verify','登记联测','','light'):''}
        ${verify&&f.verification?.passed?btn('accept','确认验收','check','primary'):''}`}
     </div>`,true);
    if(busyJob&&get('.close-feature'))get('.close-feature').title='请等待任务或联测结束后再关闭';
    for(const el of all('.drawer .activity')){
      if(filters.has(el.dataset.key))filterHistory(el,filters.get(el.dataset.key));
    }
    for(const el of all('.drawer [data-event]')){
      if(expanded.has(el.closest('.activity').dataset.key+':'+el.dataset.event))el.open=true;
    }
    for(const el of all('.drawer [data-plan-item]')){
      if(openPlans.has(el.dataset.planItem))el.open=openPlans.get(el.dataset.planItem);
    }
    get('.drawer .body').scrollTop=old;
  }

  function confirmLifecycle(closing){
    const f=features[focusId],targets=Object.keys(f.tasks);
    const analyze=!closing&&projects.length>0;
    const action=closing?'关闭需求':analyze?'重新打开并分析':'重新打开';
    const message=closing?
      `<p>关闭后，需求将从看板移到「已关闭」。原方案、测试和操作记录仅供回看。重新打开时需要重新分配和规划。</p>
       ${targets.length?`<div class="pills">${targets.map(k=>`<code>${esc(k)}</code>`).join('')}</div>
         <p>将解除本需求的 ${targets.length} 项任务关联。空间项目和仓库文件保持不变。</p>`:''}`:
      `<p>保留原编号、最近关闭时的需求描述和验收条件。旧项目、会话和写入授权不会恢复。</p>
       ${analyze?`<p>将用「需求优化」模型在新会话中根据当前项目重新分析分工。采用后仍需只读规划，确认后才能修改代码。</p>
         <small>${esc(modelName('refine'))}</small>`:'<p>当前空间没有关联项目。重新打开后请先到空间设置添加项目，再重新分配和规划。</p>'}`;
    modal(action,`<div class="body"><h3>${esc(focusId+' · '+f.title)}</h3>${message}</div>${footer('confirm',action,'back')}`);
    pending={op:closing?'closeFeature':'reopenFeature',rev:f.rev,analyze};
  }
  async function changeLifecycle(){
    const {op,rev,analyze}=pending;
    const id=focusId;
    load(await rpc({op,space:space.id,fid:id,rev,confirm:true}));
    dismiss();
    if(op==='closeFeature'){
      render();notify(id+' 已移至「已关闭」');return;
    }
    query='';filter='';get('#q').value='';get('#filter').value='';
    switchPanel('board');
    if(!analyze||!projects.length){detail(id);notify(id+' 已重新打开，请重新分配项目');return;}
    await form(id);
    get('#refine-input').value='需求已重新打开。请仅基于当前关联项目重新分析分工、依赖和验收条件，给出完整草稿。旧的分工和结论均需重新核对。';
    await talk.action('refine');
  }
  function existingChanges(key,t){
    if(!t.files?.length||t.owned===t.stamp)return '';
    return `<details><summary>已有修改 · ${t.files.length} 项，展开核对文件</summary>
      <div class="summary">${esc(t.files.join('\n'))}</div></details>
      <label class="check"><input type="checkbox" class="preserve" value="${esc(key)}">保留现有工作区修改</label>
      <small>仅对本次快照生效。工作区变化后需重新只读规划。</small>`;
  }
  async function confirmation(op,k,proposal=null){
    if(['plan','run','revise'].includes(op))await fetchModels();
    const f=features[focusId],targets=proposal?.targets||(k?[k]:eligibleTargets(f,op));
    const writes=op==='run'||op==='revise';
    if(f.planning&&(op==='plan'||f.planning.status!=='ready'))throw Error('请从需求详情重新自主规划并核对接口');
    const batch=selection(writes?'run':'plan');
    const labels={plan:'只读规划',run:'确认执行',revise:'定向返工',verify:'登记联测',accept:'验收需求'};
    const body=op==='accept'?`<p class="copy">${esc(f.criteria)}</p><h3>联测证据</h3><p class="copy">${esc(f.verification?.evidence)}</p><p>验收后该需求将归档为已完成，不能继续派发。</p>`:
      op==='verify'?`<p>只登记已完成的真实联测。项目自测无法替代联测。</p><label class="field">联测结果<select id="verdict"><option value="fail">未通过</option><option value="pass">已通过</option></select></label>
      <label class="field">联测证据<textarea id="evidence" rows="4" placeholder="测试环境、用例、命令及实际结果"></textarea></label>`:
      `<p>${op==='plan'?'调用 Codex 分析所选项目，不修改仓库。':'将调用 Codex 修改以下仓库并运行自测。请先核对范围和方案。'}</p>
      <div class="turn-picker">${picker('turn',writes?'本次执行':'本次规划',batch.model)}
      <small>模型和推理强度仅本批生效。</small></div>
      ${modelError?`<p class="red">${esc(modelError)}</p>`:''}
      ${writes&&f.planning?sharedContracts(f.planning,true):''}
      ${targets.map(t=>`<div class="job"><strong>${esc(t)}</strong><p>${esc(f.tasks[t].roots.join(' · '))}</p>
      <div class="summary">${esc(op==='plan'?f.tasks[t].scope:f.tasks[t].plan)}</div>${writes?existingChanges(t,f.tasks[t]):''}</div>`).join('')}
      <label class="field">${op==='revise'?'返工要求':'补充指令（可选）'}<textarea rows="3" id="note" placeholder="只会发给本次列出的项目">${esc(proposal?.note)}</textarea></label>
      <label class="check"><input type="checkbox" id="auto-summary" ${proposal?'checked':''}>完成后汇总本批回执 · ${esc(modelName("chat"))}</label>
      ${writes?'<p class="red">仅本次授权上列仓库写入。若任务或工作区变化，需重新核对。</p>':''}`;
    modal(labels[op],`<div class="body"><h3>${esc(focusId+' · '+f.title)}</h3>${body}</div>${footer('confirm',op==='verify'?'保存结果':op==='accept'?'确认验收':writes?'确认修改代码':'确认只读派发','back')}`);
    if(get('#turn-model'))syncPickers({turn:batch.effort});
    const checks=all('.preserve');
    if(checks.length){
      const sync=()=>{get('[data-act=confirm]').disabled=checks.some(c=>!c.checked);};
      checks.forEach(c=>c.addEventListener('change',sync));sync();
    }
    pending={op,targets,rev:f.rev};
  }
  let pending;
  async function submit(){
    const {op,targets}=pending;
    if(op==='closeFeature'||op==='reopenFeature')return changeLifecycle();
    if(op==='verify'){
      const evidence=get('#evidence').value.trim();
      if(!evidence)throw Error('请填写联测证据');
      return mutate({op,evidence,verdict:get('#verdict').value});
    }
    if(op==='accept')return mutate({op,confirm:true});
    const note=get('#note').value.trim();
    if(op==='revise'&&!note)throw Error('请填写返工要求');
    const preserve=Object.fromEntries(all('.preserve:checked').map(c=>[c.value,features[focusId].tasks[c.value].stamp]));
    return mutate({op,targets,note,model:get("#turn-model").value,effort:get("#turn-effort").value,...(op==='plan'?{}:{preserve}),rev:pending.rev,confirm:true,summarize:get('#auto-summary').checked});
  }
  async function mutate(payload){
    const ids=focusId?{fid:focusId,rev:features[focusId].rev}:{};
    epoch++;
    const data=await rpc({space:space.id,...ids,...payload});
    load(data);
    query='';filter='';get('#q').value='';get('#filter').value='';
    if(payload.op==='autoplan'&&screen!=='board')switchPanel('board');
    else render();
    if(payload.summarize){dismiss();switchPanel('chat');await talk.poll();}
    else detail(data.fid);
    notify(['autoplan','plan','run','revise'].includes(payload.op)?'已下发，结果将自动更新':'已保存');
  }
  async function update(force=false){
    if(!active||studying||!space||!['board','projects','closed','chat'].includes(screen))return;
    if(!busy)await talk.poll();
    if(!active||studying||!space||!['board','projects','closed','chat'].includes(screen))return;
    if(!force&&(busy||(layer.childElementCount&&!get('.drawer'))))return;
    const now=epoch,reply=await rpc({space:space.id,op:force?'refresh':'list'});
    if(!active||now!==epoch||(!force&&(busy||(layer.childElementCount&&!get('.drawer')))))return;
    if(JSON.stringify(settings)!==JSON.stringify(reply.models)||JSON.stringify(features)!==JSON.stringify(reply.features)||JSON.stringify(projects)!==JSON.stringify(reply.projects)||
       JSON.stringify(capabilities)!==JSON.stringify(reply.capabilities||[])||JSON.stringify(capabilityState)!==JSON.stringify(reply.capabilityState||{})){
      load(reply);render();
      if(get('.capability-detail'))syncCapability();
      else if(focusId&&get('.drawer'))detail(focusId,Number(get('#round')?.value??-1));
    }
    if(force)notify('已更新任务和工作区状态');
  }
  root.addEventListener('click',event=>{
    if(!event.isTrusted)return;
    const historyFilter=event.target.closest('button[data-history]');
    if(historyFilter)return filterHistory(historyFilter.closest('.activity'),historyFilter.dataset.history);
    const tab=event.target.closest('button[data-panel]');
    if(tab){
      const parent=tab.closest('.activity');
      if(tab.getAttribute('aria-pressed')==='true')return;
      parent.dataset.selected=tab.dataset.panel;
      const live=features[focusId], viewed=live.archives?.[get('#round')?.value]||live;
      parent.innerHTML=taskPanels(viewed.tasks[parent.dataset.key],parent.dataset.selected);
      parent.querySelector('[aria-pressed=true]').focus({preventScroll:true});
      return;
    }
    const button=event.target.closest('button[data-act]');if(!button||button.disabled)return;
    const {act,id}=button.dataset;
    if(act==='exit'){close();return;}
    execute(async()=>{
      switch(act){
        case 'models':return modelSettings();
        case 'save-models':return saveModels();
        case 'learn':return application(true);
        case 'collaborate':return application(false);
        case 'home':return studying?study.home():home();
        case 'new-space':return configure();
        case 'config':return configure(spaces.find(s=>s.id===id));
        case 'reload-catalog':return fetchProjects();
        case 'unselect':lastCatalog.links.delete(id);return updateSelection();
        case 'expand':{const r=get(`[data-p="${id}"] .roots`);r.hidden=!r.hidden;return;}
        case 'save-space':return saveSpace();
        case 'enter':return enter(id);
        case 'tasks':case 'projects':case 'closed':return switchPanel(act==='tasks'?'board':act);
        case 'chat':case 'send':case 'example':case 'reset-chat':case 'adopt':case 'go-feature':
        case 'summarize':case 'review-proposal':case 'edit-proposal':case 'refine':case 'refine-settings':
        case 'apply-text':case 'apply-all':return talk.action(act,id);
        case 'new':if(screen==='closed')switchPanel('board');return form();
        case 'edit':return form(focusId);
        case 'add':return form(focusId,true);
        case 'add-line':return addLine();
        case 'delete-line':button.closest('.task-line').remove();return deps();
        case 'save-feature':return saveFeature();
        case 'capability':return openCapability(id);
        case 'clear-capability':{
          const input=get('#capability-note');input.value='';input.focus();return capabilityControls();
        }
        case 'save-capability':case 'analyze-capability':return saveCapability(act==='analyze-capability');
        case 'autoplan':return autoplan();
        case 'replan':return replan();
        case 'detail':return detail(id);
        case 'close-feature':return confirmLifecycle(true);
        case 'reopen-feature':return confirmLifecycle(false);
        case 'current-round':layer.replaceChildren();return detail(focusId);
        case 'dismiss':return dismiss();
        case 'back':return detail(focusId);
        case 'refresh':return Promise.all([update(true),fetchModels(true)]);
        case 'plan':case 'run':case 'revise':case 'accept':case 'verify':return confirmation(act,id);
        case 'confirm':return submit();
      }
    });
  });
  root.addEventListener('keydown',e=>{
    if(!e.isTrusted||e.isComposing||e.key!=='Enter'||!(e.metaKey||e.ctrlKey))return;
    if(['say','refine-input'].includes(e.target.id)){
      e.preventDefault();execute(()=>talk.action(e.target.id==='say'?'send':'refine'));
    }
  });
  root.addEventListener('input',({target:t})=>{
    if(t.id==='q'){query=t.value;render();}
    if(t.id==='capability-note')capabilityControls();
    if(t.id==='find-project')filterCatalog();
    if(t.id==='space-name'&&get('#no-project'))updateSelection();
  });
  root.addEventListener('change',({target:t})=>{
    if(t.closest('[data-picker]'))syncPickers();
    if(t.id==='round'){const index=Number(t.value);layer.replaceChildren();detail(focusId,index);}
    if(t.id==='switch')execute(()=>enter(t.value));
    if(t.id==='filter'){filter=t.value;render();}
    if(t.classList.contains('target'))deps();
    if(t.matches('[data-project],[data-root]')){
      const p=catalog[+(t.dataset.project??t.dataset.root)],map=lastCatalog.links;
      const affected=t.dataset.root===undefined?p.roots:[p.roots[+t.dataset.n]];
      const set=map.get(p.id)||new Set();
      for(const r of affected)t.checked?set.add(r):set.delete(r);
      if(set.size)map.set(p.id,set);else map.delete(p.id);
      if(t.hasAttribute('data-project')&&p.roots.length>1)t.closest('.project').querySelector('.roots').hidden=!t.checked;
      updateSelection();
    }
  });
  return {
    show(){
      active=true;clearInterval(poll);
      if(studying&&busy)resumeStudy=true;
      else if(studying)execute(study.show);
      else if(!main.childElementCount)execute(home);
      else if(!layer.childElementCount&&screen==='home')execute(home);
      else if(!layer.childElementCount)update().catch(e=>notify(e.message,true));
      poll=setInterval(()=>update().catch(e=>notify(e.message,true)),2500);
    },
    pause(){active=false;clearInterval(poll);if(studying)study.pause();},
    escape(){
      if(busy)return;
      if(studying&&study.escape())return;
      if(!layer.childElementCount)return close();
      if(get('[data-act=back]')&&focusId&&features[focusId])return detail(focusId);
      dismiss();
    }
  };
}
