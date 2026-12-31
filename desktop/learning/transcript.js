// Only local templates supply markup and actions. Answers never supply raw HTML or URLs.
function learningMarkdown(source){
  const inline=s=>esc(s).replace(/`([^`]+)`|\*\*([^*]+)\*\*/g,
    (_,code,strong)=>code?'<code>'+code+'</code>':'<strong>'+strong+'</strong>');
  const rows=source.split(/\r?\n/), html=[];
  const numbered=/^\s*(\d{1,6})[.)]\s+(.+)$/;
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
    if(numbered.test(line)){
      html.push('<ol>');
      let item=numbered.exec(line);
      while(item){
        html.push('<li value="'+item[1]+'">'+inline(item[2])+'</li>');
        item=numbered.exec(rows[i]);
        if(item)i++;
      }
      html.push('</ol>');
      continue;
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

function learningNodeTitle(space,node){
  // An empty main conversation and pre-title notebooks used a fixed "主线" label.
  return !node.parent&&!node.titleSource&&node.title==='主线'?space.name:node.title;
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
    const ready=node.messages.some(m=>m.kind==='ask'&&m.status==='done');
    counts.set(node.parent,(counts.get(node.parent)||0)+(counts.get(node.id)||0)+Number(ready));
  }
  const waiting=new Set((space.approvals||[]).map(r=>r.node));
  return {tree,counts,pending,anchors,waiting,progress:space.progress,rootTitle:learningNodeTitle(space,space.nodes[space.root])};
}

function learningOutline(index,current){
  return index.tree.map(({node:n,depth})=>{
    const label=depth?n.title:index.rootTitle, pending=index.pending.has(n.id);
    const error=!pending&&n.messages.at(-1)?.status==='error';
    return `<button type="button" data-learn="node" data-id="${esc(n.id)}" aria-current="${n.id===current}"
      title="${esc(label)}" style="--level:${Math.min(depth,9)}">
      ${depth?'<span class="learn-elbow"></span>':icon('layers',15)}
      ${depth>9?`<small>${depth} 层</small>`:''}<span class="learn-node-title">${esc(label)}</span>
      ${index.waiting.has(n.id)?'<small>等待确认</small>':pending?'<u class="running" aria-label="回答中"></u>':error?'<u class="blocked" aria-label="回答失败"></u>':''}
    </button>`;
  }).join('');
}

function learningChild(n,expanded){
  const questions=n.messages.filter(m=>m.kind==='ask');
  const open=expanded.has(n.id);
  return `<div class="learn-child">
    ${learnButton('node',n.title,'right','',n.id,questions[0]?.question)}
    ${questions.length>1?`<button type="button" data-learn="questions" data-id="${esc(n.id)}" aria-expanded="${open}">
      ${questions.length} 个问题 ${icon('down',13)}</button>
      <div class="learn-questions" ${open?'':'hidden'}>${questions.map((q,i)=>
        `<button type="button" data-learn="locate" data-id="${esc(n.id)}" data-message-id="${esc(q.id)}">
          <small>${i+1}</small><span>${esc(q.question)}</span></button>`).join('')}
      </div>`:''}
  </div>`;
}

function learningCopy(message,role){
  const label=role==='question'?'复制问题':'复制回答';
  return `<button type="button" class="mini" title="${label}" aria-label="${label}" data-learn="copy-${role}" data-id="${esc(message.id)}">
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
      <rect x="8" y="8" width="13" height="13" rx="3"/><path d="M15 8V6a3 3 0 0 0-3-3H6a3 3 0 0 0-3 3v6a3 3 0 0 0 3 3h2"/>
    </svg></button>`;
}

function learningElapsed(created){
  const seconds=Math.floor((Date.now()-Date.parse(created))/1000);
  if(!(seconds>=3))return '';
  return seconds<60?seconds+' 秒':Math.floor(seconds/60)+' 分 '+seconds%60+' 秒';
}

function learningPending(m,progress,waiting){
  const label=waiting?'等待确认':progress?.label||(m.kind==='summary'?'正在整理总结':'正在处理');
  return `${progress?.commentary?`<div class="learn-message learn-commentary">${learningMarkdown(progress.commentary)}</div>`:''}
    <div class="row learn-activity">
      <span role="status" class="${waiting?'':'learn-shimmer'}">${esc(label)}</span>
      <small aria-hidden="true">${esc(learningElapsed(m.created))}</small>
    </div>
    ${!waiting&&progress?.detail?`<p>${esc(progress.detail)}</p>`:''}`;
}

function learningFailure(m){
  const titles={
    usageLimitExceeded:'已达到 Codex 使用限额',rateLimitExceeded:'已达到请求频率上限',
    contextWindowExceeded:'已超出模型的上下文窗口',sessionBudgetExceeded:'已达到会话预算上限',
    projectSpendLimitExceeded:'已达到项目支出上限',organizationSpendLimitExceeded:'已达到组织支出上限',
    apiKeySpendLimitExceeded:'已达到 API 密钥支出上限',serverOverloaded:'服务器繁忙',
    unauthorized:'身份验证失败',modelNotFound:'找不到所选模型',sandboxError:'沙箱执行出错',
    httpConnectionFailed:'连接失败',responseStreamDisconnected:'连接已断开'
  };
  const title=Object.hasOwn(titles,m.errorCode)?titles[m.errorCode]:'';
  const date=Number.isSafeInteger(m.resetAt)?new Date(m.resetAt*1000):null;
  const reset=date&&Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',
    {month:'long',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'';
  return `<div class="learn-error" role="alert">
    <svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
      <circle cx="10" cy="10" r="8"/><path d="M10 6v4.5m0 3v.25" stroke-linecap="round"/></svg>
    <div>${title?`<strong>${esc(title)}</strong>`:''}
      <p>${esc(m.error||'未能完成这次回答')}</p>
      ${reset?`<small>额度重置时间为 <time datetime="${date.toISOString()}">${esc(reset)}</time></small>`:''}
      ${learnButton('retry','重试','refresh','light',m.id)}
    </div></div>`;
}

function learningEntry(m,index,expanded,waiting){
  const summary=m.kind==='summary', children=index.anchors.get(m.id)||[];
  let content;
  if(m.status==='pending'){
    content=`<div class="learn-pending">${learningPending(m,index.progress?.[m.id],waiting)}</div>`;
  }else if(m.status==='stopped'){
    content=`<div class="row learn-stopped"><small role="status">已停止生成</small>
      ${learnButton('retry','重试','refresh','link',m.id)}</div>`;
  }else if(m.status==='error'){
    content=learningFailure(m);
  }else{
    content=`<div class="learn-answer learn-message" aria-label="Codex 回复" data-answer="${esc(m.id)}">${learningMarkdown(m.answer)}</div>
      <div class="row learn-entry-tools">
        ${learningCopy(m,'answer')}
        ${learnButton('fork','分支追问','branch','link',m.id,'可先选中回答中的一段文字')}
        ${m.model?`<small>${esc(receiptLabel({actual:m.model,requested:m.options?.model,requestedEffort:m.options?.effort}))}</small>`:''}
        ${(m.options?.skills||[]).map(s=>`<small>$${esc(s.name)}</small>`).join('')}
      </div>
      ${children.length?`<div class="learn-children">${children.map(n=>learningChild(n,expanded)).join('')}</div>`:''}`;
  }
  const question=m.question||(summary?'总结当前会话和全部子分支':'');
  return `<article class="learn-entry" data-message="${esc(m.id)}">
    <div class="learn-user-wrap">
      <div class="learn-user learn-message" aria-label="我的提问">${learningMarkdown(question)}</div>
      <div class="learn-user-actions">
        ${m.created?`<time datetime="${esc(m.created)}">${esc(m.created.slice(11,16))}</time>`:''}
        ${learningCopy(m,'question')}
      </div>
    </div>
    ${summary?`<small class="learn-scope">${icon('spark',14)}分支总结 · ${m.scope?'包含 '+esc(m.scope)+' 个子分支':'仅当前会话'}</small>`:''}
    ${content}
  </article>`;
}
