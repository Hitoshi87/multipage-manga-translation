const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('scripts/address_review.jsxinc','utf8');
const main=fs.readFileSync('Photoshop_Typeset.jsx','utf8');
new Function(main.replace(/^#.*$/gm,''));
// Execute button construction before the later controls initializer, as ExtendScript does.
// A push here would dereference an undefined (hoisted) controls variable at startup.
const startup=main.slice(main.indexOf('        var dialoguePolicyButton='),main.indexOf('        function dialogueSeriesName('));
function startupControl(){return {preferredSize:{},items:[],removeAll(){this.items=[];},add(type,label,text){if(type==='item'){const item={text:label,index:this.items.length};this.items.push(item);return item;}return startupControl();}};}
const startupContext={easyStyleRow:startupControl(),easyTab:startupControl(),dialogueLibrary:{profiles:[{name:'The Chef'}]}};
vm.createContext(startupContext);vm.runInContext('var controls;\n'+startup,startupContext);
assert.strictEqual(typeof startupContext.addressReviewButton.onClick,'function');
const seriesFunction=main.slice(main.indexOf('        function dialogueSeriesName('),main.indexOf('        dialoguePolicyButton.onClick='));
vm.runInContext(seriesFunction,startupContext);startupContext.dialogueChoice.selection={index:1};
assert.strictEqual(startupContext.dialogueSeriesName(),'The Chef','Explicit translation policy selection must take precedence over a differently named lettering style');
const controlsInit=main.slice(main.indexOf('        var controls = ['),main.indexOf('        var activeTaskDialog='));
assert(controlsInit.includes('addressReviewButton'),'Review button must join controls after array initialization');
const easyProfileCode=main.slice(main.indexOf('        function easyProfile('),main.indexOf('        // Resuming must keep'));
const profileContext={dialogueLoadError:'',dialogueSeriesName:()=> 'The Chef',dialogueLibrary:{},
    MTADialogue:{find:()=>({}),merge:prior=>({...prior})},easyHost:{text:'https://example.test/v1'},easyModelName:{text:'model'},EASY_KEY_ENV:'TEST_KEY',
    rpc:()=>({profiles:[],runs:[]})};
vm.createContext(profileContext);vm.runInContext(easyProfileCode,profileContext);
const fresh=profileContext.easyProfile('project.json',2);
assert.strictEqual(fresh.group_size,20);assert.strictEqual(fresh.max_input_chars,64000);assert.strictEqual(fresh.max_tokens,8192);
assert.strictEqual(fresh.context_segments,12);assert.strictEqual(fresh.vision_mode,'page');assert.strictEqual(fresh.retries,0);
const balanced=profileContext.easyProfile('project.json',1);
assert.strictEqual(balanced.vision_mode,'target_crop');
profileContext.rpc=()=>({profiles:[{values:{group_size:7,max_input_chars:24000,max_tokens:24576,context_segments:6,timeout:150,retries:1}}],runs:[{}]});
const existing=profileContext.easyProfile('old.json',0);
assert.strictEqual(existing.group_size,7);assert.strictEqual(existing.max_input_chars,24000);assert.strictEqual(existing.max_tokens,24576);
assert.strictEqual(existing.timeout,150);assert.strictEqual(existing.context_segments,6);assert.strictEqual(existing.retries,1);
profileContext.rpc=()=>({profiles:[{values:{provider_kind:'local_openai_compatible',base_url:'http://127.0.0.1:8080/v1',model:'local'}}],runs:[]});
const local=profileContext.easyProfile('local.json',1);
assert.strictEqual(local.model,'local');assert.strictEqual(local.base_url,'http://127.0.0.1:8080/v1');
assert.strictEqual(local.vision_mode,'off');
profileContext.rpc=()=>{throw new Error('profile unavailable');};
assert.throws(()=>profileContext.easyProfile('broken.json',0),/profile unavailable/);
function run(action){
    const controls=[],calls=[],alerts=[];
    let current={exists:false};
    const profile={base_url:'https://example.test/v1',model:'example',address_policy:'old',glossary:'names',general_prompt:'context'};
    function control(type,text){
        let selection=null;
        const c={type,text:typeof text==='string'?text:'',items:[],enabled:true,
            add(t,_,value){if(t==='item'){const item={text:_,index:this.items.length};this.items.push(item);return item;}return control(t,value);},
            removeAll(){this.items=[];selection=null;},update(){},center(){},show(){action({find,controls,calls,alerts,profile});}};
        Object.defineProperty(c,'selection',{get(){return selection;},set(v){selection=typeof v==='number'?this.items[v]:v;}});
        if(Array.isArray(text))text.forEach(x=>c.add('item',x));
        controls.push(c);return c;
    }
    function find(type,text){const c=controls.find(c=>c.type===type&&(text===undefined||c.text===text));assert(c,`${type}: ${text}`);return c;}
    function rpc(req){
        calls.push(req);
        if(req.operation==='translation_load')return {runs:[{id:'run',profile_revision:'rev'}],profiles:[{revision:'rev',values:profile}]};
        if(req.operation==='translation_address_prepare')current={exists:true,completed:0,total:1,usage:{},changes:[]};
        if(req.operation==='translation_address_step')current={...current,completed:1,usage:{total_tokens:12},changes:[{id:'id',page_id:'001.jpg',region_id:'B001',before:'Cũ',jp:'原文',vi:'Mới',confidence:'high',reason:'Quy tắc',decision:'pending'}]};
        if(req.operation==='translation_address_decide')current.changes[0].decision=req.decision;
        if(req.operation==='translation_address_export')return {project:'/new/project.json',mapping:'/new/mapping.json',changes:1,pages:1};
        return current;
    }
    const sandbox={Window:function(){return control('dialog','');},File:{openDialog(){return {fsName:'/project.json',name:'project.json'};}},alert:m=>alerts.push(m)};
    vm.createContext(sandbox);vm.runInContext(source,sandbox);
    sandbox.MTAAddressReview.open({rpc,rulesLibrary:[{name:'The Chef',address_policy:'A → B: tôi / ông',glossary:'Shinjuku',general_prompt:'chef'}]});
}
run(({calls})=>assert(!calls.some(r=>r.operation==='translation_address_step'),'Opening must not call paid API'));
run(({find,controls,calls,profile,alerts})=>{
    const choose=controls.find(c=>c.type==='dropdownlist'&&c.items.some(i=>i.text==='The Chef'));
    choose.selection=1;choose.onChange();
    find('button','1. Tạo lượt rà').onClick();
    const request=calls.find(r=>r.operation==='translation_address_prepare');
    assert.strictEqual(request.rules.address_policy,'A → B: tôi / ông');
    assert.strictEqual(request.profile.vision_mode,'off');
    assert.strictEqual(profile.vision_mode,undefined,'Frozen profile must not be mutated');
    assert(!calls.some(r=>r.operation==='translation_address_step'));
    find('button','2. Chạy / tiếp tục API').onClick();
    assert.strictEqual(calls.filter(r=>r.operation==='translation_address_step').length,1);
    find('button','2. Chạy / tiếp tục API').onClick();
    assert.strictEqual(calls.filter(r=>r.operation==='translation_address_step').length,1,'Completed audit must not pay twice');
    find('button','Chọn câu sửa').onClick();
    assert.strictEqual(calls.find(r=>r.operation==='translation_address_decide').decision,'accepted');
    find('button','3. Xuất bản sửa').onClick();
    assert(controls.some(c=>c.type==='edittext'&&c.text.includes('/new/project.json')));
    assert.deepStrictEqual(alerts,[]);
});
console.log('Address review UI: explicit API start, saved series rules, resume, decisions and export PASS');
