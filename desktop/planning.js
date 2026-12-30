// Model results are inert text. Only the dashboard can authorize an operation.
function capTime(value){
  return esc(value?.slice(0,16).replace('T',' '));
}

function capabilityStatus(profile,state){
  if(state.status==='running')return '<em class="thinking">只读分析中</em>';
  if(state.status==='failed')return '<em class="red">分析失败</em>';
  if(!profile)return '<em class="cap-empty">尚未分析</em>';
  return state.needsRefresh?'<em class="cap-old">待更新</em>':'<em class="cap-ok">已分析</em>';
}

function projectCapability(project,profile,state,group){
  const {target,label,roots}=project, paths=profile?.interfaces||[];
  return `<article class="repo project-capability" data-target="${esc(target)}" data-state="${esc(state.status)}">
    <div class="row"><h2>${icon('folder',17)}${esc(group?baseName(roots[0]):label)}</h2><i></i>${capabilityStatus(profile,state)}</div>
    <div class="cap-target"><code>${esc(target)}</code>${group?`<small>整组 ${esc(group.target)}</small>`:''}</div>
    <div class="cap-summary">
      ${profile?`<h4>AI 分析</h4><p class="cap-role copy excerpt">${esc(profile.role)}</p>`:
        `<p>${state.status==='running'?'正在查阅本仓代码，完成后自动更新。':'可以先补充业务背景，或直接分析仓库职责与接口。'}</p>`}
      ${paths.length?`<div class="cap-interfaces">${paths.slice(0,2).map(v=>`<code title="${esc(v)}">${esc(v)}</code>`).join('')}${paths.length>2?`<small>另有 ${paths.length-2} 项</small>`:''}</div>`:''}
      ${state.note?`<div class="cap-note"><h4>手动补充</h4><p class="copy excerpt">${esc(state.note)}</p></div>`:''}
      ${!project.available?'<p class="red">仓库不可用，仍可保存补充。</p>':''}
    </div>
    <div class="row cap-footer"><small>${profile?`${profile.evidence.length} 条代码依据`:'仅限当前空间'}</small><i></i>
      ${btn('capability',profile?'查看与补充':'分析与补充','right','link',target)}</div>
  </article>`;
}

function capabilityResult(project,profile,state){
  const list=(title,items,kind)=>items.length?`<details class="${kind}" ${items.length<=3?'open':''}>
    <summary>${esc(title)} · ${items.length}</summary>
    <ul>${items.map(v=>`<li>${esc(v)}</li>`).join('')}</ul></details>`:'';
  const model=receiptLabel(state.model);
  return `<div class="row"><h3>${icon('spark')}AI 分析</h3><i></i>${capabilityStatus(profile,state)}</div>
    ${state.error?`<div class="warning">${activityText(state.error)}</div>`:''}
    ${!project.available?'<p class="red">仓库目录不可用，请检查空间设置。仍可编辑并保存补充。</p>':''}
    ${profile?`<small>${state.status==='idle'?'生成于':'上次成功于'} ${capTime(profile.updated)}</small>
      ${activityText(profile.role)}
      ${list('接口与依赖',profile.interfaces,'cap-apis')||'<p>尚未识别到对外接口或依赖。</p>'}
      ${list('代码依据',profile.evidence,'cap-evidence')}`:
      '<p>还没有分析结论。开始分析后，仓库职责、接口和代码依据会显示在这里。</p>'}
    ${model?`<small>分析模型 · ${esc(model)}</small>`:''}
    ${state.needsRefresh&&profile&&state.status==='idle'?'<p>补充已更改。重新生成或下次自主规划时会按新内容核对。</p>':''}`;
}

function capabilityDrawer(project){
  return `<div class="body capability-detail" data-target="${esc(project.target)}">
    <div class="cap-location"><strong>${esc(project.label)}</strong><small>${esc(project.roots[0])}</small></div>
    <section class="cap-result" aria-live="polite"></section>
    <section class="cap-editor">
      <div class="row"><label for="capability-note">手动补充</label><i></i>${btn('clear-capability','清空','','link')}</div>
      <textarea id="capability-note" rows="4" maxlength="4000" placeholder="例如，本仓负责查询接口。旧版调用方仍依赖兼容字段，新增字段要同步核对。"></textarea>
      <div class="row"><small id="cap-note-time"></small><i></i><small id="cap-note-count"></small></div>
      <p>补充会单独保留，供下次自主规划选项目和本仓调研时参考。请勿填写密钥。</p>
      <div class="warning" id="cap-conflict" hidden>资料已更新。请保留草稿并重新打开，核对后再提交。</div>
    </section>
    <div class="cap-help"><p>仅保存补充不会调用模型。分析会先保存补充，再只读核对本仓代码。工作区未变时会参考上次结论。</p>
      <small>分析规划 · <span data-stage="plan"></span></small></div>
    </div><div class="actions">${btn('save-capability','仅保存补充','','light')}${btn('analyze-capability','开始分析','refresh','primary')}</div>`;
}

