// Plain text only. Actions are local constants, never markup or action names from the model.
function composeBar(){
  return `<section class="compose" aria-label="空间协调 Agent">
    <div class="compose-inner">
      <textarea id="say" rows="2" maxlength="12000" aria-label="给空间协调 Agent 发消息" placeholder="告诉协调 Agent 你要做什么，或输入 F 编号和 @项目 追问…"></textarea>
      <div class="row">
        <button type="button" class="agent-link" data-act="chat">${icon('chat')}协调 Agent <span data-stage="chat"></span></button>
        <label class="check auto" title="仅本轮生效。允许创建需求并派发就绪的只读任务，不授权代码修改"><input type="checkbox" id="auto-read">本轮自动派发只读分析</label>
        <i></i><span id="activity" role="status"></span>
        <button class="primary send" type="button" data-act="send" title="发送（⌘ Enter）" aria-label="发送">${icon('send',18)}</button>
      </div>
    </div>
  </section>`;
}

function conversationPane(){
  return `<div class="conversation"><div class="row"><h2>${icon('chat',18)}空间协调 Agent</h2><i></i>
    ${btn('reset-chat','新会话','plus','link')}</div>
    <div id="transcript" role="log" aria-label="协调记录"></div></div>`;
}

function refinePane(){
  return `<div class="refinement">
    <div class="row"><h3>${icon('spark')} 需求优化 <small data-stage="refine"></small></h3><i></i>${btn('refine-settings','提示词偏好','','link')}</div>
    <label class="field" id="preferences" hidden>本空间的补充要求
      <textarea id="guidance" rows="3" maxlength="4000" placeholder="例如，接口变更需要兼容旧版本。优先提供请求样例、失败场景和联测方法。"></textarea>
      <small>随下一条优化消息保存。基础提示词会保留原意，按需补充范围、契约、依赖和验收标准。</small>
    </label>
    <div id="refine-log" role="log" aria-label="优化记录"></div>
    <div class="row"><textarea rows="1" maxlength="12000" id="refine-input" aria-label="补充需求" placeholder="可补充约束，或直接优化上面的描述"></textarea>
    ${btn('refine','优化描述','spark','light')}</div>
    <small>独立会话 · 可以继续追问，采用前不会覆盖表单或派发。</small>
  </div>`;
}

function draftBlock(p){
  return `<h3>${esc(p.title)}</h3><p class="copy">${esc(p.description)}</p>
    <h4>共同验收条件</h4><p class="copy">${esc(p.criteria)}</p>
    ${p.tasks.map(t=>`<div class="suggested-task"><code>${esc(t.target)}</code>
      <p class="copy">${esc(t.scope)}</p>
      <small>${t.after.length?'等待 '+esc(t.after.join('、')):'可并行'}</small></div>`).join('')}`;
}

function suggestion(m,latest,refining){
  const p=m.proposal;
  if(!p?.action)return '';
  const name={draft:'需求草稿',plan:'只读分析',run:'实施建议 · 等待确认',revise:'返工建议 · 等待确认'}[p.action];
  const draft=p.action==='draft';
  let controls='';
  if(m.used)controls=btn('go-feature','查看 '+m.used,'right','link',m.used);
  else if(!latest&&draft&&!refining)controls=btn('edit-proposal','编辑草稿','edit','light',m.id);
  else if(latest){
    if(refining)controls=btn('apply-text','仅采用文案','','light',m.id)+(p.tasks.length?btn('apply-all','采用文案及分工','','primary',m.id):'');
    else if(draft)controls=btn('edit-proposal','编辑草稿','edit','light',m.id)+btn('adopt','建卡并派发只读分析','','primary',m.id);
    else if(p.action==='plan')controls=btn('adopt','派发只读分析','','primary',m.id);
    else controls=btn('review-proposal','核对方案与写入范围','right','light',m.id);
  }
  return `<details class="proposal" ${latest?'open':''}><summary>${esc(name)}${p.fid?' · '+esc(p.fid):''}</summary>
    ${draft?draftBlock(p):`<div class="pills">${p.targets.map(t=>`<code>${esc(t)}</code>`).join('')}</div>
    <p class="copy">${esc(p.note)}</p>`}
    ${controls?`<div class="job-actions">${controls}</div>`:''}</details>`;
}

