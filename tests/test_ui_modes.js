const fs=require('fs'), vm=require('vm'), assert=require('assert');
const source=fs.readFileSync('Photoshop_Typeset.jsx','utf8');
const core=fs.readFileSync('scripts/core.jsxinc','utf8');
{
  const memory=fs.readFileSync('scripts/series_memory.jsxinc','utf8');
  const ctx={};
  vm.runInNewContext(memory,ctx);
  assert.strictEqual(typeof ctx.MTAMemory.open,'function');
  for(const part of ["invoke('learning_preview'", "invoke('learning_propose'", "add.enabled=p.status==='new'",
                     "invoke('visual_prescan'", "invoke('visual_reference'", "accept.enabled=r.verified",
                     'req.visual_revision=row.visual_revision','ScriptUI.newImage(new File(batch.preview))'])
    assert(memory.includes(part),part);
}
{
  const api={};
  vm.runInNewContext(source.slice(source.indexOf('function formatSceneContext('),source.indexOf('function showContext(semantic)')),api);
  const group={targets:[{id:'s',page_id:'page',region_id:'B001'}]};
  const draft={status:'completed',facts:{},roles:{s:{speaker:'ren',addressee:'mio'}}};
  const review={...draft,meaning_checks:[{id:'s',check:'Check time'}],review_focus:['Check the addressee'],
      omitted:[{item:'old',target_ids:['s'],reason:'context_trimmed'}]};
  const text=api.formatApiContext({draft,review_requests:[review],local_name_checks:[
      {target_ids:['s'],object:'蓮',value:'Ren'}]},group);
  for(const line of ['page/B001 · ren → mio','Check time','Check the addressee','Rút gọn ngữ cảnh','蓮 → Ren'])assert(text.includes(line));
  assert(api.formatApiContext({draft:{status:'reused',facts:{}},review_requests:[]},group).includes('reused'));
  const scene={available:2,kept:1,aligned:1,turns:[
    {page:'001',region:'B001',reason:'question',kept:true,aligned:true},
    {page:'001',region:'B002',reason:'recent',kept:false,budget_cut:true}]};
  const inspected=api.formatApiContext({draft:{...draft,scene_context:scene},review_requests:[]},group);
  for(const line of ['giữ 1/2 câu','Giữ 001 · B001 · Câu hỏi · Nhật + Việt','Bỏ 001 · B002 · Vượt giới hạn'])assert(inspected.includes(line));
  assert(source.includes('if(sceneContext.value)value.scene_context=true;'));
}
{
  let choice=2;
  const calls=[];
  const picker={Window:function(){this.add=()=>({});this.show=()=>choice;},
    File:{openDialog(){calls.push('open');return {name:'project.json',exists:true};},
          saveDialog(){calls.push('save');return {name:'project.json',exists:true};}}};
  vm.createContext(picker);
  vm.runInContext(source.slice(source.indexOf('        function selectTranslationProject('),source.indexOf('        var translationSetup = ')),picker);
  assert.strictEqual(picker.selectTranslationProject(),null,'Escape in ScriptUI returns 2 and must not open a Save dialog');
  assert.deepStrictEqual(calls,[]);
  choice=1;
  assert.strictEqual(picker.selectTranslationProject().name,'project.json');
  choice=3;
  assert.throws(()=>picker.selectTranslationProject(),/đã tồn tại/);
  assert.deepStrictEqual(calls,['open','save']);
}
function useVolumeSources(context){
  const mock=context.MTA;
  vm.runInContext(core,context);
  mock.volumeSourceFiles=context.MTA.volumeSourceFiles;
  context.MTA=mock;
}
const names=/var controls = \[([\s\S]*?)\];/.exec(source)[1].split(',').map(s=>s.trim());
const ctx={console,busy:false,cancelled:false,state:{},docs:[{}],pendingPages:[],uiFeatures:{},
    engineNote:{},advancedNote:{},close:{},win:{update(){}},alert(s){throw Error(s);}};