function planningQuestions(p){
  const questions=new Set(p.questions||[]);
  return questions.size?`<div class="plan-questions warning"><h3>待解决</h3>
    ${[...questions].map(text=>activityText(text)).join('')}</div>`:'';
}

function investigation(p){
  const roles={modify:'需修改',verify:'仅核验',unrelated:'无关',unknown:'证据不足'};
  const rows=new Map((p.candidates||[]).map(c=>[c.target,c]));
  for(const r of p.findings||[])rows.set(r.target,{...rows.get(r.target),...r});
  if(!rows.size)return '';
  return `<section class="plan-list"><h3>项目分工 · ${rows.size}</h3>${[...rows.values()].map(r=>
    `<details class="plan-finding" data-target="${esc(r.target)}" data-plan-item="scope-${esc(r.target)}">
      <summary><span class="row">${icon('right',14)}<code>${esc(r.target)}</code><i></i>
        <em class="${r.role==='unknown'?'red':''}">${r.role?esc(roles[r.role]):'候选'}</em></span>
        <span class="excerpt">${esc(r.scope||r.reason)}</span></summary>
      ${activityPart('入选原因',r.reason)}
      ${activityPart('调研结果',r.plan)}
      ${activityPart('接口与依赖',r.interfaces?.join('\n'))}
      ${activityPart('建议补查',r.related?.join('、'))}
      ${activityPart('代码依据',r.evidence?.join('\n'),'commands')}
      ${activityPart('测试计划',r.tests?.join('\n'))}</details>`).join('')}</section>`;
}

function sharedContracts(p,compact=false){
  if(!p.contracts?.length)return '';
  return `<section class="plan-list"><h3>接口契约 · ${p.contracts.length}</h3>${p.contracts.map((c,i)=>
    `<details class="plan-contract" data-plan-item="contract-${i}" ${!compact&&p.contracts.length===1?'open':''}>
      <summary><span class="row">${icon('right',14)}<strong>${esc(c.name)}</strong></span>
        <span>提供方 ${esc(c.provider)} · 使用方 ${esc(c.consumers.join('、'))}</span></summary>
      ${c.fields.length?`<table><thead><tr><th>字段</th><th>类型</th><th>含义</th></tr></thead>
        <tbody>${c.fields.map(field=>`<tr><td>${esc(field.name)}</td><td>${esc(field.type)}</td><td>${esc(field.meaning)}</td></tr>`).join('')}</tbody></table>`:''}
      ${activityPart('行为约定',c.behavior)}
      ${activityPart('兼容要求',c.compatibility)}
      ${activityPart('示例',c.example,'commands')}
      ${activityPart('验收场景',c.acceptance)}</details>`).join('')}</section>`;
}

function contractChecks(p){
  if(!p.checks?.length)return '';
  const total=p.findings.filter(f=>['modify','verify'].includes(f.role)).length;
  return `<section class="plan-list"><h3>各方复核 · ${p.checks.filter(r=>r.agreed).length} / ${total} 同意</h3>
    ${p.checks.map(r=>`<details class="plan-check" data-target="${esc(r.target)}" data-plan-item="check-${esc(r.target)}">
      <summary><span class="row">${icon('right',14)}<code>${esc(r.target)}</code><i></i>
        <em class="${r.agreed?'':'red'}">${r.agreed?'同意':'有分歧'}</em></span>
        <span class="excerpt">${esc(r.reason)}</span></summary>
      ${activityPart('代码依据',r.evidence.join('\n'),'commands')}</details>`).join('')}</section>`;
}

function planningView(p,editable){
  const busy=p.status==='running',blocked=p.status==='blocked';
  const model=receiptLabel(p.model);
  return `<section data-planning="${esc(p.status)}">
    <div class="plan-heading"><div class="row">
      <h3>${icon('branch')}自主规划</h3><i></i>
      <em class="${blocked?'red':''}">${busy?'只读调研中':blocked?'待处理':'规划完成'}</em>
      ${editable&&!busy?btn('replan',blocked?'补充并重试':'重新规划','refresh','link'):''}</div>
      <p role="status" class="${busy?'thinking':''}">${esc(p.step)}</p>
      ${model?`<small>${esc(model)}</small>`:''}
      ${p.note?activityPart('补充指令',p.note):''}</div>
    ${planningQuestions(p)}${investigation(p)}${sharedContracts(p)}${contractChecks(p)}
    ${p.status==='ready'&&!p.locked&&editable&&p.findings.some(r=>r.role==='modify')?'<p>规划和接口复核只读，确认执行后才会修改下方列出的仓库。</p>':''}
  </section>`;
}
