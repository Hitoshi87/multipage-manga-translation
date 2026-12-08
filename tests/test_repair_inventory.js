const assert=require('assert'),fs=require('fs'),vm=require('vm');
const ctx=vm.createContext({});
vm.runInContext(`
var files={},folders={};
function File(path){this.fsName=path;this.name=path.split('/').pop();this.modified=new Date(1);this.exists=!!files[path];this.parent={fsName:path.substring(0,path.lastIndexOf('/'))};}
function folder(path){var f={fsName:path,parent:null,getFiles:function(pattern){var found=[];for(var p in files){var file=new File(p);if(file.parent.fsName!==path)continue;if(typeof pattern==='function'?pattern(file):(pattern==='draft_*.json'?/^draft_.*\\.json$/.test(file.name):/^batch_.*\\.json$/.test(file.name)))found.push(file);}return found;}};folders[path]=f;return f;}
var MTA={read:function(file){return files[file.fsName];}},MJSON=JSON;
`,ctx);
vm.runInContext(fs.readFileSync('scripts/repair.jsxinc','utf8'),ctx);
function run(source){return vm.runInContext(source,ctx);}
run(`files['/Final/batch_1.json']=JSON.stringify([{psd:'/old/location/005_typeset.psd',manifest:'/work/005/manifest.json'},{psd:null,status:'skipped_no_translation'}]);files['/Final/005_typeset.psd']='PSD';files['/Final/unrelated.psd']='PSD';var legacy=MTARepair.inventory(folder('/Final'));`);
assert.strictEqual(run('legacy.length'),1);
assert.strictEqual(run('legacy[0].page.manifest'),'/work/005/manifest.json');
run(`files['/New/draft_1.json']=JSON.stringify({pages:[{files:{pdf:'/New/001.pdf'},manifest:'/work/new/manifest.json'}]});files['/New/001.pdf']='PDF';var current=MTARepair.inventory(folder('/New'));`);
assert.strictEqual(run('current.length'),1);
assert.strictEqual(run('current[0].page.manifest'),'/work/new/manifest.json');
assert.throws(()=>run(`MTARepair.inventory(folder('/Empty'))`),/draft_.*batch_/);
run(`files['/Invalid/batch_bad.json']='{}';`);
assert.throws(()=>run(`MTARepair.inventory(folder('/Invalid'))`),/Checkpoint/);
run(`
var scopedFolder=folder('/Scoped');
var filenames=['0152_typeset.pdf','0152_typeset.psd','page_153.pdf','trang-160.psd','193.pdf','cover.psd'];
var entries=[];
for(var j=0;j<filenames.length;j++){
    var path='/Scoped/'+filenames[j];
    files[path]='FILE';
    entries.push({psd:/psd$/.test(path)?path:null,pdf:/pdf$/.test(path)?path:null,manifest:'/work/'+j+'/manifest.json'});
}
files['/Scoped/draft_1.json']=JSON.stringify({pages:entries});
var items=MTARepair.inventory(scopedFolder);
function names(scope){return MTARepair.selectBatchItems(items,scopedFolder,scope).map(function(item){return item.file.name;}).join(',');}
`);
assert.strictEqual(run("names({pageRanges:MTARepair.parsePageRanges('193, 152–153, 160, 153')})"),
 '0152_typeset.pdf,0152_typeset.psd,193.pdf,page_153.pdf,trang-160.psd');
assert.strictEqual(run("names({files:[new File('/Scoped/cover.psd'),new File('/Scoped/0152_typeset.psd'),new File('/Scoped/0152_typeset.psd')]})"),
 '0152_typeset.psd,cover.psd');
assert.strictEqual(run('names({})').split(',').length,6);
assert.throws(()=>run("names({pageRanges:MTARepair.parsePageRanges('152-160')})"),/trang 154/);
assert.throws(()=>run("names({pageRanges:MTARepair.parsePageRanges('152-9007199254740991')})"),/trang 154/);
assert.throws(()=>run("MTARepair.parsePageRanges('193-152')"),/không hợp lệ/);
assert.throws(()=>run("MTARepair.parsePageRanges('152,')"),/ví dụ/);
assert.throws(()=>run("names({files:[new File('/Other/193.pdf')]})"),/cùng một thư mục/);
assert.throws(()=>run("names({files:[new File('/Scoped/untracked.pdf')]})"),/không khớp checkpoint/);
assert.throws(()=>run("names({files:[new File('/Scoped/image.png')]})"),/phải là PDF hoặc PSD/);
run(`
var opened=[],unit={as:function(){return 100;}};
var app={documents:[],preferences:{},open:function(file){
    opened.push(file.name);
    return {width:unit,height:unit,layers:[],close:function(){}};
}};
var DialogModes={NO:0},Units={PIXELS:0},SaveOptions={DONOTSAVECHANGES:0};
File.prototype.copy=function(path){files[path]=files[this.fsName];return true;};
MTA.mkdir=folder;
MTA.validOutput=function(path){return !!files[path];};
MTA.writeCheckpoint=function(file,content){files[file.fsName]=content;};
for(var i=0;i<entries.length;i++)files[entries[i].manifest]=JSON.stringify({width:100,height:100,regions:[]});
function editPage(leading,range){
    return MTARepair.runFolder(scopedFolder,null,{combined:true,layout:true,leading:leading},{pageRanges:MTARepair.parsePageRanges(range)});
}
var first=editPage(1.2,'153');
var second=editPage(1.3,'160');
var resumed=editPage(1.2,'153');
`);
assert.strictEqual(run('opened.join(",")'),'page_153.pdf,trang-160.psd');
assert.strictEqual(run('first.total'),1);
assert.strictEqual(run('second.log.pages.length'),2);
assert.strictEqual(run('second.pages.length'),1);
assert.strictEqual(run('resumed.pages[0].output'),'/Scoped/SUA_HANG_LOAT/page_153.pdf');
assert.strictEqual(run('resumed.log.pages.length'),2);
console.log('Repair inventory supports legacy batch and current draft checkpoints');
