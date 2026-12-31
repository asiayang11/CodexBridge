// The shared controller serves both the first question and a branch draft. All
// listeners belong to the current mount, including those outside the footer.
function createLearningTools({main,rpc,notify}){
  const doc=main.ownerDocument, win=doc.defaultView, root=main.getRootNode();
  const titles={model:'模型',effort:'推理强度',skills:'技能'};
  const scopes={user:'个人',repo:'当前项目',system:'系统',admin:'组织'};
  let host,input,options,panel,session,anchor,source,models,skills,token;
  let kind='',active=-1;

  function catalog(refresh=false){
    if(!models||refresh){
      const entry=models={};
      rpc({op:'models'}).then(result=>entry.data=result)
        .catch(e=>entry.error=e.message||'无法获取模型列表')
        .finally(()=>{
          if(!session||entry!==models)return;
          labels();
          if(kind&&kind!=='skills')draw();
        });
    }
    return models;
  }
  function loadSkills(refresh=false){
    const context=source(),key=JSON.stringify(context);
    if(refresh||skills?.key!==key||skills.error){
      const entry=skills={key};
      rpc({op:'learningSkills',...context}).then(result=>entry.data=result.skills)
        .catch(e=>entry.error=e.message||'无法获取技能列表')
        .finally(()=>{
          if(session&&entry===skills&&kind==='skills'&&key===JSON.stringify(source()))draw();
        });
    }
  }
  function tags(){
    host.querySelector('.tool-tags').innerHTML=options.skills.map(s=>
      `<button type="button" data-remove-skill="${esc(s.id)}" aria-label="移除 ${esc(s.name)}" title="移除 ${esc(s.name)}">
        <span>$${esc(s.name)}</span>${icon('close',12)}</button>`).join('');
  }
  function current(){
    const data=models.data;
    const id=options.model||data?.default;
    const row=data?.options.find(m=>m.id===id);
    const effort=(data&&id===data.default&&data.defaultEffort)||row?.defaultEffort||'';
    return {name:row?.label||id||'Codex 默认',levels:row?.efforts||[],effort};
  }
  function labels(){
    const {name,effort}=current();
    const set=(key,label,hint)=>{
      const button=host.querySelector('[data-tool='+key+']');
      button.innerHTML='<span>'+esc(label)+'</span>'+icon('down',12);
      button.title=hint;
      button.setAttribute('aria-label',hint);
    };
    set('model',name,'选择模型 · '+modelLabel(name,options.effort||effort));
    set('effort',effortName(options.effort||effort)||'强度',
        '推理强度 · '+(options.effort?'':'默认 ')+effortName(options.effort||effort));
  }
  function position(){
    if(!kind)return;
    // A live $ query must stay visible while the menu filters the results.
    const {left,top,bottom}=(token?input:anchor).getBoundingClientRect();
    const below=win.innerHeight-bottom;
    const above=top>=below;
    const width=Math.min({skills:390,model:300,effort:215}[kind],win.innerWidth-20);
    Object.assign(panel.style,{
      width:width+'px',maxHeight:Math.max(0,(above?top:below)-16)+'px',
      left:Math.max(10,Math.min(left,win.innerWidth-width-10))+'px',
      bottom:above?win.innerHeight-top+6+'px':'auto',top:above?'auto':bottom+6+'px'
    });
  }
  function close(){
    if(!kind)return false;
    anchor.setAttribute('aria-expanded','false');
    if(panel.matches(':popover-open'))panel.hidePopover();
    token=null;
    kind='';active=-1;
    return true;
  }
  function rows(){
    if(kind==='skills'){
      const query=(token?.query??panel.querySelector('.tool-search').value).trim().toLowerCase().replace(/^\$/,'');
      const matches=skills.data.filter(s=>(s.name+' '+s.description).toLowerCase().includes(query));
      return matches.sort((a,b)=>Number(b.name.toLowerCase().startsWith(query))-Number(a.name.toLowerCase().startsWith(query)))
        .map(s=>({id:s.id,label:s.name,detail:s.description,scope:scopes[s.scope]}));
    }
    if(kind==='model')return [{id:'',label:'跟随 Codex',detail:models.data.default},...models.data.options];
    const {levels,effort}=current();
    return [{id:'',label:'跟随模型',detail:effortName(effort)},...levels.map(id=>({id,label:effortName(id)}))];
  }
  function highlight(index){
    const items=panel.querySelectorAll('[role=option]');
    if(!items.length)return;
    items[active]?.classList.remove('highlight');
    active=(index+items.length)%items.length;
    items[active].classList.add('highlight');
    items[active].scrollIntoView({block:'nearest'});
  }
  function draw(){
    const box=panel.querySelector('.tool-items');
    const picking=kind==='skills';
    const {data,error}=picking?skills:models;
    active=-1;
    if(!data){
      box.innerHTML='<p>'+esc(error||'正在加载…')+'</p>';
      return;
    }
    const items=rows();
    if(!items.length){
      box.innerHTML='<p>'+(data.length?'未找到匹配的技能':'没有可用技能')+'</p>';
      return;
    }
    let selected=0;
    box.innerHTML=items.map(({id,label,detail,scope},i)=>{
      const checked=picking?options.skills.some(s=>s.id===id):id===options[kind];
      if(checked&&!picking)selected=i;
      return `<button type="button" role="option" aria-selected="${checked}" data-${picking?'skill':kind}="${esc(id)}">
        <span title="${esc(detail||label||id)}">${esc(label||id)}${scope?`<em>${esc(scope)}</em>`:''}${detail?`<small>${esc(detail)}</small>`:''}</span>
        ${checked?icon('check'):''}</button>`;
    }).join('');
    highlight(selected);
  }
  function open(key,match=null){
    if(close()&&key===anchor.dataset.tool&&!match)return;
    token=match;
    const picking=key==='skills';
    if(picking)loadSkills();
    kind=key;
    anchor=host.querySelector('[data-tool='+key+']');
    anchor.setAttribute('aria-expanded','true');
    panel.innerHTML=`<div class="tool-top">${titles[key]}
      <button type="button" data-refresh title="重新加载" aria-label="重新加载">${icon('refresh',14)}</button>
      </div>
      ${picking&&!token?'<input class="tool-search" type="search" aria-label="搜索技能" placeholder="搜索技能，或在问题里输入 $" autocomplete="off">':''}
      <div class="tool-items" role="listbox" aria-label="${titles[key]}"></div>
      ${picking?'<small class="tool-limit">只读学习，不支持写入或联网。列表仅含本机可用技能。</small>':''}`;
    position();
    panel.showPopover();
    panel.querySelector('.tool-search')?.focus({preventScroll:true});
    draw();
  }
  function mention(){
    if(input.selectionStart!==input.selectionEnd)return null;
    const end=input.selectionStart;
    const match=input.value.slice(0,end).match(/(?:^|[^\\\w$])\$([\p{L}\p{M}\p{N}_:./-]*)$/u);
    if(!match||/^\d/.test(match[1]))return null;
    return {start:end-match[1].length-1,end,query:match[1]};
  }
  function suggest(e){
    if(!e.isTrusted||e.isComposing)return;
    const match=mention();
    if(!match){close();return;}
    if(kind==='skills'&&token){
      token=match;draw();position();
    }else open('skills',match);
  }
  function selectSkill(id){
    const skill=skills.data.find(row=>row.id===id);
    if(!skill)return;
    const index=options.skills.findIndex(s=>s.id===id);
    if(index<0){
      if(options.skills.length>=4){
        notify('每次最多选择 4 个技能，请先移除一个。',true);
        return;
      }
      options.skills.push({id,name:skill.name,scope:skill.scope});
    }else if(!token)options.skills.splice(index,1);
    const match=token;
    close();tags();
    if(match&&input.value.slice(match.start,match.end)==='$'+match.query){
      input.setRangeText('',match.start,match.end,'end');
      input.dispatchEvent(new win.Event('input',{bubbles:true}));
    }
    input.focus({preventScroll:true});
  }
  function select(button){
    if(!button)return;
    if(button.dataset.tool)return open(button.dataset.tool);
    if(button.dataset.removeSkill){
      close();
      options.skills=options.skills.filter(s=>s.id!==button.dataset.removeSkill);
      tags();
      input.focus({preventScroll:true});
      return;
    }
    if(!kind)return;
    if(button.hasAttribute('data-refresh')){
      if(kind==='skills')loadSkills(true);else catalog(true);
      draw();
      (token?input:panel.querySelector('.tool-search')||anchor).focus({preventScroll:true});
      return;
    }
    if(kind==='skills')return selectSkill(button.dataset.skill);
    const id=button.dataset[kind];
    if(id===undefined)return;
    options[kind]=id;
    if(kind==='model'&&!current().levels.includes(options.effort))options.effort='';
    close();
    labels();
    input.focus({preventScroll:true});
  }
  function keys(e){
    if(!kind||!e.isTrusted||e.isComposing||e.keyCode===229||
       e.shiftKey||e.ctrlKey||e.metaKey||e.altKey)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();
      highlight(active+(e.key==='ArrowUp'?-1:1));
      if(e.target.matches('[role=option]'))panel.querySelector('.highlight')?.focus({preventScroll:true});
    }else if(e.key==='Enter'){
      if(e.target.hasAttribute('data-refresh')||e.target.hasAttribute('role'))return;
      e.preventDefault();e.stopPropagation();
      if(active>=0)select(panel.querySelector('.highlight'));
    }
  }
  function destroy(){
    if(!session)return;
    close();
    session.abort();
    session=null;
    host.replaceChildren();
  }
  function mount(config){
    destroy();
    ({host,input,options,source}=config);
    session=new win.AbortController();
    const {signal}=session;
    host.classList.add('learn-tools');
    host.innerHTML=`<div class="tool-tags"></div><div class="tool-strip">
      <button type="button" data-tool="skills" aria-label="选择技能" title="选择技能（$）" aria-haspopup="listbox" aria-expanded="false">${icon('plus',16)}<span>技能</span></button>
      <button type="button" data-tool="model" aria-haspopup="listbox" aria-expanded="false"></button>
      <button type="button" data-tool="effort" aria-haspopup="listbox" aria-expanded="false"></button>
      </div><div class="learn-tools-panel" popover="manual"></div>`;
    panel=host.querySelector('.learn-tools-panel');
    catalog(!!models?.error);
    labels();tags();
    main.addEventListener('change',e=>{
      if(e.target.id!=='learn-project')return;
      close();
      skills=null;
      if(options.skills.length){
        options.skills=[];tags();
        notify('关联目录已更换，请重新选择技能。');
      }
    },{signal});
    for(const type of ['input','compositionend'])panel.addEventListener(type,e=>{
      if(e.target.matches('.tool-search')&&!e.isComposing)draw();
    },{signal});
    input.addEventListener('input',suggest,{signal});
    input.addEventListener('compositionend',suggest,{signal});
    input.addEventListener('keydown',keys,{signal});
    host.addEventListener('click',e=>{if(e.isTrusted)select(e.target.closest('button'));},{signal});
    host.addEventListener('keydown',keys,{signal});
    panel.addEventListener('focusin',e=>{
      if(e.target.matches('[role=option]'))highlight([...panel.querySelectorAll('[role=option]')].indexOf(e.target));
    },{signal});
    for(const type of ['pointerdown','focusin'])root.addEventListener(type,e=>{
      if(!host.contains(e.target)&&!(token&&e.target===input&&type==='focusin'))close();
    },{capture:true,signal});
    win.addEventListener('resize',position,{signal});
    root.addEventListener('scroll',e=>{if(kind&&!panel.contains(e.target))position();},{capture:true,signal});
  }
  function selection(summary=false){
    if(summary&&options.skills.some(s=>s.scope==='repo')){
      throw Error('总结只读取学习记录，请先移除项目技能。');
    }
    const {model,effort,skills}=options;
    return {model,effort,skills:skills.map(({id,name})=>({id,name}))};
  }
  return {mount,destroy,selection,escape(){
    const target=token?input:anchor;
    if(!close())return false;
    target.focus({preventScroll:true});
    return true;
  }};
}
