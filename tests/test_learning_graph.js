// Run with node tests/test_learning_graph.js. Only synthetic conversations are used.
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm');
const graph=vm.createContext({});
for(const file of ['ui','learning/transcript','learning/library','learning/reader','learning/graph']){
  vm.runInContext(fs.readFileSync(__dirname+'/../desktop/'+file+'.js','utf8'),graph);
}

function sample(parents){
  const nodes={};
  for(const [i,parent] of parents.entries()){
    const id=String(i);
    nodes[id]={id,parent:parent===null?'':String(parent),title:'测试 '+id,
      messages:[{kind:'ask',status:'done'}]};
  }
  return {root:'0',nodes,name:'主线测试'};
}
function check(space){
  const map=graph.learningGraphLayout(graph.learningIndex(space).tree);
  assert.equal(map.boxes.length,Object.keys(space.nodes).length);
  const lastY=new Map();
  for(const {node,x,y,children} of map.boxes){
    assert(x>=0&&x+map.width<=map.w&&y>=0&&y+map.height<=map.h);
    if(lastY.has(x))assert(lastY.get(x)+map.height<y);
    lastY.set(x,y);
    if(children.length){
      assert.equal(y,(children[0].y+children.at(-1).y)/2);
      for(const child of children)assert(x+map.width+12<child.x);
    }
  }
  return map;
}
check(sample([null]));
const deep=sample([null,...Array.from({length:15000},(_,i)=>i)]);
check(deep);
const space=sample([null,0,1,0,2,0,3,3,6,6,1,2,5,5]);
space.nodes[0].title='主线';
space.name='</button><iframe src="x">';
space.nodes[3].title='" onfocus="bad';
space.nodes[5].messages[0].status='pending';
space.nodes[2].messages[0].status='error';
const map=check(space);
const html=graph.learningGraphMarkup(map,space,'8');
assert.equal(html.match(/data-learn="node"/g).length,map.boxes.length);
assert.equal(html.match(/data-learn="graph-fork"/g).length,map.boxes.length-2);
assert.equal(html.match(/class="lg-edge/g).length,map.boxes.length-1);
assert.equal(html.match(/lg-path/g).length,3);
assert.equal(html.match(/aria-current="true"/g).length,1);
assert(!html.includes('<iframe')&&!html.includes('" onfocus="'));
assert(html.includes('回答失败')&&html.includes('回答中'));
space.approvals=[{id:'a',node:'5'}];
assert.match(graph.learningGraphMarkup(map,space,'8'),/等待确认/);
assert.match(graph.learningOutline(graph.learningIndex(space),'8'),/等待确认/);
assert.doesNotMatch(graph.learningGraphMarkup(map,space,'8'),/回答中/);
delete space.approvals;
assert.doesNotMatch(graph.learningGraphMarkup(map,space,'8'),/等待确认/);
console.log('PASS · node geometry / 15,000 levels / active path / controls / escaping');
for(const current of Object.keys(space.nodes)){
  const box=map.byId.get(current);
  for(const [width,height] of [[230,180],[500,580],[690,620],[1240,800]]){
    const {scale,x,y}=graph.learningGraphCamera(map,current,width,height,'auto');
    assert(scale>=.84&&scale<=1);
    assert(x+box.x*scale>=0&&x+(box.x+map.width+12)*scale<=width);
    assert(y+box.y*scale>=0&&y+(box.y+map.height)*scale<=height);
    const fit=graph.learningGraphCamera(map,current,width,height,'fit');
    assert(fit.x>=0&&fit.y>=0&&fit.scale*map.w+fit.x<=width&&fit.scale*map.h+fit.y<=height);
  }
}
console.log('PASS · map fit and active node framing at four viewport sizes');

// A new branch always requires an explicit action and a completed source answer.
assert.equal(graph.learningDestination({},'继续解释',{}),'stay');
assert.equal(graph.learningDestination({newBranch:true},'继续解释',null),'stay');
assert.equal(graph.learningDestination({newBranch:true},'继续解释',{}),'branch');
assert.equal(graph.learningDestination({fork:{anchor:'a'}},'继续解释',{}),'fork');
assert.equal(graph.learningDestination({newBranch:true},'/总结 关键概念',{}),'summary');
console.log('PASS · stay by default / explicit fork / summary');

// A manually named root is independent of the notebook and survives HTML rendering.
space.nodes[0].titleSource='manual';
space.nodes[0].title='标题 <b> & "文字"';
for(const rendered of [graph.learningGraphMarkup(map,space,'0'),graph.learningOutline(graph.learningIndex(space),'0')]){
  assert(rendered.includes('标题 &lt;b&gt; &amp; &quot;文字&quot;'));
  assert(!rendered.includes('<b>'));
}
console.log('PASS · node titles and escaping');

space.nodes[5].messages[0].status='stopped';
assert.match(graph.learningGraphMarkup(map,space,'5'),/已停止生成/);
const stopped=graph.learningEntry({id:'paused',status:'stopped',question:'保留问题'},
  {anchors:new Map()},new Set());
assert.match(stopped,/保留问题/);
assert.match(stopped,/已停止生成/);
assert.match(stopped,/data-learn="retry"/);
assert.doesNotMatch(stopped,/data-answer|data-learn="fork"|role="alert"/);

// Questions and answers share safe Markdown, while each role keeps its own presentation.
const entry=graph.learningEntry({
  id:'message',status:'done',kind:'ask',created:'2026-12-31T15:20:00+08:00',
  question:'1. 第一个问题\n2. <img src=x>\n3. **第三个问题**',
  answer:'第一段\n~~~sql\nselect 1\n~~~\n字段|说明\n---|---\nx|值'
},{anchors:new Map()},new Set());
assert.match(entry,/class="learn-user learn-message"/);
assert.match(entry,/class="learn-answer learn-message"/);
assert.equal(entry.match(/<li value=/g).length,3);
assert(!entry.includes('<img')&&entry.includes('&lt;img src=x&gt;'));
assert(entry.includes('15:20')&&entry.includes('<pre>select 1</pre>')&&entry.includes('<table>'));
for(const state of ['pending','error']){
  const html=graph.learningEntry({id:'x',question:'问题',status:state},{anchors:new Map()},new Set());
  assert(html.includes('learn-user learn-message')&&!html.includes('learn-answer learn-message'));
}
console.log('PASS · chat roles / numbered questions / escaped markup / wide blocks');

const branchTree=graph.learningIndex(sample([null,0,1,0,1,2])).tree;
assert.deepEqual(Array.from(graph.learningDescendants(branchTree,'1')),['2','5','4']);
assert.equal(graph.learningDescendants(branchTree,'3').length,0);
assert.equal(graph.learningDescendants(graph.learningIndex(deep).tree,'1').length,14999);
const removal=graph.learningDeletePrompt({name:'<svg>',count:3,parent:'<button>'});
assert(!removal.includes('<svg>')&&!removal.includes('<button>'));
assert.match(removal,/value="promote" checked/);
assert.match(removal,/共 4 个会话/);
assert.doesNotMatch(graph.learningDeletePrompt({name:'leaf',count:0}),/delete-mode/);
assert.doesNotMatch(graph.learningDeletePrompt({name:'all',count:4,whole:true}),/delete-mode/);
console.log('PASS · deletion scope / deep trees / safe defaults / escaped titles');

const progressEntry={id:'req',status:'pending',question:'模拟请求',created:new Date(Date.now()-67000).toISOString()};
const activity={label:'正在执行命令',commentary:'正在核对 **参数** <img>',detail:'<svg>'};
const view={anchors:new Map(),progress:{req:activity}};
const running=graph.learningEntry(progressEntry,view,new Set());
assert.match(running,/正在执行命令/);
assert.match(running,/1 分 /);
assert.match(running,/<strong>参数<\/strong>/);
assert(!running.includes('<img>')&&!running.includes('<svg>'));
const awaiting=graph.learningEntry(progressEntry,view,new Set(),true);
assert.match(awaiting,/等待确认/);
assert.doesNotMatch(awaiting,/正在执行命令/);
const failure={...progressEntry,status:'error',error:'Usage limit <img>',errorCode:'usageLimitExceeded'};
const notice=graph.learningEntry({...failure,resetAt:1798718875},view,new Set());
assert.match(notice,/已达到 Codex 使用限额/);
assert.match(notice,/Usage limit &lt;img&gt;/);
assert.match(notice,/额度重置时间/);
assert.match(notice,/data-learn="retry"/);
assert.doesNotMatch(graph.learningEntry(failure,view,new Set()),/额度重置时间/);
assert.doesNotMatch(graph.learningEntry({...failure,errorCode:'constructor'},view,new Set()),/native code/);
console.log('PASS · pending activity and elapsed time / approvals / native quota errors / optional reset');
