// In preorder every subtree occupies consecutive rows. Give each leaf one row,
// then center each parent between its outer children, without recursive calls.
function learningGraphLayout(tree){
  const width=154, height=76, pitch=198, row=96, byId=new Map();
  let leaves=0, depth=0;
  for(const {node,depth:level} of tree){
    const box={node,x:level*pitch,y:0,children:[]};
    byId.set(node.id,box);
    if(node.parent)byId.get(node.parent).children.push(box);
    depth=Math.max(depth,level);
  }
  const boxes=[...byId.values()];
  for(const box of boxes)if(!box.children.length)box.y=leaves++*row;
  for(let i=boxes.length-1;i>=0;i--){
    const box=boxes[i], kids=box.children;
    if(kids.length)box.y=(kids[0].y+kids.at(-1).y)/2;
  }
  return {boxes,byId,width,height,w:depth*pitch+width+12,h:(leaves-1)*row+height};
}

function learningGraphMarkup(layout,space,current){
  const {width,height,byId,boxes,w,h}=layout;
  const selected=new Set(), edges=[], cards=[];
  const waiting=new Set((space.approvals||[]).map(r=>r.node));
  for(let id=current;id;id=space.nodes[id].parent)selected.add(id);
  for(const {node,x,y,children} of boxes){
    const {id,parent,messages}=node;
    if(parent){
      const prev=byId.get(parent), x0=prev.x+width, mx=(x0+x)/2;
      const y0=prev.y+height/2, y1=y+height/2;
      edges.push(`<path class="lg-edge${selected.has(id)?' lg-path':''}"
        d="M${x0} ${y0} C${mx} ${y0},${mx} ${y1},${x} ${y1}"/>`);
    }
    const label=learningNodeTitle(space,node);
    const done=messages.some(m=>m.status==='done');
    const count=messages.filter(m=>m.kind==='ask').length;
    const state=messages.at(-1)?.status;
    const status=waiting.has(id)?'等待确认':state==='pending'?'回答中':state==='error'?'回答失败':
      state==='stopped'?'已停止生成':count?count+' 个问题':'待提问';
    const info=(parent?'':'主线 · ')+status;
    cards.push(`<div class="lg-card" style="left:${x}px;top:${y}px">
      <button type="button" data-learn="node" data-id="${esc(id)}" aria-current="${id===current}"
        title="${esc(label)}" aria-label="${esc(label+'，'+info)}">
        <strong>${esc(label)}</strong>
        <span class="lg-info"><span class="${state==='error'||state==='pending'?'lg-'+state:''}">${info}</span>
          ${children.length?`<span title="子分支">${icon('branch',12)}${children.length}</span>`:''}</span>
      </button>
      ${done?`<button type="button" data-learn="graph-fork" data-id="${esc(id)}"
        title="从最近一条回答新建分支" aria-label="从${esc(label)}新建分支">${icon('plus',15)}</button>`:''}
    </div>`);
  }
  return `<svg class="lg-links" width="${w}" height="${h}" aria-hidden="true">${edges.join('')}</svg>
    <div style="--lg-w:${width}px;--lg-h:${height}px">${cards.join('')}</div>`;
}

// Express the view in pixels over world coordinates. When the full map would
// become unreadable, show the active conversation and its parent first.
function learningGraphCamera(layout,current,width,height,mode,scale){
  const {w,h,byId}=layout, box=byId.get(current), parent=byId.get(box.node.parent);
  const pad=Math.min(16,width/6,height/6);
  const fit=Math.min(1,(width-2*pad)/w,(height-2*pad)/h);
  if(mode==='fit')scale=fit;
  if(mode==='auto')scale=Math.max(.84,fit);
  const pair=parent&&(box.x-parent.x+layout.width+12)*scale<=width-2*pad;
  const cx=(box.x+(pair?parent.x:box.x)+layout.width+12)/2;
  const cy=box.y+layout.height/2;
  function align(center,size,extent){
    if(size*scale<=extent-2*pad)return (extent-size*scale)/2;
    return Math.min(pad,Math.max(extent-size*scale-pad,extent/2-center*scale));
  }
  return {scale,x:align(cx,w,width),y:align(cy,h,height)};
}

