function createLearningSplitter(){
  const key=view=>'codexbridge.learning.width.'+view;
  // Keep the preferred widths even if a smaller window temporarily clamps them.
  const widths={};
  for(const view of ['map','list']){
    try{
      const width=Number(localStorage.getItem(key(view)));
      if(Number.isFinite(width)&&width>0)widths[view]=width;
    }catch{} // Storage can be unavailable in an embedded window.
  }
  let room,aside,bar,observer,listeners,view,total,min,max,drag;
  function paint(requested){
    const width=requested==null?null:Math.max(min,Math.min(max,Math.round(requested)));
    // Clearing the override restores the responsive default of the current view.
    aside.style.flexBasis=width==null?'':width+'px';
    const actual=width??aside.offsetWidth;
    bar.setAttribute('aria-valuenow',actual);
    bar.setAttribute('aria-valuetext',`导航 ${actual} 像素，会话 ${total-actual} 像素`);
    return width;
  }
  function save(width){
    widths[view]=paint(width);
    try{
      if(width==null)localStorage.removeItem(key(view));
      else localStorage.setItem(key(view),String(widths[view]));
    }catch{}
  }
  function finish(commit=false){
    if(!drag)return false;
    const {id,current}=drag;
    drag=null;
    bar.classList.remove('dragging');
    if(bar.hasPointerCapture(id))bar.releasePointerCapture(id);
    if(commit&&current!=null)save(current);
    else paint(widths[view]);
    return true;
  }
  function refresh(){
    if(!room)return;
    const mode=room.classList.contains('learn-map')?'map':'list';
    if(!bar.offsetWidth||mode!==view)finish();
    if(!bar.offsetWidth){
      aside.style.flexBasis='';
      return;
    }
    view=mode;
    min=view==='map'?300:260;
    total=room.clientWidth;
    max=total-410;
    bar.setAttribute('aria-valuemin',min);
    bar.setAttribute('aria-valuemax',max);
    paint(drag?.current??widths[view]);
  }
  function start(e){
    if(e.button!==0||!e.isPrimary||drag)return;
    bar.setPointerCapture(e.pointerId);
    bar.classList.add('dragging');
    drag={id:e.pointerId,x:e.clientX,initial:aside.offsetWidth};
  }
  function move(e){
    if(e.pointerId!==drag?.id)return;
    drag.current=paint(drag.initial+e.clientX-drag.x);
  }
  function keydown(e){
    if(drag||e.altKey||e.metaKey||e.ctrlKey)return;
    const step=e.shiftKey?64:16;
    const targets={ArrowLeft:aside.offsetWidth-step,ArrowRight:aside.offsetWidth+step,Home:min,End:max,Enter:null};
    if(!Object.hasOwn(targets,e.key))return;
    e.preventDefault();
    save(targets[e.key]);
  }
  function destroy(){
    finish();
    observer?.disconnect();
    listeners?.abort();
    room=aside=bar=observer=listeners=null;
  }
  function mount(host){
    destroy();
    room=host;
    aside=room.querySelector('.learn-aside');
    bar=room.querySelector('.learn-splitter');
    bar.title='左右拖动调整宽度，双击恢复默认宽度';
    listeners=new AbortController();
    const on=(type,handler)=>bar.addEventListener(type,handler,{signal:listeners.signal});
    on('pointerdown',start);
    on('pointermove',move);
    for(const type of ['pointerup','pointercancel','lostpointercapture']){
      on(type,e=>{if(e.pointerId===drag?.id)finish(type==='pointerup');});
    }
    on('keydown',keydown);
    on('dblclick',()=>save(null));
    observer=new ResizeObserver(refresh);
    observer.observe(room);
    refresh();
  }
  return {mount,refresh,destroy,escape:()=>finish()};
}
