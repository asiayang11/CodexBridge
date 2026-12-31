// The shared controller serves both the first question and a branch draft. All
// listeners belong to the current mount, including those outside the footer.
function createLearningTools({main,rpc,notify}){
  const doc=main.ownerDocument, win=doc.defaultView, root=main.getRootNode();
  const titles={model:'模型',effort:'推理强度'};
  let host,input,options,panel,session,anchor,kind='',models,active=-1;

  function catalog(refresh=false){
    if(!models||refresh){
      const entry=models={};
      rpc({op:'models'}).then(result=>entry.data=result)
        .catch(e=>entry.error=e.message||'无法获取模型列表')
        .finally(()=>{
          if(!session||entry!==models)return;
          labels();
          if(kind)draw();
        });
    }
    return models;
  }
  function current(){
    const data=models.data;
    const id=options.model||data?.default;
    const row=data?.options.find(m=>m.id===id);
    const effort=(id===data?.default&&data.defaultEffort)||row?.defaultEffort||'';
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
    const {left,top,bottom}=anchor.getBoundingClientRect();
    const below=win.innerHeight-bottom;
    const above=top>=below;
    const width=Math.min(kind==='model'?300:215,win.innerWidth-20);
    Object.assign(panel.style,{
      width:width+'px',maxHeight:Math.max(0,(above?top:below)-16)+'px',
      left:Math.max(10,Math.min(left,win.innerWidth-width-10))+'px',
      bottom:above?win.innerHeight-top+6+'px':'auto',top:above?'auto':bottom+6+'px'
    });
  }
  function close(){
    if(!kind)return false;
    anchor.setAttribute('aria-expanded','false');
    panel.hidePopover();
    kind='';active=-1;
    return true;
  }
  function rows(){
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
    const {data,error}=models;
    active=-1;
    if(!data){
      box.innerHTML='<p>'+esc(error||'正在加载…')+'</p>';
      return;
    }
    let selected=0;
    box.innerHTML=rows().map(({id,label,detail},i)=>{
      const checked=id===options[kind];
      if(checked)selected=i;
      return `<button type="button" role="option" aria-selected="${checked}" data-${kind}="${esc(id)}">
        <span>${esc(label||id)}${detail?`<small>${esc(detail)}</small>`:''}</span>
        ${checked?icon('check'):''}</button>`;
    }).join('');
    highlight(selected);
  }
  function open(key){
    if(close()&&key===anchor.dataset.tool)return;
    kind=key;
    anchor=host.querySelector('[data-tool='+key+']');
    anchor.setAttribute('aria-expanded','true');
    panel.innerHTML=`<div class="tool-top">${titles[key]}
      <button type="button" data-refresh title="重新加载" aria-label="重新加载">${icon('refresh',14)}</button>
      </div><div class="tool-items" role="listbox" aria-label="${titles[key]}"></div>`;
    position();
    panel.showPopover();
    draw();
  }
  function select(button){
    if(!button)return;
    if(button.dataset.tool)return open(button.dataset.tool);
    if(!kind)return;
    if(button.hasAttribute('data-refresh')){
      catalog(true);
      draw();
      anchor.focus({preventScroll:true});
      return;
    }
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
    }else if(e.key==='Enter'&&active>=0){
      e.preventDefault();e.stopPropagation();
      select(panel.querySelector('.highlight'));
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
    ({host,input,options}=config);
    session=new win.AbortController();
    const {signal}=session;
    host.classList.add('learn-tools');
    host.innerHTML=`<div class="tool-strip">
      <button type="button" data-tool="model" aria-haspopup="listbox" aria-expanded="false"></button>
      <button type="button" data-tool="effort" aria-haspopup="listbox" aria-expanded="false"></button>
      </div><div class="learn-tools-panel" popover="manual"></div>`;
    panel=host.querySelector('.learn-tools-panel');
    catalog(!!models?.error);
    labels();
    host.addEventListener('click',e=>{if(e.isTrusted)select(e.target.closest('button'));},{signal});
    host.addEventListener('keydown',keys,{signal});
    for(const type of ['pointerdown','focusin'])root.addEventListener(type,e=>{
      if(!host.contains(e.target))close();
    },{capture:true,signal});
    win.addEventListener('resize',position,{signal});
    root.addEventListener('scroll',e=>{if(kind&&!panel.contains(e.target))position();},{capture:true,signal});
  }
  return {mount,destroy,escape(){
    if(!close())return false;
    anchor.focus({preventScroll:true});
    return true;
  }};
}
