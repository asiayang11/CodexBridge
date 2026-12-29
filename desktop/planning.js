// Model results are inert text. Only the dashboard can authorize an operation.
function projectCapability(profile){
  if(!profile)return '';
  return `<div class="project-capability"><p class="copy">${esc(profile.role)}</p>
    <details data-target="${esc(profile.target)}"><summary>能力快照 · ${esc(profile.updated?.slice(0,16).replace('T',' '))}</summary>
      ${activityPart('接口与依赖',profile.interfaces.join('\n'))}
      ${activityPart('代码依据',profile.evidence.join('\n'),'commands')}
      <small>下次自主规划时重新核对工作区。</small></details></div>`;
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
