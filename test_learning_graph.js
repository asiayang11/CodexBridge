// Run with node test_learning_graph.js. Only synthetic conversations are used.
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm');
const graph=vm.createContext({});
for(const file of ['board','learning','learning_graph']){
  vm.runInContext(fs.readFileSync(__dirname+'/desktop/'+file+'.js','utf8'),graph);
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
