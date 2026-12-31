// Render requests outside the transcript. Never replace an active response on an unchanged poll.
function learningApprovals(host,space,node,rpc,notify){
  const pending=space.approvals||[];
  // Preserve input and focus on this branch when a sibling starts or finishes a request.
  const active=new Set(pending.map(r=>r.id));
  const existing=new Set();
  for(const card of [...host.children]){
    if(active.has(card.dataset.request))existing.add(card.dataset.request);
    else card.remove();
  }
  const labels={accept:'允许一次',acceptForSession:'本次会话允许',decline:'拒绝',cancel:'取消',
    turn:'本轮允许',session:'本次会话允许',submit:'提交回答'};
  for(const request of pending){
    if(existing.has(request.id))continue;
    const {method,params:p,choices}=request;
    const card=host.ownerDocument.createElement('section');
    card.className='learn-column learn-request';
    card.dataset.request=request.id;
    if(request.node===node.id)host.prepend(card);else host.append(card);
    if(request.node!==node.id){
      const name=space.nodes[request.node]?.title||'主线';
      card.innerHTML=learnButton('node','等待确认 · '+name,'branch','link',request.node);
      continue;
    }
    const input=method==='item/tool/requestUserInput', mcp=method==='mcpServer/elicitation/request';
    const title=input?'请补充信息':mcp?'来自 '+p.serverName+' 的请求':
      method.includes('fileChange')?'允许修改文件？':method.includes('permissions')?'授予额外权限？':'允许执行操作？';
    const fields={kind:'操作类型',command:'命令',cwd:'工作目录',grantRoot:'授权目录',networkApprovalContext:'网络访问',
      additionalPermissions:'额外权限',permissions:'权限',url:'地址',requestedSchema:'表单格式'};
    const detail=Object.keys(fields).filter(k=>p[k]!=null)
      .map(k=>fields[k]+' · '+(typeof p[k]==='string'?p[k]:JSON.stringify(p[k],null,2))).join('\n');
    card.innerHTML='<strong>'+esc(title)+'</strong><p>'+esc(p.reason||p.message||p.description||'')+'</p>'+
      (detail?'<pre dir="ltr">'+esc(detail)+'</pre>':'')+
      (input?p.questions.map((q,i)=>'<label>'+esc(q.question)+
        '<input autocomplete="off" type="'+(q.isSecret?'password':'text')+'" list="learn-choices-'+i+'"></label>'+
        '<datalist id="learn-choices-'+i+'">'+(q.options||[]).map(o=>'<option value="'+esc(o.label)+'">'+esc(o.description||'')+'</option>').join('')+'</datalist>').join(''):'')+
      (mcp&&p.mode!=='url'&&choices.includes('accept')?'<label>按上方表单填写 JSON 对象<textarea autocomplete="off">{}</textarea></label>':'')+
      '<div class="row">'+choices.map((c,i)=>{
        const label=typeof c==='string'?(mcp&&c==='accept'?'确认':labels[c]):'保存以下规则 · '+JSON.stringify(c);
        return '<button type="button" class="light" data-response="'+i+'">'+esc(label)+'</button>';
      }).join('')+'</div>';
    card.addEventListener('click',async event=>{
      const button=event.target.closest('[data-response]');
      if(!button||!event.isTrusted||card.inert)return;
      const choice=Number(button.dataset.response);
      try{
        card.inert=true;
        let values={};
        if(input&&choices[choice]==='submit'){
          const fields=card.querySelectorAll('input');
          values=Object.fromEntries(p.questions.map((q,i)=>[q.id,fields[i].value]));
        }
        if(mcp&&choices[choice]==='accept'&&card.querySelector('textarea')){
          values=JSON.parse(card.querySelector('textarea').value);
        }
        await rpc({op:'learningRespond',space:space.id,node:node.id,message:request.message,
                   request:request.id,choice,values});
        space.approvals=(space.approvals||[]).filter(r=>r.id!==request.id);
        card.remove();
      }catch(error){card.inert=false;notify(error.message,true);}
    });
  }
}