for(const name of names)ctx[name]={value:false,enabled:true,selection:{index:0},text:''};
ctx.controls=names.map(n=>ctx[n]);
ctx.engines=[{id:'baseline',version:'baseline-1',ready:true},{id:'1107',version:'1107-shadow-0.2',ready:true}];
for(const key of ['mask_ctd','mask_mask','inpaint_lama','inpaint_white','head_guard','scan_ai','koharu','magi'])ctx.uiFeatures[key]={ready:true};
vm.createContext(ctx);vm.runInContext(fs.readFileSync('scripts/core.jsxinc','utf8'),ctx);
vm.runInContext(/function inpaintMethod\(\) \{[^\n]+\}/.exec(source)[0],ctx);
vm.runInContext(source.slice(source.indexOf('        function currentEngineId('),source.indexOf('        function selectedEngine(')),ctx);
vm.runInContext(source.slice(source.indexOf('        function run(fn)'),source.indexOf('        function rpc(')),ctx);
vm.runInContext(source.slice(source.indexOf('        engineChoice.onChange='),source.indexOf('        function selectedDoc(')),ctx);
ctx.aiDetector.value=true;
vm.runInContext('syncInputs()',ctx);
assert(ctx.modelBatch.enabled && ctx.testModel.enabled && ctx.protectFaces.enabled);
ctx.modelBatch.value=true;
ctx.engineChoice.selection.index=1;ctx.engineChoice.onChange();
assert.strictEqual(ctx.modelBatch.value,false);
for(const name of ['maskChoice','useLama','modelBatch','protectFaces','testModel'])assert.strictEqual(ctx[name].enabled,false,name);
assert(ctx.previewEngine.enabled && ctx.clean.enabled);
{
  let ready=true;
  const choice={removeAll(){},add(){},selection:null};
  const startup={rpc:()=>({engines:[{id:'baseline',label:'Baseline',version:'1',ready:true}],default:'baseline',ui_features:{magi:{ready},scan_ai:{ready:true}}}),
    featureReady(name){return !!(startup.uiFeatures[name]&&startup.uiFeatures[name].ready);},
    engines:[],uiFeatures:{},aiDetector:{value:true},magiOrder:{value:false},engineChoice:choice,status:{}};
  vm.createContext(startup);
  vm.runInContext(source.slice(source.indexOf('        function loadEngines()'),source.indexOf('        engineChoice.onChange=')),startup);
  startup.loadEngines();assert.strictEqual(startup.magiOrder.value,true,'installed MAGI is selected at startup');
  ready=false;startup.loadEngines();assert.strictEqual(startup.magiOrder.value,false,'missing MAGI falls back to OpenCV');
}
ctx.run(()=>{});
for(const name of ['modelBatch','protectFaces','testModel'])assert.strictEqual(ctx[name].enabled,false,'run finally re-enabled '+name);
ctx.batchCleanOnly.value=true;ctx.batchCleanOnly.onClick();
for(const name of ['translation','font','typeset','alreadyClean','skipMismatch'])assert.strictEqual(ctx[name].enabled,false,name);
assert(ctx.clean.enabled && ctx.reviewAll.enabled);
ctx.batchCleanOnly.value=false;ctx.alreadyClean.value=true;ctx.alreadyClean.onClick();
assert(!ctx.clean.enabled && !ctx.previewEngine.enabled && !ctx.batchCleanOnly.enabled && ctx.typeset.enabled);
ctx.alreadyClean.value=false;ctx.reviewAll.value=true;ctx.reviewAll.onClick();assert(!ctx.skipMismatch.enabled);
ctx.aiDetector.value=false;ctx.syncInputs();assert(!ctx.detailChoice.enabled);
ctx.pendingPages=[{}];ctx.syncInputs();assert(ctx.pendingButton.enabled);
// Execute the actual primary preview handler; no legacy experiment request.
const requests=[];let shown;
ctx.ensureState=()=>({engine:ctx.engines[1],manifestPath:'page/manifest.json',data:{regions:[{id:'B001'},{id:'B002'}]},mapping:[{id:'B001',clean:false,force:true},{id:'B002',clean:true,force:true}]});
ctx.selectedEngine=()=>ctx.engines[1];ctx.tick=()=>true;
ctx.rpc=q=>{requests.push(JSON.parse(JSON.stringify(q)));return {engine_id:'1107',version:'1107-shadow-0.2',review_ids:['B002'],skipped:['B002']};};
ctx.showEnginePreview=r=>{shown=r;};
vm.runInContext(source.slice(source.indexOf('        previewEngine.onClick='),source.indexOf('        MTARedrawTools.install(')),ctx);
ctx.previewEngine.onClick();
assert.strictEqual(requests.length,1);assert.strictEqual(requests[0].operation,'run_engine');
assert.strictEqual(requests[0].engine_id,'1107');assert.strictEqual(requests[0].engine_version,'1107-shadow-0.2');
assert.strictEqual(requests[0].mapping[0].clean,false);assert.strictEqual(requests[0].mapping[1].clean,true);
assert(requests[0].mapping.every(m=>!m.force));assert(shown);
// No two overlapping review checkboxes remain.
assert(!source.includes('batchForce'));assert.strictEqual((source.match(/addTab\('/g)||[]).length,5);
for(const title of ['Tự động (khuyên dùng)','1. Nguồn & nhận diện','2. Engine clean','3. Typeset & xuất','4. Thử nghiệm nâng cao'])assert(source.includes(title));
assert(source.indexOf("addTab('Tự động")<source.indexOf("addTab('1. Nguồn"),'the automatic tab must come first');
assert(source.includes('tabs.selection=easyTab'));
// Host, model name and API key are three separate editable fields; the key is masked and never remembered on screen.
for(const label of ['Host (địa chỉ API):','Tên model:','API key:'])assert(source.includes(label),label);
assert(source.includes("easyKey=easyKeyRow.add('edittext',undefined,'',{noecho:true})"));
assert(source.includes('p.base_url=easyHost.text;p.model=easyModelName.text;'));
assert(!source.includes('easyKeyButton'),'the key dialog button was replaced by the key field');
assert(source.includes("easyKey.text='';"),'the key is cleared from the field once saved');
// The main output is one layered Adobe Photoshop PDF per page; PSD is optional and off by default.
assert(source.includes('savePdf.value=true;pdfLayers.value=(easyPdfKind.selection?easyPdfKind.selection.index:0)===0;savePsd.value=easyKeepPsd.value===true;'),'layered PDF is the default kind; PSD is optional');
assert(source.includes('easyKeepPsd.value=false'));
assert(source.includes("chooseFontById(font,'Pangolin-Regular')"),'automatic tab picks an installed comic font');
// Line spacing is Auto by default; the number is used only when Auto is unticked.
assert(source.includes("leadingAuto.value = true"));
assert(source.includes('autoLeading: leadingAuto.value === true, leading: leadingAuto.value === true ? 1.30 : Number(leading.text)'));
console.log('Four-tab UI: engine locks, busy restore, clean/typeset modes, dependencies, one review toggle and real preview dispatch PASS');

// rpc() returns response.result as is. Operations returning a plain dict have no `.data`; reading it gives undefined
// ("undefined is not an object"). Only envelope operations (service.* results) may be followed by `.data`.
{
  const plainOps=['translation_key_status','translation_preflight_pick','translation_preflight_decide','translation_autopilot',
    'translation_auto_shorten','translation_auto_exclude','translation_estimate','translation_report','review_queue','review_mark','translation_env_check'];
  for(const op of plainOps){
    const uses=source.match(new RegExp("operation:'"+op+"'[^;]*?\\)\\s*\\.data","g"))||[];
    assert.strictEqual(uses.length,0,op+' returns a plain dict; do not read .data');
  }
  console.log('rpc result shape contract PASS');
}

// Fail fast and be explicit: the environment is checked before the run, the plan names the engine and models,
// and the engine and the output folder are choices the user can see.
{
  assert(source.includes("operation:'translation_env_check'"));
  assert(source.indexOf('var chk=easyEnvCheck();')<source.indexOf('var inputFiles=easyFiles()'),'environment is checked before any work');
  for(const label of ['Engine xoá chữ:','Kiểm tra môi trường','Đổi thư mục lưu kết quả','Sẽ chạy:'])assert(source.includes(label),label);
  assert(source.includes("var out=MTA.mkdir(easyOutFolder(sourceKey).fsName)"));
  assert(source.includes('easyEngineChoice.selection?easyEngineChoice.selection.index:0'));
  console.log('Automatic tab environment, engine and output folder PASS');
}

// One click, one run; PDF size choices are visible; lettering uses the refined balloon when present.
{
  assert.strictEqual(ctx.MTA.automaticClickAllowed(false,true,1000,false,1200),true,'start after sample is a distinct user action');
  assert.strictEqual(ctx.MTA.automaticClickAllowed(false,true,1000,true,1200),false,'duplicate sample click is suppressed');
  assert.strictEqual(ctx.MTA.automaticClickAllowed(true,true,1000,false,3000),false,'no overlapping runs');
  assert.strictEqual(ctx.MTA.automaticClickAllowed(false,true,1000,true,2600),true,'later retry is allowed');
  assert(source.includes('inputFolder=f;sourceInfo.text=f.fsName'), 'automatic folder also feeds the chapter button');
  assert(source.includes('syncEasyFolder(selected)'), 'the chapter folder also updates the automatic tab');
  const chosen={fsName:'/manga/new',name:'new'};
  const folderCtx={easyChoose:{},easyPickPages:{},sourceInfo:{},Folder:{selectDialog:()=>chosen},syncEasyFolder:f=>{folderCtx.easyFolder=f;}};
  vm.createContext(folderCtx);
  vm.runInContext(source.slice(source.indexOf('        easyChoose.onClick='),source.indexOf('        easyReport.onClick=')),folderCtx);
  folderCtx.easyChoose.onClick();
  assert.strictEqual(folderCtx.inputFolder,chosen,'selecting automatic input updates the folder consumed by chapter');
  assert.strictEqual(folderCtx.easyFolder,chosen);
  const file=(name,size,modified)=>({fsName:name,length:size,modified:new Date(modified)});
  const inputs=[file('/a/001.png',100,1000),file('/a/002.png',200,2000)];
  const key=ctx.MTA.sourceProjectKey('/a',inputs);
  assert.strictEqual(key,ctx.MTA.sourceProjectKey('/a',inputs.slice().reverse()),'input order does not change project identity');
  assert.notStrictEqual(key,ctx.MTA.sourceProjectKey('/b',inputs),'different input folder uses a separate project');
  assert.notStrictEqual(key,ctx.MTA.sourceProjectKey('/a',[inputs[0],file('/a/002.png',201,2000)]),'changed inputs use a separate project');
  assert.notStrictEqual(key,ctx.MTA.sourceProjectKey('/a',[inputs[0],file('/a/002.png',200,3000)]),'modified files use a separate project');
  assert(source.includes("'/project_'+sourceKey+'.json'"),'full volume is scoped to its source files');
  assert(!source.includes('if(pf.exists)pf.remove()'),'sample runs do not erase existing projects');
  assert(source.includes('openReview(projectFile.fsName,out)'),'review opens the current input project');
  {
    let action='apply',dialog,list,buttons;
    function Window(){
      buttons={};
      dialog={add(type,_,label,options){
        if(type==='listbox'){
          assert.strictEqual(options.multiselect,true);
          list={items:[],preferredSize:[],add(_,text){const item={text,index:this.items.length};this.items.push(item);return item;}};
          return list;
        }
        if(type==='group')return {add(_,unused,text){return buttons[text]={};}};
        return {text:label};
      },close(code){this.code=code;},show(){
        assert.deepStrictEqual(Array.from(list.selection,item=>item.text),['153.png']);
        if(action==='apply'){
          list.selection=[list.items[0],list.items[2]];list.onChange();
          buttons['Dùng trang đã chọn'].onClick();
        }
        if(action==='all')buttons['Dùng cả thư mục'].onClick();
        return this.code||0;
      }};
      return dialog;
    }
    const picker=vm.createContext({Window});
    vm.runInContext(source.slice(source.indexOf('        function chooseEasyPages('),source.indexOf('        easyChoose.onClick=')),picker);
    const files=['152.png','153.png','160.psd'].map(name=>({name}));
    assert.deepStrictEqual(Array.from(picker.chooseEasyPages(files,['153.png']).names),['152.png','160.psd']);
    action='all';assert.strictEqual(picker.chooseEasyPages(files,['153.png']).names,null);
    action='cancel';assert.strictEqual(picker.chooseEasyPages(files,['153.png']),null);
  }
  {
    const calls=[],folder={fsName:'/output'}, directCtx={
      run:fn=>fn(),easyFolder:{fsName:'/input'},easyPageNames:['1.png'],easySaveApi(){calls.push('save-api');},
      easyEnvCheck(){throw Error('direct run must not execute preflight environment check');},
      easyFiles:()=>[{fsName:'/input/1.png',length:10}],MTA:{sourceProjectKey:()=> 'key',mkdir:()=>folder},
      aiDetector:{value:true},lang:{find:()=>({text:'jpn_vert'})},rtl:{},savePdf:{},pdfLayers:{},savePsd:{},colorMode:{},
      easyPdfKind:{selection:{index:0}},easyKeepPsd:{value:false},easyColor:{selection:{index:0}},fontSettingsFile:{exists:true},
      easyOutFolder:()=>folder,outInfo:{},easyMode:{selection:{index:0}},easyEngine:()=>({id:'baseline'}),
      easyProfile:()=>({}),easyName:{text:'test'},easySay(){},easyReport:{},lastReportHtml:null,alert(){},MJSON:JSON,
      File:function(p){this.fsName=p;},
      rpc(){throw Error('direct run must not call preflight RPC');},
      runStreamingVolume(cfg){calls.push('volume');assert.strictEqual(cfg.folder.fsName,'/input');assert.deepStrictEqual(cfg.pageNames,['1.png']);return {summary:{pages:1,ok:1,look:0,fix:0}};}
    };
    vm.createContext(directCtx);
    vm.runInContext(source.slice(source.indexOf('        function easyRunBody('),source.indexOf('        easyReview.onClick=')),directCtx);
    directCtx.easyRunBody('direct');
    assert.deepStrictEqual(calls,['save-api','volume'],'direct action runs the volume once without a trial');
    directCtx.easyEnvCheck=()=>({bad:[]});
    directCtx.easyProfile=()=>({provider_kind:'local_openai_compatible',series_memory:{binding:'series.json'}});
    directCtx.MTA.unique=()=>1;
    directCtx.rpc=req=>{
      if(req.operation==='translation_preflight_pick'){assert.strictEqual(req.count,1);return {indices:[0]};}
      return {action:'go',message:'OK'};
    };
    directCtx.runVolume=cfg=>{
      assert.deepStrictEqual(cfg.pageNames,['1.png']);assert.deepStrictEqual(cfg.indices,[0]);
      assert.strictEqual(cfg.profile.provider_kind,'local_openai_compatible');
      assert.strictEqual(cfg.profile.series_memory,undefined);
      calls.push('trial');return {log:[{}]};
    };
    calls.length=0;
    directCtx.easyRunBody('sample');
    assert.deepStrictEqual(calls,['save-api','trial'],'sample-only does not start the selected run');
  }
  {
    const refreshCtx={};vm.createContext(refreshCtx);
    vm.runInContext(source.slice(source.indexOf('        function canRefreshPageLayout('),source.indexOf('        function runVolume(')),refreshCtx);
    const page={page_id:'p',segments:[{id:'s',source_status:'unreviewed'}]};
    assert(refreshCtx.canRefreshPageLayout({runs:[]},page,'opencv','magi'),'untranslated scan may be refreshed');
    assert(!refreshCtx.canRefreshPageLayout({runs:[]},page,'magi','magi'));
    assert(!refreshCtx.canRefreshPageLayout({runs:[{groups:[{targets:[{id:'s'}],context:[]}]}]},page,'opencv','magi'),'referenced scan is immutable');
    assert(!refreshCtx.canRefreshPageLayout({runs:[]},{page_id:'p',segments:[{id:'s',source_status:'user_corrected'}]},'opencv','magi'),'manual OCR is never discarded');
    assert(!refreshCtx.canRefreshPageLayout({runs:[{groups:[],blocked_ids:['s']}]},page,'opencv','magi'),'blocked source is immutable');
  }
  {
    const files=['1.png','2.png'].map(name=>({name})),written={},calls=[];let pages=[],failNumeric=false,staleWorker=false;
    function File(path){this.fsName=path;this.name=path.split('/').pop();this.parent={fsName:'/tmp'};this.exists=true;}
    files.forEach(f=>Object.setPrototypeOf(f,File.prototype));
    const volumeCtx={File,MJSON:JSON,cancelled:false,volumeProgress:'',activeWorkerScope:null,inputFolder:null,outputFolder:{fsName:'/out'},
      lang:{selection:{text:'jpn_vert'}},savePsd:{value:false},savePdf:{value:true},docs:[],root:{fsName:'/tmp'},
      magiOrder:{value:true},koharuOrder:{value:false},
      selectedEngine:()=>({id:'baseline'}),tick:()=>true,
      app:{open:f=>({name:f.name,width:{as:()=>10},height:{as:()=>10},close(){}})},SaveOptions:{DONOTSAVECHANGES:0},
      MTA:{sourceNameAllowed:()=>true,mkdir:()=>({fsName:'/tmp'}),unique:()=>1,snapshot:()=>({fsName:'/tmp/snapshot.png'}),read:()=>JSON.stringify({regions:[],layout_model:'opencv'}),write:(f,s)=>{written[f.fsName]=JSON.parse(s);},writeCheckpoint:(f,s)=>{written[f.fsName]=JSON.parse(s);},validateManifest(){}},
      detect(doc, reuseOcrEvidence){assert.strictEqual(reuseOcrEvidence,true);if(doc.name==='1.png')throw Error('Không đọc được trang');return {manifestPath:'/tmp/manifest.json'};},
      build(s){s.cleanResult={skipped:[],applied:[]};s.savedFiles={pdf:'/out/2.pdf'};},
      rpc(req){
        assert.strictEqual(volumeCtx.activeWorkerScope,'/out/project.json','scan and translation RPCs share the project worker scope');
        calls.push(req.operation);
        if(req.operation==='translation_load')return {pages,runs:[{id:'run1',groups:[],blocked_ids:[]}]};
        if(req.operation==='translation_autopilot')return {run_id:'run1',done:true,parked:[]};
        if(req.operation==='translation_visual_ocr_page'){
          if(staleWorker){const error=Error('worker không có tín hiệu');error.workerUnresponsive=true;throw error;}
          if(failNumeric)throw Error('vision unavailable');return {data:{done:true}};
        }
        if(req.operation==='translation_auto_shorten')return {done:true,shortened:[]};
        if(req.operation==='translation_draft_mapping')return {data:{pages:[{page_id:'2.png',manifest:'/tmp/manifest.json',mapping:[],review:[],required_count:0}]}};
        if(req.operation==='translation_report')return {summary:{ok:1,look:0,fix:1,pages:2}};
        return {};
      }};
    vm.createContext(volumeCtx);
    useVolumeSources(volumeCtx);
    vm.runInContext(source.slice(source.indexOf('        function canRefreshPageLayout('),source.indexOf('        // Bounded, chronological batches')),volumeCtx);
    const result=volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false});
    assert.deepStrictEqual(Array.from(result.log,x=>x.status),['failed','draft'],'scan failure does not prevent another page from exporting');
    assert.match(result.log[0].error,/Không đọc được trang/);
    assert.strictEqual(written['/out/draft_run1.json'].pages.length,2,'failure and exported page are checkpointed');
    assert.strictEqual(volumeCtx.activeWorkerScope,null,'worker scope is restored after the run');
    pages=[{page_id:'2.png',ordinal:2,manifest:'/tmp/old.json',segments:[{id:'s',source_status:'unreviewed'}]}];calls.length=0;
    volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false});
    assert(calls.includes('translation_verify_page')&&calls.includes('translation_index'),'unreferenced old OpenCV scan is refreshed to MAGI');
    pages=[];calls.length=0;failNumeric=true;
    const degraded=volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{vision_mode:'target_crop'},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false});
    assert(calls.includes('translation_visual_ocr_page'));
    assert(degraded.failed.some(f=>f.stage==='visual_ocr'),'vision OCR failure is reported');
    assert(degraded.log.some(p=>p.status==='draft'),'vision OCR failure does not block ordinary translation and export');
    calls.length=0;staleWorker=true;
    assert.throws(()=>volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{vision_mode:'target_crop'},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false}),/worker không có tín hiệu/);
    assert.strictEqual(volumeCtx.activeWorkerScope,null,'worker scope is restored after an error');
    assert(!calls.includes('translation_autopilot'),'do not start a second worker while the timed-out one may still be alive');
    volumeCtx.detect=()=>({manifestPath:'/tmp/manifest.json'});
    const originalBuild=volumeCtx.build;
    volumeCtx.build=()=>{throw Error('must not export missing translations');};
    volumeCtx.rpc=req=>{
      if(req.operation==='translation_load')return {pages:[],runs:[{id:'run1',groups:[{id:'g',status:'failed'}],blocked_ids:[]}]};
      if(req.operation==='translation_autopilot')return {run_id:'run1',done:false,aborted:true,abort_reason:'API HTTP 401',parked:[]};
      if(req.operation==='translation_auto_shorten' || req.operation==='translation_draft_mapping')throw Error('must not proceed after authentication failure');
      return {};
    };
    const authFailure=volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false});
    assert.strictEqual(authFailure.aborted,true);
    assert.strictEqual(authFailure.abortReason,'API HTTP 401');
    assert.strictEqual(written['/out/draft_run1.json'].remaining_groups[0],'g','failed group remains in checkpoint for resume');
    volumeCtx.build=originalBuild;
    volumeCtx.rpc=req=>{
      if(req.operation==='translation_load')return {pages:[],runs:[{id:'run1',groups:[],blocked_ids:[]}]};
      if(req.operation==='translation_autopilot')return {run_id:'run1',done:true,parked:[]};
      if(req.operation==='translation_auto_shorten')return {done:true,shortened:[]};
      if(req.operation==='translation_draft_mapping')return {data:{pages:[{page_id:'1.png',manifest:'/tmp/manifest.json',mapping:[],review:[],required_count:0}]}};
      return {};
    };
    const pressure=volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{},output:{fsName:'/out'},note(){},streamLimit:2,pressureFile:'/pressure',openReport:false});
    assert.strictEqual(pressure.memoryYield,true,'memory pressure yields after a page checkpoint');
    assert.strictEqual(pressure.nextStart,1);
    assert.deepStrictEqual(Array.from(pressure.log,p=>p.page),['1.png'],'later pages remain for the next attempt');
    assert.strictEqual(written['/out/draft_run1.json'].pages[0].page,'1.png','checkpoint is written before yielding');
    volumeCtx.detect=()=>{throw Error('scan failed')};
    volumeCtx.MTA.write=()=>{throw Error('unsafe direct checkpoint write')};
    const allFailed=volumeCtx.runVolume({folder:{getFiles:()=>files},project:'/out/project.json',profile:{},output:{fsName:'/out'},note(){},streamLimit:2,openReport:false});
    assert.deepStrictEqual(Array.from(allFailed.log,p=>p.status),['failed','failed']);
    assert.strictEqual(written['/out/draft_run1.json'].pages.length,2,'all-failed scan batch uses the backed-up checkpoint');
  }
  {
    const storedProfile={model:'old-model',vision_mode:'target_crop',series_name:'Original'},savedPages=[{status:'draft',engine:{id:'art_draft',version:'art-draft-0.1'}}];
    const resumeCtx={MJSON:JSON,MTA:{read:()=>JSON.stringify({pages:savedPages})},latestDraftLog:()=>({fsName:'/out/draft.json'}),
      rpc:()=>({runs:[{streaming:true,profile_revision:'frozen'}],profiles:[{revision:'frozen',values:storedProfile}]})};
    vm.createContext(resumeCtx);
    vm.runInContext(source.slice(source.indexOf('        function savedStreamingSettings('),source.indexOf('        function syncEasyFolder(')),resumeCtx);
    const saved=resumeCtx.savedStreamingSettings({exists:true,fsName:'/out/project.json'},{fsName:'/out'});
    assert.strictEqual(saved.profile,storedProfile,'resume keeps the frozen project profile');
    assert.strictEqual(saved.engine.id,'art_draft','resume keeps the last exported clean engine');
    assert.strictEqual(resumeCtx.savedStreamingSettings({exists:false},{}),null);
    const updated={...storedProfile,glossary:'フォン = nước dùng'},profileCalls=[];
    resumeCtx.rpc=req=>{
      profileCalls.push(req.operation);
      if(req.operation==='translation_stream_profile')return updated;
      return {runs:[{streaming:true,profile_revision:'frozen'}],
        profiles:[{revision:'frozen',values:storedProfile},{revision:'soft',values:updated}]};
    };
    assert.strictEqual(resumeCtx.savedStreamingSettings({exists:true,fsName:'/out/project.json'},{fsName:'/out'}).profile,updated);
    assert.deepStrictEqual(profileCalls,['translation_load','translation_stream_profile']);
    resumeCtx.rpc=req=>{
      if(req.operation==='translation_stream_profile')throw Error('Profile đã thay đổi');
      return {runs:[{streaming:true,profile_revision:'frozen'}],profiles:[{revision:'frozen',values:storedProfile},{revision:'hard'}]};
    };
    assert.throws(()=>resumeCtx.savedStreamingSettings({exists:true,fsName:'/out/project.json'},{}),/Profile đã thay đổi/);
    resumeCtx.rpc=()=>({runs:[{streaming:true,profile_revision:'missing'}],profiles:[]});
    assert.throws(()=>resumeCtx.savedStreamingSettings({exists:true,fsName:'/out/project.json'},{}),/cấu hình gốc/);
  }
  {
    const all=Array.from({length:9},(_,i)=>({name:String(i+1)+'.png'}));
    const outputs=new Set();
    function MockFile(path){this.fsName=path;this.exists=path==='/pressure'||outputs.has(path);}
    all.forEach(f=>Object.setPrototypeOf(f,MockFile.prototype));
    const batches=[],cfg={folder:{fsName:'/in',getFiles:filter=>all.filter(filter)},output:{fsName:'/out'},project:'/out/p.json',profile:{},title:'test',note(){},engine:{id:'baseline'}};
    const streamCtx={File:MockFile,chapterRender:()=>({formats:streamCtx.savePsd.value?['pdf','psd']:['pdf']}),
      chapterRequest:(cfg,run,file,render,operation)=>({operation,page_id:file.name,render}),savePdf:{value:true},savePsd:{value:false},MTA:{sourceNameAllowed:()=>true,validOutput:p=>!!p && !p.includes('broken')},latestDraftLog:()=>null,
      rpc(req){if(req.operation==='translation_load')return {runs:[],profiles:[{revision:'a'}]};return {};},
      runVolume(part){
        batches.push({indices:Array.from(part.indices),scan:Array.from(part.scanIndices),limit:part.streamLimit});
        const scoped=streamCtx.MTA.volumeSourceFiles(part.folder,part.pageNames);
        part.indices.forEach(i=>part.sharedLog.push({page:scoped[i].name,status:'draft',integrity:'verified',mapped:1,required:1,files:{pdf:'/out/'+scoped[i].name+'.pdf'}}));
        return {log:part.sharedLog,summary:{pages:part.sharedLog.length},html:null};
      }};
    vm.createContext(streamCtx);
    useVolumeSources(streamCtx);
    vm.runInContext(source.slice(source.indexOf('        function volumePageFinished('),source.indexOf('        // ---------- Rà soát nhanh')),streamCtx);
    const result=streamCtx.runStreamingVolume(cfg);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[0,1,2,3],[4,5,6,7],[8]]);
    assert.deepStrictEqual(batches.map(b=>b.limit),[4,8,9]);
    assert.strictEqual(result.log.length,9,'all batch logs are accumulated');
    assert.strictEqual(result.pendingPages.length,0,'no pages are falsely reported incomplete');
    const originalRpc=streamCtx.rpc,requests=[];
    streamCtx.rpc=req=>{
      requests.push(req.operation);
      if(req.operation==='translation_load')return {runs:[{streaming:true,profile_revision:'old'}],profiles:[{revision:'soft'}]};
      return {glossary:'new'};
    };
    streamCtx.runStreamingVolume({...cfg,resumeSavedProfile:true});
    assert.deepStrictEqual(requests,['translation_output_preflight','translation_load','translation_stream_profile'],'supervisor checks the output before resuming the saved profile');
    // Pre-flight profile compatibility guard: incompatible fixed-field change prompts user before mutating project.json!
    {
      const guardCalls=[], guardBatches=[];
      streamCtx.confirm=()=>false; // User cancels -> keep old profile, never call translation_profile!
      streamCtx.rpc=req=>{
        guardCalls.push(req.operation);
        if(req.operation==='translation_load')return {runs:[{id:'old_run',streaming:true,profile_revision:'old'}],profiles:[{revision:'old',values:{thinking:'default'}}]};
        if(req.operation==='translation_stream_profile_compat')return {has_streaming_run:true,compatible:false,changed_fields:['thinking'],completed_groups:1,total_groups:2,frozen_profile:{thinking:'default'}};
        return {};
      };
      const oldRunVol=streamCtx.runVolume;
      streamCtx.runVolume=part=>{guardBatches.push({forceNewRun:!!part.forceNewRun,profile:part.profile});return oldRunVol(part);};
      streamCtx.runStreamingVolume({...cfg,profile:{thinking:'adaptive'}});
      assert(!guardCalls.includes('translation_profile'),'Cancel must not overwrite project.json with incompatible profile');
      assert.strictEqual(guardBatches[0].profile.thinking,'default','Cancel keeps frozen profile');
      assert.strictEqual(guardBatches[0].forceNewRun,false);

      guardCalls.length=0;guardBatches.length=0;
      streamCtx.confirm=()=>true; // User confirms -> save new profile and start fresh streaming run on first batch only!
      streamCtx.runStreamingVolume({...cfg,profile:{thinking:'adaptive'}});
      assert(guardCalls.includes('translation_profile'),'Confirm saves new profile');
      assert.strictEqual(guardBatches[0].forceNewRun,true,'First batch creates fresh streaming run keeping OCR');
      assert.strictEqual(guardBatches[1].forceNewRun,false,'Subsequent batches extend the fresh run');
      streamCtx.runVolume=oldRunVol;
      delete streamCtx.confirm;
    }
    streamCtx.rpc=originalRpc;
    batches.length=0;
    const picked=streamCtx.runStreamingVolume({...cfg,pageNames:['8.png','2.png','4.png']});
    assert.deepStrictEqual(Array.from(picked.log,p=>p.page),['2.png','4.png','8.png']);
    assert.strictEqual(picked.pendingPages.length,0);
    assert.throws(()=>streamCtx.runStreamingVolume({...cfg,pageNames:['missing.png']}),/Không còn thấy trang đã chọn/);
    const pages=streamCtx.MTA.volumeSourceFiles(cfg.folder,['8.png','2.png']);
    assert.notStrictEqual(ctx.MTA.sourceProjectKey('/in',pages),ctx.MTA.sourceProjectKey('/in',all));
    batches.length=0;
    streamCtx.runStreamingVolume({...cfg,heavyPages:['3.png','7.png']});
    assert.deepStrictEqual(batches.map(b=>b.indices),[[0,1],[2],[3],[4,5],[6],[7],[8]],'large pages are isolated without skipping neighbors');
    assert.deepStrictEqual(batches.map(b=>b.scan),batches.map(b=>b.indices),'preparation never crosses a heavy page');
    const saved={run_id:'run1',pages:[0,1,2].map(i=>({page:all[i].name,status:'draft',mapped:1,required:1,files:{pdf:'/out/'+all[i].name+'.pdf'}}))};
    saved.pages.forEach(p=>outputs.add(p.files.pdf));
    outputs.add('/out/broken.pdf');outputs.add('/out/good.pdf');
    streamCtx.latestDraftLog=()=>({fsName:'/out/draft_run1.json'});
    streamCtx.MTA.read=()=>JSON.stringify(saved);streamCtx.MJSON=JSON;
    streamCtx.rpc=req=>{
      if(req.operation==='translation_load')return {runs:[{id:'run1',streaming:true,profile_revision:'a'}],profiles:[{revision:'a'}]};
      if(req.operation==='translation_output_inspect'){
        const entry=saved.pages.find(x=>x.page===req.page_id);
        if(entry.files.pdf.includes('broken')||req.render.formats.includes('psd'))return {state:'attention',reason:'stale'};
        return {state:'verified',files:entry.files,required:1};
      }
      return {};
    };
    batches.length=0;
    const resumed=streamCtx.runStreamingVolume(cfg);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[3],[4,5,6,7],[8]],'resume skips existing exported pages');
    assert.strictEqual(resumed.log.length,9);
    const resumeRpc=streamCtx.rpc;
    streamCtx.rpc=req=>{
      if(req.operation==='translation_output_preflight')return {recoverable:['4.png']};
      if(req.operation==='translation_output_inspect' && req.page_id==='4.png')
        return {state:'verified',files:{pdf:'/out/4.pdf'},required:1,export_review:{art_inpaint_review:['B002']}};
      return resumeRpc(req);
    };
    batches.length=0;
    const recovered=streamCtx.runStreamingVolume(cfg);
    assert.deepStrictEqual(batches.map(batch=>batch.indices),[[4,5,6,7],[8]]);
    assert.strictEqual(recovered.log.find(entry=>entry.page==='4.png').files.pdf,'/out/4.pdf');
    assert.deepStrictEqual(recovered.log.find(entry=>entry.page==='4.png').art_inpaint_review,['B002']);
    streamCtx.rpc=resumeRpc;
    saved.pages[1].files.pdf='/out/broken.pdf';
    batches.length=0;
    const damaged=streamCtx.runStreamingVolume(cfg);
    assert.deepStrictEqual(batches[0].indices,[3],'a damaged output is preserved for review');
    assert.strictEqual(damaged.pendingPages[0].reason,'integrity_pending');
    saved.pages[1].files.pdf='/out/good.pdf';
    streamCtx.savePsd.value=true;
    batches.length=0;
    streamCtx.runStreamingVolume(cfg);
    assert.deepStrictEqual(batches[0].indices,[3],'existing PDFs are preserved when PSD is missing');
    streamCtx.savePsd.value=false;
    streamCtx.latestDraftLog=()=>null;
    streamCtx.rpc=req=>req.operation==='translation_load'?{runs:[],profiles:[{revision:'a'}]}:{};
    batches.length=0;
    const sliced=streamCtx.runStreamingVolume({...cfg,maxBatches:1,openFinalReport:false});
    assert.strictEqual(sliced.recycle,true);
    assert.strictEqual(sliced.nextStart,4);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[0,1,2,3]]);
    batches.length=0;
    const nextSlice=streamCtx.runStreamingVolume({...cfg,maxBatches:1,startIndex:4,openFinalReport:false});
    assert.strictEqual(nextSlice.nextStart,8);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[4,5,6,7]]);
    batches.length=0;
    const smallSlice=streamCtx.runStreamingVolume({...cfg,maxBatches:1,startIndex:4,batchSize:1,openFinalReport:false});
    assert.strictEqual(smallSlice.nextStart,5);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[4]],'after crash, retry one page without replaying the group');
    batches.length=0;
    streamCtx.defaultVolumeBatchSize=2;
    const compact=streamCtx.runStreamingVolume({...cfg,maxBatches:1,openFinalReport:false});
    assert.strictEqual(compact.nextStart,2);
    assert.deepStrictEqual(batches.map(b=>b.indices),[[0,1]]);
    assert.deepStrictEqual(batches[0].scan,[0,1,2,3],'soft pressure keeps the four-page translation window');
    assert.strictEqual(batches[0].limit,4);
    batches.length=0;
    const healthy=streamCtx.runStreamingVolume({...cfg,batchSize:4,maxBatches:2,openFinalReport:false});
    assert.strictEqual(healthy.nextStart,8,'healthy Photoshop handles two four-page windows per launch');
    assert.deepStrictEqual(batches.map(b=>b.limit),[4,8]);
    streamCtx.defaultVolumeBatchSize=4;
    streamCtx.runVolume=part=>({log:[{page:'1.png'}],failed:[],memoryYield:true,nextStart:1});
    const pressured=streamCtx.runStreamingVolume({...cfg,maxBatches:1,pressureFile:'/pressure',openFinalReport:false});
    assert.strictEqual(pressured.recycle,true);
    assert.strictEqual(pressured.nextStart,1,'memory yield restarts at the next unfinished page');
    const pending=streamCtx.volumePending(all,[
      {page:'1.png',status:'failed',error:'disk error'},
      {page:'2.png',status:'draft',mapped:1,required:2,files:{pdf:'/out/good.pdf'}},
      {page:'3.png',status:'draft',integrity:'verified',mapped:1,required:1,files:{pdf:'/out/broken.pdf'}},
      {page:'4.png',status:'draft',integrity:'verified',mapped:1,required:1,files:{pdf:'/out/good.pdf'}}
    ]);
    assert.deepStrictEqual(Array.from(pending.slice(0,4),p=>p.reason),['failed','mapping_incomplete','output_invalid','not_processed']);
    assert.strictEqual(streamCtx.volumePageFinished({status:'draft',files:{pdf:'/out/good.pdf'}}),false,'missing mapping counts cannot mark a page finished');
    assert.strictEqual(streamCtx.volumePageFinished({status:'draft',mapped:Infinity,required:Infinity,files:{pdf:'/out/good.pdf'}}),false,'non-finite mapping counts cannot mark a page finished');
  }
  assert(source.includes('Giữ layer (nặng, sửa lại được)')&&source.includes('Phẳng (nhẹ, chỉ xem hoặc in)'));
  // Export colour is an explicit choice (keep / RGB / CMYK), never a hard-set CMYK.
  assert(!source.includes('cmykOutput'),'the hard-set CMYK checkbox is gone');
  assert(source.includes("'Giữ nguyên như ảnh gốc (khuyên dùng)', 'RGB', 'CMYK"),'three colour choices, keeping the source mode first');
  assert(source.includes('var colorMode = colorRow.add(\'dropdownlist\', undefined, colorChoices); colorMode.selection = 0;'),'default keeps the source mode');
  assert(source.includes('colorMode.selection=easyColor.selection?easyColor.selection.index:0;'),'the automatic tab passes its choice on');
  const renderer = fs.readFileSync('scripts/chapter_export.jsxinc', 'utf8');
  assert(renderer.includes('wantColor === 2 && copy.mode !== DocumentMode.CMYK')&&renderer.includes('wantColor === 1 && copy.mode !== DocumentMode.RGB'));
  assert(renderer.includes('cmykJpeg:env.color === 2'));
  assert(source.includes('pdf_mb:'),'the log records the PDF size');
  assert(renderer.includes('(result.refined_shapes || {})[region.id]'),'refined balloon shape is used for lettering');
  console.log('One run per click, PDF size choices and refined shape PASS');
}
