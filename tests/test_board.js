const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const board=vm.createContext({});
vm.runInContext(fs.readFileSync(__dirname+'/../desktop/board.js','utf8'),board);

const first={rev:'one', get archives(){throw Error('should not walk history');}};
const second={rev:'two'};
const current={F1:first,F2:second};
assert.equal(board.sameFeatures(current,{F1:{rev:'one'},F2:second}),true);
assert.equal(board.sameFeatures(current,{F1:first,F2:{rev:'new'}}),false);
assert.equal(board.sameFeatures(current,{F1:first}),false);
assert.equal(board.sameFeatures(current,{...current,F3:second}),false);
assert.equal(board.sameFeatures(current,{F2:second,F1:first}),false);
assert.equal(board.sameFeatures({F1:{}},{F1:{}}),false);
console.log('PASS · feature revisions / history / order / insert / remove');
