// Rendering is local and read-only. Old workspaces keep their original log strings.
const effortName=value=>({none:'无',minimal:'极低',low:'低',medium:'中',high:'高',xhigh:'很高',max:'Max',ultra:'Ultra'})[value]||value;
const modelLabel=(model,effort)=>model+(effort?' · '+effortName(effort):'');
const phaseNames={plan:'分析规划',run:'实现',revise:'返工'};
function receiptLabel(r){
  if(!r)return '';
  const name=r.actual||'请求 '+(r.requested||'Codex 默认');
  const changed=r.actual&&r.requested&&r.actual!==r.requested;
  return modelLabel(name,r.effort||r.requestedEffort)+(changed?'（原选 '+r.requested+'）':'');
}

function taskHistory(history){
  const events=[];
  for(const entry of history){
    if(typeof entry!=='string'){events.push(entry);continue;}
    const stamp=entry.match(/^(\d{4}-\d\d-\d\dT\S+) /);
    const start=stamp?.[1]||'', text=entry.slice(stamp?.[0].length||0);
    const last=events.at(-1);
    const dispatch=text.match(/^(plan|run|revise) ([\s\S]*)$/);
    const result=text.match(/^(planned|blocked|review) · ([\s\S]*)$/);
    if(dispatch){
      const [,phase,body]=dispatch;
      const sent=body.match(/^· 服务端模型 (.+)$/);
      if(sent&&last?.legacy&&last.phase===phase&&!last.end){
        last.reported=sent[1];
        continue;
      }
      const request=body.match(/ · 请求模型 (.+)$/);
      const preserve=last?.start===start&&last.summary?.match(/^本次确认保留已有工作区修改 · (\d+) 项$/);
      if(preserve&&!last.phase)events.pop();
      events.push({legacy:true,start,phase,note:request?body.slice(0,request.index):body,
                   requested:request?.[1],preserved:preserve?.[1]});
    }else if(result&&last?.legacy&&last.phase&&!last.end){
      last.end=start;
      last.state=result[1];
      // User text can also contain " · ". Never guess which part is evidence.
      const parts=result[2].split(' · ');
      if(parts.length===3)[last.summary,last.tests,last.risk]=parts;
      else last.raw=result[2];
    }else{
      events.push({start,summary:text});
    }
  }
  return events;
}
function activityText(value){
  // Only decorate inline code. Model HTML and links are always inert text.
  return `<p class="copy">${esc(value).replace(/`([^`\n]+)`/g,'<code>$1</code>')}</p>`;
}
function activityPart(label,value,kind=''){
  return value?`<div class="activity-part ${kind}"><h4>${esc(label)}</h4>${activityText(value)}</div>`:'';
}
function timelineItem(e,index){
  const time=e.start?.slice(5,19).replace('T',' ')||'';
  const seconds=Math.round((Date.parse(e.end)-Date.parse(e.start))/1000);
  const elapsed=seconds>0?(seconds>=60?Math.floor(seconds/60)+' 分 ':'')+seconds%60+' 秒':'';
  const state={planned:'方案已返回',review:'自测通过',blocked:'受阻',running:'执行中',planning:'规划中'}[e.state];
  const title=phaseNames[e.phase]||'操作';
  const model=receiptLabel(e.model)||e.reported||(e.requested?'请求 '+e.requested:'');
  const preview=e.risk||e.note||e.summary||e.raw||'尚未收到回执';
  return `<details class="event" data-event="${index}" data-phase="${esc(e.phase)}" data-state="${esc(e.state)}">
    <summary><span class="event-top"><strong>${title}</strong>${state?`<span class="outcome">${state}</span>`:''}
    <time title="${esc(e.start)}">${esc(time)}</time>${elapsed?`<span>${elapsed}</span>`:''}${icon('down',13)}</span>
    <span class="excerpt">${esc(preview)}</span></summary>
    <div class="event-body">
      ${model?`<small>${esc(model)}</small>`:''}
      ${e.preserved?`<small>已确认保留 ${esc(e.preserved)} 项已有修改</small>`:''}
      ${activityPart('补充指令',e.note)}
      ${activityPart(e.phase==='plan'?'方案':'结果',e.summary)}
      ${activityPart(e.phase==='plan'?'测试计划':'自测回执',e.tests,'commands')}
      ${activityPart('风险与阻塞',e.risk,'warning')}
      ${activityPart('原始回执',e.raw)}
    </div></details>`;
}

function brief(text){
  if(text.length<180&&text.split('\n').length<6)return activityText(text);
  return `<details class="brief" data-event="full"><summary><span class="excerpt">${esc(text)}</span>
    <span class="more">展开全文</span><span class="less">收起全文</span></summary>${activityText(text)}</details>`;
}
function historyView(events){
  const totals={all:events.length,plan:0,write:0,blocked:0};
  for(const e of events){
    if(e.phase==='plan')totals.plan++;
    if(['run','revise'].includes(e.phase))totals.write++;
    if(e.state==='blocked')totals.blocked++;
  }
  const filters={all:'全部',plan:'规划',write:'实现与返工',blocked:'受阻'};
  const bar=events.length<4?'':`<div class="history-filters" role="group" aria-label="筛选操作记录">
    ${Object.keys(filters).filter(k=>totals[k]).map(k=>`<button type="button" data-history="${k}"
      aria-pressed="${k==='all'}">${filters[k]} ${totals[k]}</button>`).join('')}</div>`;
  return bar+`<div class="timeline">${events.map(timelineItem).reverse().join('')}</div>`;
}
function filterHistory(panel,filter){
  for(const button of panel.querySelectorAll('[data-history]')){
    button.setAttribute('aria-pressed',button.dataset.history===filter);
  }
  for(const event of panel.querySelectorAll('.event')){
    const {phase,state}=event.dataset;
    event.hidden=!(filter==='all'||(filter==='plan'&&phase==='plan')||
      (filter==='write'&&['run','revise'].includes(phase))||(filter==='blocked'&&state==='blocked'));
  }
}
function taskPanels(task,selected){
  const events=taskHistory(task.history), last=events.at(-1);
  const plan=events.findLast(e=>e.state==='planned');
  const prior=events.findLast(e=>['run','revise'].includes(e.phase)&&e.end);
  const priorTime=prior?.end.slice(0,16).replace('T',' ');
  const planned=task.state==='planned', writing=['run','revise'].includes(last?.phase);
  const active=selected||(writing||['review','running','access_confirmed'].includes(task.state)?'result':'plan');
  const tabs={plan:'方案',result:'实现',tests:'测试',history:'操作记录 '+events.length,repo:'仓库'};
  const header=`<div class="activity-nav" role="group" aria-label="项目记录">${Object.entries(tabs).map(([key,name])=>
    `<button type="button" data-panel="${key}" aria-pressed="${key===active}">${name}</button>`).join('')}</div>`;
  const receipt=key=>task.models?.[key]?`<small class="receipt">${phaseNames[key]} · ${esc(receiptLabel(task.models[key]))}</small>`:'';
  const empty=message=>`<p>${message}</p>`;
  let content='';
  if(active==='history'){
    content=events.length?historyView(events):empty('尚无操作记录');
  }else if(active==='repo'){
    content=activityPart('关联仓库',task.roots.join('\n'),'commands')
      +activityPart('工作区差异 · 含已有修改',task.files.join('\n')||'暂无差异记录','commands')
      +activityPart('Codex 会话',task.thread,'commands');
  }else if(active==='tests'){
    const planning=planned||last?.phase==='plan';
    content=planning?activityPart('测试计划 · 尚未确认执行',task.tests,'commands'):
      activityPart(task.state==='review'?'项目自测回执':'测试信息 · 未确认通过',task.tests,'commands');
    content=content||empty('暂无本轮测试记录。');
    if(!writing&&prior?.tests){
      content+=activityPart('历史自测 · '+priorTime+' · 不计入本轮',prior.tests,'commands');
    }
  }else if(active==='plan'){
    const text=task.plan?(planned?task.summary:plan?.summary||task.plan):
      (!writing&&['planning','blocked'].includes(task.state)?task.summary:'');
    content=text?receipt('plan')+brief(text):empty('尚无有效方案');
    if(planned&&task.tests)content+=empty('拟执行的检查见「测试」，尚未开始本轮实现。');
  }else{
    const key=last?.phase==='revise'?'revise':'run';
    if(writing||['review','running'].includes(task.state))content=receipt(key)+brief(task.summary);
    else if(task.state==='access_confirmed')content=brief(task.summary);
    else{
      content=empty('本轮尚无实现结果。');
      if(prior){
        content+=activityPart('上次'+phaseNames[prior.phase]+' · '+priorTime+
          (prior.state==='review'?' · 当时自测通过':' · 受阻'),prior.summary||prior.raw);
      }
    }
  }
  return header+`<div class="activity-content" data-view="${active}">${content}</div>`;
}