function transcript(data,refining=false){
  if(!data?.messages?.length){
    if(refining)return '';
    return `<div class="intro"><h2>从一个需求开始</h2><p>我可以帮你厘清范围、分配项目和汇总回执。修改代码前，你会看到完整的执行方案和仓库列表。</p>
      <div class="row">${btn('example','拆解新需求','branch','light','draft')}${btn('example','检查项目进展','board','light','progress')}</div></div>`;
  }
  const latest=data.messages.filter(m=>!m.batch).at(-1);
  return data.messages.map(m=>{
    const last=m===latest&&!data.working&&!m.used;
    if(m.role==='system')return `<div class="system-note ${m.error?'red':''}">${esc(m.text)}
      ${m.fid?btn('go-feature','查看 '+m.fid,'right','link',m.fid):''}</div>`;
    if(m.role==='user')return `<div class="bubble"><p class="copy">${esc(m.text)}</p>${m.auto?'<small>本轮允许只读派发</small>':''}</div>`;
    return `<article class="answer"><div class="row"><strong>${refining?'需求优化':m.stage==='summary'?'回执汇总':'协调 Agent'}</strong>${m.model?`<small>${esc(modelLabel(m.model,m.effort))}</small>`:''}
      ${m.fid?btn('go-feature','查看 '+m.fid,'right','link',m.fid):''}</div>
      <p class="copy">${esc(m.text)}</p>${suggestion(m,last,refining)}</article>`;
  }).join('')+(data.busy?`<p class="thinking">${esc(data.phase)}…</p>`:'');
}

