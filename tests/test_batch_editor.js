const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx=vm.createContext({});vm.runInContext(fs.readFileSync('scripts/repair.jsxinc','utf8'),ctx);
const api=ctx.MTARepair;
assert.strictEqual(api.nameRules(['A','B','C','D','E'].map(from=>({from,to:'X'}))).length,5);
assert.throws(()=>api.nameRules(Array(6).fill({from:'A',to:'B'})),/5/);
let dots=api.normalizeDots('Chờ...... Ừ… nhé…… 1.25. {{a......}} <a...>');
assert.strictEqual(dots.text,'Chờ... Ừ... nhé... 1.25. {{a......}} <a...>');assert.strictEqual(dots.count,3);
assert.strictEqual(api.normalizeDots(dots.text).count,0);
let options=api.batchOptions({layout:true,fontSizes:[{font:'FontA',size:22}],names:[],normalizeDots:true,overwrite:true,leading:1.15});
assert.strictEqual(options.overwrite,true);assert.strictEqual(options.fontSizes[0].size,22);
// Old settings acquire the rescue default without invalidating completed files.
assert.strictEqual(JSON.stringify(api.batchOptions({layout:true})),JSON.stringify(api.batchOptions(api.batchOptions({layout:true}))));
assert.strictEqual(api.batchOptions({layout:true}).repairFailures,true);
assert.strictEqual(api.batchOptions({layout:true,repairFailures:false}).repairFailures,false);
assert.throws(()=>api.batchOptions({fontSizes:[{font:'A',size:0}]}),/500/);
assert.throws(()=>api.batchOptions({fontSizes:[{font:'A',size:20},{font:'A',size:22}]}),/lặp/);
assert.throws(()=>api.batchOptions({leading:4}),/300/);
assert.throws(()=>api.batchOptions({layout:false}),/thao tác/);
new Function(fs.readFileSync('scripts/batch_editor.jsxinc','utf8'));
const main=fs.readFileSync('Photoshop_Typeset.jsx','utf8');new Function(main.replace(/^#.*$/gm,''));
assert(!main.includes('var renameNames='));assert(main.includes('MTABatchEditor.choose'));
// Replacement succeeds once; on a failed copy the original is restored.
vm.runInContext(`
var data={},failCopy=false,renames=0;
function File(path){this.fsName=path;this.name=path.split('/').pop();this.parent={fsName:path.substring(0,path.lastIndexOf('/'))};}
Object.defineProperty(File.prototype,'exists',{get:function(){return Object.prototype.hasOwnProperty.call(data,this.fsName);}});
File.prototype.rename=function(name){var dest=this.parent.fsName+'/'+name;if(!this.exists||data[dest])return false;data[dest]=data[this.fsName];delete data[this.fsName];this.fsName=dest;this.name=name;renames++;return true;};
File.prototype.copy=function(dest){if(failCopy)return false;data[dest]=data[this.fsName];return true;};
File.prototype.remove=function(){delete data[this.fsName];return true;};
var MTA={unique:function(){return 'unique';},validOutput:function(p){return !!data[p];}};
data['/original/page.pdf']='OLD';data['/stage/page.pdf']='NEW';
MTARepair.commitOverwrite(new File('/original/page.pdf'),new File('/stage/page.pdf'));
`,ctx);
assert.strictEqual(vm.runInContext("data['/original/page.pdf']",ctx),'NEW');
assert.strictEqual(vm.runInContext("Object.keys(data).some(k=>k.indexOf('rollback')>=0)",ctx),false);
vm.runInContext("data['/original/page.pdf']='OLD';failCopy=true;",ctx);
assert.throws(()=>vm.runInContext("MTARepair.commitOverwrite(new File('/original/page.pdf'),new File('/stage/page.pdf'));",ctx),/ghi được/);
assert.strictEqual(vm.runInContext("data['/original/page.pdf']",ctx),'OLD');
console.log('Batch edit: five names, literal ellipses, per-font sizes, validation, overwrite and rollback PASS');
const ui=vm.createContext({});let controls=[],saved,modal=0,scopeIndex=0;
function control(type,text){let selected=null;const c={type,text:typeof text==='string'?text:'',preferredSize:{},items:[],
 add(t,label,value){if(t==='item'){const item={text:label,index:this.items.length};this.items.push(item);return item;}return control(t,value);},removeAll(){this.items=[];},
 close(code){modal=code;},show(){
  const find=(t,label)=>controls.find(x=>x.type===t&&x.text===label);
  const edit=controls.filter(x=>x.type==='edittext');edit[0].text='110';edit[1].text='22';
  find('button','Thêm / cập nhật font').onClick();edit[2].text='Old';edit[3].text='New';
  const overwrite=controls.find(x=>x.type==='checkbox'&&x.text.startsWith('Ghi đè'));
  assert.strictEqual(overwrite.value,false,'Overwrite must never be silently restored from saved settings');overwrite.value=true;
  const scope=controls.find(x=>x.type==='dropdownlist'&&x.items.some(item=>item.text==='Theo số trang'));
  assert.strictEqual(scope.selection.index,0);
  scope.selection=scopeIndex;scope.onChange();
  const range=edit.find(x=>x.helpTip&&x.helpTip.startsWith('Nhập số trang'));
  assert.strictEqual(range.enabled,scopeIndex===2);
  range.text='152, 155-160';
  find('button',scopeIndex===1?'Chọn file và chạy':'Chọn thư mục và chạy').onClick();return modal;
 }};Object.defineProperty(c,'selection',{get(){return selected;},set(v){selected=typeof v==='number'?this.items[v]:v;}});
 if(Array.isArray(text))text.forEach(x=>c.add('item',x));controls.push(c);return c;}
Object.assign(ui,{Window:function(){return control('dialog','');},File:function(path){this.fsName=path;this.exists=false;this.parent={fsName:'/settings'};},
 Folder:{userData:{fsName:'/user'}},MJSON:JSON,MTA:{mkdir(){},writeCheckpoint(file,value){saved=JSON.parse(value);}},alert(message){throw Error(message);}});
vm.runInContext(fs.readFileSync('scripts/repair.jsxinc','utf8'),ui);vm.runInContext(fs.readFileSync('scripts/batch_editor.jsxinc','utf8'),ui);
const chosen=ui.MTABatchEditor.choose({fontNames:['Font A'],fontIds:['FontA']});
assert.strictEqual(chosen.names[0].from,'Old');assert.strictEqual(chosen.names[0].to,'New');assert.strictEqual(chosen.fontSizes[0].size,22);
assert.strictEqual(chosen.leading,1.1);assert.strictEqual(chosen.overwrite,true);assert.strictEqual(saved.overwrite,false);
assert.strictEqual(chosen.pageRanges,null);assert.strictEqual(chosen.pickFiles,false);
for(scopeIndex of [1,2]){
 controls=[];modal=0;
 const scoped=ui.MTABatchEditor.choose({fontNames:['Font A'],fontIds:['FontA']});
 assert.strictEqual(scoped.pickFiles,scopeIndex===1);
 assert.strictEqual(JSON.stringify(scoped.pageRanges),scopeIndex===2?'[[152,152],[155,160]]':'null');
 assert(!('pickFiles' in saved));assert(!('pageRanges' in saved));
}
console.log('Unified batch dialog: names, fonts, leading and explicit non-persistent overwrite selection PASS');
