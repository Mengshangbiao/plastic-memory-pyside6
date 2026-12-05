const {test} = require('node:test');
const assert = require('node:assert/strict');
const {Story,action,target} = require('../plastic_memory/resources/web/core.js');
function fixture(random=()=>0) {
  return new Story({web:{id:'story',requirements:{one:[],locked:['one'],invalid:[null]}},nodes:[
    {id:'start',type:'开幕',label:'开幕'},
    {id:'scene',type:'事件',label:'事件',segments:[{bgm:'a.mp3'},{},{bgm:'none'},{}],event_props:{bgm:'fallback.mp3'}},
    ...['one','locked','invalid'].map((id,i)=>({id,type:'选项',label:String(i),btn_text:id})),
    {id:'random',type:'乱数选择',label:'random'},
    {id:'end',type:'结局',label:'end',segments:[{text:'ending'}]},
    {id:'other',type:'结局',label:'other',segments:[{text:'other'}]}
  ],edges:[{from:'start',to:'scene'},...['one','locked','invalid'].map(to=>({from:'scene',to})),{from:'one',to:'random'},{from:'random',to:'end'},{from:'random',to:'other'}]},random);
}
test('conditions require every previous choice and invalid aliases stay locked',()=>{
  const story=fixture(); assert.deepEqual(story.next('scene').choices,['one']);
  story.history.add('O:one'); assert.deepEqual(story.next('scene').choices,['one','locked']);
});
test('random nodes follow only linked story destinations',()=>{
  assert.equal(fixture(()=>0).resolve('one'),'end'); assert.equal(fixture(()=>.99999).resolve('random'),'other');
});
test('background music continues and explicit silence persists through following paragraphs',()=>{
  const story=fixture(); assert.equal(story.bgm('scene',1),'a.mp3'); assert.equal(story.bgm('scene',3),'none');
});
test('save validation rejects foreign games, deleted paragraphs and malformed history',()=>{
  const story=fixture(), valid={version:1,game:'story',node:'scene',seg_index:1,history:['O:one'],bgm:'a.mp3'};
  assert.deepEqual(story.validateSave(valid),valid);
  for (const changes of [{game:'foreign'},{seg_index:-1},{seg_index:99},{seg_index:'1'},{history:[{}]},{bgm:null},{node:'one'}]) assert.throws(()=>story.validateSave({...valid,...changes}));
  assert.equal(story.history.size,0);
});
test('legacy start buttons and explicit actions match the desktop rules',()=>{
  assert.equal(action({start_button:true}),'start'); assert.equal(action({start_button:true,action:'load'}),'load'); assert.equal(action({action:'unknown'}),'none');
});
test('a choice checkpoint in an empty event can be restored without accepting arbitrary invalid paragraphs',()=>{
  const story=fixture(); story.nodes.get('scene').segments=[];
  const save={version:1,game:'story',node:'scene',seg_index:0,at_choices:true,history:[],bgm:''};
  assert.deepEqual(story.validateSave(save),save);
  assert.throws(()=>story.validateSave({...save,seg_index:1}));
  assert.throws(()=>story.validateSave({...save,at_choices:false}));
});
test('relative loop motions start at the current transformed position',()=>{
  const from={x:100,y:200,w:300,h:400,rot:10,opacity:1};
  const to=target(from,{kind:'变化',loop:true,rel:{x:36,sh:1.035,rot:6}});
  assert.ok(Math.abs(to.h-414)<1e-9); assert.deepEqual({...to,h:414},{...from,x:136,h:414,rot:16});
  assert.deepEqual(target(from,{kind:'隐藏',to_op:.55}),{...from,opacity:.55});
});
test('all hidden choices fall back to the straight edge',()=>{
  const story=fixture(); story.data.web.requirements.one=[null];
  story.data.edges.push({from:'scene',to:'end'}); assert.deepEqual(story.next('scene'),{target:'end'});
});