function learningGraphTools(){
  const action=(name,label,content)=>`<button type="button" data-graph="${name}" title="${label}" aria-label="${label}">${content}</button>`;
  const symbol=d=>`<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" fill="none"
      stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  return `<div class="lg-tools" role="group" aria-label="导图视图">
    ${action('out','缩小',symbol('M5 12h14'))}
    ${action('reset','恢复原始大小','100%')}
    ${action('in','放大',icon('plus'))}
    <span></span>
    ${action('fit','查看全图',symbol('M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5'))}
    ${action('focus','定位当前会话',symbol('M12 2v3m0 14v3M2 12h3m14 0h3M5 12a7 7 0 1 0 14 0a7 7 0 1 0-14 0M10 12h4m-2-2v4'))}
  </div>`;
}

function createLearningGraph(){
  let canvas, stage, tools, observer, layout, current, drag, motion, view;
  const views=new Map();
  const transform=v=>`translate(${v.x}px,${v.y}px) scale(${v.scale})`;
  function paint(next,animate=false){
    motion?.cancel();
    const from=transform(view), to=transform(next);
    Object.assign(view,next);
    stage.style.transform=to;
    tools.querySelector('[data-graph=reset]').textContent=Math.max(1,Math.round(view.scale*100))+'%';
    tools.querySelector('[data-graph=in]').disabled=view.scale>=2;
    tools.querySelector('[data-graph=out]').disabled=view.scale<=.2;
    if(animate&&from!==to&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
      motion=stage.animate([{transform:from},{transform:to}],{duration:190,easing:'ease-out'});
    }
  }
  function center(mode,animate=false){
    const width=canvas.clientWidth, height=canvas.clientHeight;
    if(!width||!height)return;
    const next=learningGraphCamera(layout,current,width,height,mode,view.scale);
    paint({...next,mode,width,height,current},animate);
  }
  function resize(){
    if(!canvas?.clientWidth||!canvas.clientHeight)return;
    if(view.width!==canvas.clientWidth||view.height!==canvas.clientHeight)center(view.mode);
    else if(view.current!==current)center(view.mode,true);
    else paint(view);
  }
  function pan(x,y){
    const {width,height,scale}=view;
    const margin=Math.min(60,width/4,height/4);
    paint({...view,mode:'manual',x:Math.max(margin-layout.w*scale,Math.min(width-margin,x)),
           y:Math.max(margin-layout.h*scale,Math.min(height-margin,y))});
  }
  function zoom(factor,x=view.width/2,y=view.height/2){
    const old=view.scale;
    const scale=Math.max(.2,Math.min(2,old*factor));
    if(old===scale)return;
    view.scale=scale;
    pan(x-(x-view.x)*scale/old,y-(y-view.y)*scale/old);
  }
  function wheel(e){
    e.preventDefault();
    if(e.metaKey||e.ctrlKey){
      const rect=canvas.getBoundingClientRect();
      zoom(Math.exp(-.008*e.deltaY),e.clientX-rect.left,e.clientY-rect.top);
    }else if(e.shiftKey&&!e.deltaX)pan(view.x-e.deltaY,view.y);
    else pan(view.x-e.deltaX,view.y-e.deltaY);
  }
  function start(e){
    if(e.button!==0||!e.isPrimary)return;
    const target=e.target.closest('button')||canvas;
    target.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,vx:view.x,vy:view.y,target};
  }
  function move(e){
    if(drag?.id!==e.pointerId)return;
    const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
    if(!drag.moved&&Math.hypot(dx,dy)<4)return;
    if(!drag.moved){
      drag.moved=true;
      // Give the background the click after a drag, even when it started on a node.
      canvas.setPointerCapture(e.pointerId);
      canvas.classList.add('lg-moving');
    }
    pan(drag.vx+dx,drag.vy+dy);
  }
  function finish(){
    if(!drag)return false;
    const {target,id,moved}=drag;
    drag=null;
    canvas.classList.remove('lg-moving');
    const owner=moved?canvas:target;
    if(owner.hasPointerCapture(id))owner.releasePointerCapture(id);
    return true;
  }
  function control(e){
    if(!e.isTrusted)return;
    switch(e.target.closest('[data-graph]')?.dataset.graph){
      case 'fit':return center('fit',true);
      case 'focus':return center('auto',true);
      case 'reset':view.scale=1;return center('manual');
      case 'in':return zoom(1.2);
      case 'out':return zoom(1/1.2);
    }
  }
  function update(space,id){
    if(!canvas)return;
    const active=canvas.getRootNode().activeElement;
    const saved=stage.contains(active)?active.dataset:null;
    current=id;
    layout=learningGraphLayout(learningIndex(space).tree);
    stage.innerHTML=learningGraphMarkup(layout,space,id);
    if(saved){
      const old=Array.from(stage.querySelectorAll('button')).find(b=>b.dataset.id===saved.id&&b.dataset.learn===saved.learn);
      old?.focus({preventScroll:true});
    }
    resize();
  }
  function destroy(){
    finish();
    observer?.disconnect();
    motion?.cancel();
    canvas?.remove();
    tools?.remove();
    canvas=tools=observer=motion=stage=layout=null;
  }
  function mount(host,space,id){
    destroy();
    if(!views.has(space.id))views.set(space.id,{x:0,y:0,scale:1,mode:'auto'});
    view=views.get(space.id);
    host.innerHTML=`<nav class="lg-canvas" aria-label="会话导图" tabindex="0"
        title="拖动平移 · ⌘ + 滚轮缩放"><div class="lg-stage"></div></nav>${learningGraphTools()}`;
    canvas=host.querySelector('.lg-canvas');
    stage=host.querySelector('.lg-stage');
    tools=host.querySelector('.lg-tools');
    canvas.addEventListener('wheel',wheel,{passive:false});
    canvas.addEventListener('pointerdown',start);
    canvas.addEventListener('pointermove',move);
    for(const event of ['pointerup','pointercancel']){
      canvas.addEventListener(event,e=>{if(e.pointerId===drag?.id)finish();});
    }
    canvas.addEventListener('focusin',e=>{
      if(!e.target.dataset.id||!e.target.matches(':focus-visible'))return;
      const r=e.target.getBoundingClientRect(), frame=canvas.getBoundingClientRect();
      const delta=(left,right)=>left<6?6-left:right> -6?-6-right:0;
      pan(view.x+delta(r.left-frame.left,r.right-frame.right),
          view.y+delta(r.top-frame.top,r.bottom-frame.bottom));
    });
    tools.addEventListener('click',control);
    observer=new ResizeObserver(resize);
    observer.observe(canvas);
    update(space,id);
  }
  return {mount,update,destroy,escape:finish};
}
