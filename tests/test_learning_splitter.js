// Run with node tests/test_learning_splitter.js. Simulate input on a narrow or wide reader.
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm');
const values=new Map();
let resize;
const env=vm.createContext({
  AbortController,
  ResizeObserver:class {
    constructor(fn){resize=fn;}
    observe(){}
    disconnect(){resize=null;}
  },
  localStorage:{
    getItem:key=>values.get(key),
    setItem:(key,value)=>values.set(key,value),
    removeItem:key=>values.delete(key)
  }
});
vm.runInContext(fs.readFileSync(__dirname+'/../desktop/learning/splitter.js','utf8'),env);
const classes=new Set(['learn-map']), attrs={};
const aside={
  style:{},
  get offsetWidth(){return parseInt(this.style.flexBasis)||(classes.has('learn-map')?624:300);}
};
const bar=Object.assign(new EventTarget(),{
  offsetWidth:12, classList:new Set(),
  setAttribute(key,value){attrs[key]=value;},
  setPointerCapture(id){this.capture=id;},
  hasPointerCapture(id){return this.capture===id;},
  releasePointerCapture(){this.capture=null;}
});
bar.classList.remove=bar.classList.delete;
const room={
  clientWidth:1200, classList:{contains:key=>classes.has(key)},
  querySelector:selector=>selector==='.learn-aside'?aside:bar
};
const fire=(type,args={})=>bar.dispatchEvent(Object.assign(new Event(type,{cancelable:true}),
  {pointerId:1,isPrimary:true,button:0},args));
const width=()=>aside.offsetWidth;
let splitter=env.createLearningSplitter();
splitter.mount(room);
assert.equal(width(),624);
assert.equal(attrs['aria-valuemax'],790);
fire('pointerdown',{clientX:624});
fire('pointermove',{clientX:900,pointerId:2});
assert.equal(width(),624);
fire('pointermove',{clientX:280});
assert.equal(width(),300);
fire('pointermove',{clientX:725});
assert.equal(width(),725);
assert.equal(values.size,0);
fire('pointerup');
assert.equal(bar.capture,null);
assert.equal(values.size,1);
classes.delete('learn-map');
splitter.refresh();
assert.equal(width(),300);
fire('keydown',{key:'ArrowRight'});
assert.equal(width(),316);
fire('keydown',{key:'ArrowLeft',shiftKey:true});
assert.equal(width(),260);
fire('keydown',{key:'End'});
assert.equal(width(),790);
fire('dblclick');
assert.equal(width(),300);
assert.equal(values.size,1);
classes.add('learn-map');
splitter.refresh();
assert.equal(width(),725);
room.clientWidth=920;
resize();
assert.equal(width(),510);
assert.equal(attrs['aria-valuenow'],510);
bar.offsetWidth=0;
resize();
assert.equal(aside.style.flexBasis,'');
room.clientWidth=1200;
bar.offsetWidth=12;
resize();
assert.equal(width(),725);
for(const cancel of ['pointercancel','lostpointercapture','Escape']){
  fire('pointerdown',{clientX:728});
  fire('pointermove',{clientX:502});
  assert.equal(width(),499);
  if(cancel==='Escape')assert(splitter.escape());else fire(cancel);
  assert.equal(width(),725);
  assert.equal(bar.capture,null);
}
splitter.destroy();
assert.equal(resize,null);
fire('keydown',{key:'Home'});
assert.equal(width(),725);
splitter=env.createLearningSplitter();
splitter.mount(room);
assert.equal(width(),725);
fire('keydown',{key:'Enter'});
assert.equal(width(),624);
assert.equal(values.size,0);
splitter.destroy();
delete env.localStorage;
splitter=env.createLearningSplitter();
splitter.mount(room);
fire('keydown',{key:'Home'});
splitter.destroy();
splitter.mount(room);
assert.equal(width(),300);
splitter.destroy();
console.log('PASS · pointer / keyboard / reset / separate widths / clamping / cancellation / storage unavailable');
