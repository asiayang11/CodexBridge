// Only local templates supply markup and actions. Answers never supply raw HTML or URLs.
function learningMarkdown(source){
  const inline=s=>esc(s).replace(/`([^`]+)`|\*\*([^*]+)\*\*/g,
    (_,code,strong)=>code?'<code>'+code+'</code>':'<strong>'+strong+'</strong>');
  const rows=source.split(/\r?\n/), html=[];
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
    counts.set(node.parent,(counts.get(node.parent)||0)+(counts.get(node.id)||0)+1);
  }
  return {tree,counts,pending,anchors};
}

function learningOutline(index,current){
  return index.tree.map(({node:n,depth})=>{
    const label=depth?n.title:'主线', pending=index.pending.has(n.id);
    const error=!pending&&n.messages.at(-1)?.status==='error';
    return `<button type="button" data-learn="node" data-id="${esc(n.id)}" aria-current="${n.id===current}"
      title="${esc(label)}" style="--level:${Math.min(depth,9)}">
      ${depth?'<span class="learn-elbow"></span>':icon('layers',15)}
      ${depth>9?`<small>${depth} 层</small>`:''}<span class="learn-node-title">${esc(label)}</span>
      ${pending?'<u class="running" aria-label="回答中"></u>':error?'<u class="blocked" aria-label="回答失败"></u>':''}
    </button>`;
  }).join('');
}

function learningEntry(m,index){
  const summary=m.kind==='summary', children=index.anchors.get(m.id)||[];
  let content;
  if(m.status==='pending'){
    content=`<p class="thinking learn-pending" role="status">${summary?'正在整理总结':'正在回答'}，可以先读其他分支。</p>`;
  }else if(m.status==='error'){
    content=`<div class="learn-error" role="alert"><p class="red">${esc(m.error)||'暂时无法回答'}</p>
      ${learnButton('retry','重试','refresh','light',m.id)}</div>`;
  }else{
    content=`<div class="learn-answer" data-answer="${esc(m.id)}">${learningMarkdown(m.answer)}</div>
      <div class="row learn-entry-tools">
        ${learnButton('fork','分支追问','branch','link',m.id,'可先选中回答中的一段文字')}
        ${m.model?`<small>${esc(m.model)}</small>`:''}
      </div>
      ${children.length?`<div class="learn-children">${children.map(n=>learnButton('node',n.title,'right','',n.id,n.messages[0]?.question)).join('')}</div>`:''}`;
  }
  return `<article class="learn-entry" data-message="${esc(m.id)}">
    ${summary?`<small class="learn-scope">${icon('spark',14)}分支总结 · ${m.scope?'包含 '+esc(m.scope)+' 个子分支':'仅当前会话'}</small>`:''}
    <h2>${esc(m.question)||(summary?'总结当前会话和全部子分支':'')}</h2>${content}
  </article>`;
}
