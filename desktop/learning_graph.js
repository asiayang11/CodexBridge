// In preorder every subtree occupies consecutive rows. Give each leaf one row,
// then center each parent between its outer children, without recursive calls.
function learningGraphLayout(tree){
  const width=164, height=76, pitch=220, row=96, byId=new Map();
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
  for(let id=current;id;id=space.nodes[id].parent)selected.add(id);
  for(const {node,x,y,children} of boxes){
    const {id,parent,messages}=node;
    if(parent){
      const prev=byId.get(parent), x0=prev.x+width, mx=(x0+x)/2;
      const y0=prev.y+height/2, y1=y+height/2;
      edges.push(`<path class="lg-edge${selected.has(id)?' lg-path':''}"
        d="M${x0} ${y0} C${mx} ${y0},${mx} ${y1},${x} ${y1}"/>`);
    }
    const label=parent?node.title:space.name;
    const done=messages.some(m=>m.status==='done');
    const count=messages.filter(m=>m.kind==='ask').length;
    const state=messages.at(-1)?.status;
    const status=state==='pending'?'回答中':state==='error'?'回答失败':count?count+' 个问题':'待提问';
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
