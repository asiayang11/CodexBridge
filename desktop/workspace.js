// One controller per visited tab. Hiding a tab keeps its DOM and drafts alive.
function createBoard(root,rpc,close){
  const tabs=[
    {id:'collaborate',label:'项目协作',symbol:'board',create:collaborationController},
    {id:'learn',label:'分支学习',symbol:'branch',create:learningController}
  ];
  const get=s=>root.querySelector(s);
  let current=tabs[0],visible=false,busy=false,resume=false,noticeTimer;
  root.innerHTML=`<div class="app"><header>
    <button data-act="home" class="crumb" title="返回当前应用的空间列表">${icon('layers',20)}<span>${esc(title)}</span></button>
    <nav class="apps" aria-label="切换应用">${tabs.map(t=>
      `<button data-act="${t.id}" aria-pressed="${t===current}">${icon(t.symbol)}${esc(t.label)}</button>`).join('')}</nav>
    ${tabs.map(t=>`<div class="app-context" id="app-${t.id}-context" ${t===current?'':'hidden'}></div>`).join('')}
    <i></i>${mini('exit','返回 Codex','close')}</header>
    ${tabs.map(t=>`<main id="${t.id}-main" ${t===current?'':'hidden'}></main>`).join('')}
    <div id="layer"></div><div id="notice" role="status"></div></div>`;
  const app=get('.app'),layer=get('#layer'),toast=get('#notice');
  function notify(message,danger=false){
    clearTimeout(noticeTimer);toast.textContent=message;
    toast.className=danger?'bad':'ok';
    noticeTimer=setTimeout(()=>toast.className='',danger?7000:3000);
  }
  async function execute(fn){
    if(busy)return;
    busy=true;app.setAttribute('aria-busy','true');
    try{await fn();}catch(e){notify(e.message,true);}
    finally{
      busy=false;app.removeAttribute('aria-busy');
      if(resume&&visible)show();
    }
  }
  function display(){
    const {id,create}=current;
    current.controller??=create({root,get,rpc,notify,execute,layer,isBusy:()=>busy,
      main:get('#'+id+'-main'),context:get('#app-'+id+'-context')});
    return current.controller.show();
  }
  function show(){
    visible=true;resume=busy;
    if(!busy)execute(display);
  }
  function select(next){
    if(next===current||layer.childElementCount)return;
    current.controller.pause();
    current=next;
    for(const tab of tabs){
      get('#'+tab.id+'-main').hidden=tab!==current;
      get('#app-'+tab.id+'-context').hidden=tab!==current;
      get('.apps [data-act="'+tab.id+'"]').setAttribute('aria-pressed',String(tab===current));
    }
    return display();
  }
  get('header').addEventListener('click',event=>{
    const button=event.target.closest('button[data-act]');
    if(!event.isTrusted||!button||button.disabled)return;
    const {act}=button.dataset;
    const tab=tabs.find(t=>t.id===act);
    if(!tab&&act!=='home'&&act!=='exit')return;
    event.stopPropagation();
    if(act==='exit')return close();
    execute(()=>tab?select(tab):current.controller.home());
  });
  return {
    show,
    pause(){visible=resume=false;current.controller?.pause();},
    escape(){if(!busy&&!current.controller.escape())close();}
  };
}