function conversationController({get,rpc,space,features,notify,showChat,reload,openForm,openFeature,confirmWrite,values,fill}){
  let main=null, opt=null, formId='', original='', stamp=0, revision=0;
  const call=payload=>rpc({space:space().id,...payload});
  const pendingText=new Map();
  function draw(data,force=false){
    const changed=force||JSON.stringify(main)!==JSON.stringify(data);
    main=data;
    if(!get('#say'))return;
    const log=get('#transcript');
    if(log&&changed){
      const pos=get('#content'), follow=force||pos.scrollHeight-pos.scrollTop-pos.clientHeight<100;
      log.innerHTML=transcript(main);
      if(follow)pos.scrollTop=pos.scrollHeight;
    }
    get('#activity').textContent=main?.busy?main.phase:'';
    get('[data-act=send]').disabled=!!main?.working;
    if(get('[data-act=reset-chat]'))get('[data-act=reset-chat]').disabled=!!main?.busy;
  }
  function drawOpt(data,force=false){
    if(!get('#refine-log'))return;
    const changed=force||JSON.stringify(opt)!==JSON.stringify(data);
    opt=data;
    if(!changed)return;
    get('#refine-log').innerHTML=transcript(opt,true);
    get('#refine-log').scrollTop=get('#refine-log').scrollHeight;
    const button=get('[data-act=refine]');
    button.textContent=opt?.busy?'优化中…':opt?.messages?.length?'继续优化':'优化描述';
    button.disabled=!!opt?.busy;
  }
  async function poll(){
    if(!space()||!get('#say'))return;
    const now=++stamp, key=space().id, rid=opt?.session;
    const mainReply=await call({op:'conversation',session:'main'});
    if(now!==stamp||space()?.id!==key)return;
    draw(mainReply);
    if(rid&&rid===opt?.session&&get('#refine-log')&&opt?.busy){
      const reply=await call({op:'conversation',session:rid});
      if(now===stamp&&rid===opt?.session&&space()?.id===key)drawOpt(reply);
    }
  }
  function setup(){
    stamp++;main=null;opt=null;
    get('#say').value=pendingText.get(space().id)||'';
    get('#say').addEventListener('input',e=>pendingText.set(space().id,e.target.value));
    poll().catch(e=>notify(e.message,true));
  }
  async function setupForm(fid,source){
    const n=++revision;
    formId=fid;opt=null;original=source?.original||'';
    get('#guidance').value=main?.guidance||'';
    if(source?.refiner){
      const r=await call({op:'conversation',session:source.refiner});
      if(n!==revision||!get('#refine-log'))return;
      get('#guidance').value=r.guidance;
      drawOpt(r,true);
    }
  }
  function proposal(id,refining){
    const data=refining?opt:main;
    const m=data?.messages.filter(x=>!x.batch).at(-1);
    if(!m?.proposal||m.id!==id||data.working||m.used)throw Error('建议已更新，请核对最新一条消息');
    return m.proposal;
  }
  async function action(act,id){
    stamp++;
    if(act==='chat'){showChat();draw(main,true);get('#say').focus();return;}
    if(act==='example'){
      const el=get('#say');
      el.value=id==='draft'?'请帮我拆解这个需求，先列出影响的项目、接口约定和验收条件。需求是':'请汇总当前空间的需求进度，重点告诉我还有哪些阻塞和需要我决策的事项。';
      el.focus();pendingText.set(space().id,el.value);return;
    }
    if(act==='send'||act==='summarize'){
      const el=get('#say'), text=el.value.trim(),auto=get('#auto-read').checked;
      if(act==='send'&&!text)throw Error('请先写下你的需求或问题');
      const r=await call(act==='send'?{op:'dialog',mode:'chat',text,auto}:{op:'dialog',mode:'summary',fid:id});
      if(act==='send'){
        if(text===el.value.trim()){el.value='';pendingText.delete(space().id);}
        get('#auto-read').checked=false;
      }
      showChat();draw(r,true);return;
    }
    if(act==='reset-chat'){
      const r=await call({op:'resetDialog',session:'main'});
      get('#auto-read').checked=false;draw(r,true);return;
    }
    if(act==='adopt'){
      const r=await call({op:'adopt',message:id,confirm:true});
      draw(r,true);await reload();return;
    }
    if(act==='go-feature'){await reload();openFeature(id);return;}
    if(act==='review-proposal'||act==='edit-proposal'){
      if(act==='edit-proposal'){
        const history=main.messages.filter(m=>!m.batch), index=history.findIndex(m=>m.id===id);
        const p=history[index]?.proposal;
        if(p?.action!=='draft')throw Error('找不到该草稿');
        await reload();
        return openForm({...p,original:history[index-1]?.text||''});
      }
      const p=proposal(id,false);
      await reload();
      if(features()[p.fid]?.rev!==p.rev)throw Error('需求已变化，请重新核对最新方案');
      return confirmWrite(p);
    }
    if(act==='refine-settings'){
      const el=get('#preferences');el.hidden=!el.hidden;
      if(!el.hidden)get('#guidance').focus();return;
    }
    if(act==='refine'){
      const draft=values(), el=get('#refine-input'), input=el.value.trim();
      if(!draft.title&&!draft.description&&!input)throw Error('请先填写需求描述或补充要求');
      const r=await call({op:'dialog',mode:'refine',draft,...(opt?{session:opt.session}:{}),
        text:input||'请优化当前需求，补充可验证的验收条件和必要的项目分工。',guidance:get('#guidance').value.trim()});
      if(el.value.trim()===input)el.value='';
      drawOpt(r,true);return;
    }
    if(act==='apply-all'||act==='apply-text'){
      const p=proposal(id,true);
      if(!original)original=opt.original;
      fill(p,act==='apply-all');
      const raw=get('#raw-text');raw.textContent=original;raw.parentElement.hidden=!original;
      get('#description').focus();notify('已填入表单，仍可编辑。保存后才会更新需求。');return;
    }
  }
  return {setup,setupForm,poll,action, redraw:()=>draw(main,true),
    meta:fid=>fid===formId?{original:original||opt?.original||'',refiner:opt?.session||''}:{}};
}
