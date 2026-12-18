const assert = require('assert');
const fs = require('fs');
const renderer = fs.readFileSync('scripts/chapter_export.jsxinc', 'utf8');
const vm = require('vm');

const source = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
const sources = [{name:'001.jpg'}, {name:'002.jpg'}, {name:'003.jpg'}];
const run = {id:'run_test', streaming:true, profile_revision:'r', max_page_ordinal:3, blocked_ids:[], groups:[
    {id:'first_group', status:'completed', targets:[], results:[],
        attempts:[{at:'earlier', status:'completed', draft_seconds:2, review_seconds:3}]},
    {id:'next_group', status:'completed', targets:[], results:[],
        attempts:[{at:'prior', status:'failed', draft_seconds:4},
            {at:'latest', status:'completed', draft_seconds:5, review_seconds:6}]}
]};
const exported = {page:'001.jpg', status:'draft', integrity:'verified', mapped:1, required:1, files:{pdf:'/out/001.pdf'}};
const pending = '/out/draft_run_test.json';
const scanPending = '/out/draft_scan_pending.json';
let logs, attempts, payment, elapsed, indexed, hasRun, native, opened, aheadPlan;
function File(path) {
    this.fsName = path;
    this.parent = {fsName:'/work'};
    this.exists = this.fsName.indexOf('/out/') !== 0 || (path === '/out/001.pdf' || Boolean(logs && logs[this.fsName]));
    this.length = 1024;
}
function Clock() { this.getTime = () => elapsed; }
const ctx = {
    Date:Clock, File, MJSON:JSON, root:{fsName:'/repo'}, outputFolder:{fsName:'/out'}, activeWorkerScope:null,
    volumeProgress:'', lang:{selection:{text:'jpn'}}, savePsd:{value:false}, savePdf:{value:true},
    chapterRender:()=>({formats:['pdf']}),
    cancelled:false, SaveOptions:{DONOTSAVECHANGES:0}, PurgeTarget:{ALLCACHES:0}, $:{gc(){}},
    app:{
        documents:[],
        open(sourcePage) {
            opened.push(sourcePage.name);
            elapsed += 200;
            return {name:sourcePage.name, close(){}, width:{as:()=>100}, height:{as:()=>100}};
        },
        purge(){}
    },
    MTA:{
        volumeSourceFiles:()=>sources,
        read:file=>logs[file.fsName] || '{}',
        mkdir:path=>({fsName:path, remove(){}}),
        snapshot:()=>({fsName:'/work/snapshot.png', remove(){}}),
        unique:()=> 'temporary',
        writeCheckpoint:(file, body)=>{ logs[file.fsName] = body; },
        validOutput:()=>true, validateManifest(){}
    },
    latestDraftLog:(_, project, runId)=> {
        const file = runId ? pending : scanPending;
        return logs[file] ? new File(file) : null;
    },
    magiOrder:{value:false}, koharuOrder:{value:false},
    rtl:{value:true}, aiDetector:{value:true}, detailChoice:{selection:{index:0}},
    selectedEngine:()=>({id:'baseline'}),
    tick:()=>true,
    detect(){
        elapsed += 800;
        return {manifestPath:'/work/manifest.json'};
    },
    rpc(request){
        const op = request.operation;
        attempts.push(op);
        switch(op) {
        case 'translation_output_preflight':
            return {recoverable:[]};
        case 'translation_load':
            return {profiles:[{revision:'r'}], runs:hasRun ? [run] : [], pages:indexed};
        case 'translation_profile':
            break;
        case 'scan_and_ocr_batch':
            assert.deepStrictEqual(Array.from(request.pages,page=>page.page_id),['002.jpg']);
            return {pages:[{page_id:'002.jpg',ordinal:2,status:'ready',layout:'opencv',timings:{scan:4,baberu:2}}]};
        case 'translation_verify_jpeg':
            assert.strictEqual(request.input,'/input/002.jpg');
            return {verified:true};
        case 'translation_index':
            indexed.push({page_id:request.page_id, ordinal:request.ordinal, manifest:request.manifest, segments:[]});
            break;
        case 'translation_verify_page':
            break;
        case 'translation_auto_ocr_page':
            elapsed += 2000;
            break;
        case 'translation_visual_ocr_page':
            elapsed += 3000;
            if(payment === op)throw new Error('API HTTP 402\nLog: mock');
            return {data:{done:true}};
        case 'translation_visual_ocr_batch':
            assert.deepStrictEqual(Array.from(request.page_ids), ['002.jpg','003.jpg']);
            elapsed += 6000;
            return {data:{done:true, attempted:3, attempted_by_page:{'002.jpg':1,'003.jpg':2}}};
        case 'translation_autopilot':
            hasRun = true;
            aheadPlan=request.scan_ahead;
            return {run_id:run.id, done:true, parked:[]};
        case 'translation_auto_shorten':
            return {shortened:[], done:payment !== op, timings:{'002.jpg':4},
                abort_reason:payment === op ? 'API HTTP 402' : undefined};
        case 'translation_output_inspect':
            return request.page_id === '001.jpg' ?
                {state:'verified',files:exported.files,required:1} :
                {state:'ready',revision:'receipt',mapping_revision:'mapping',page:{page_id:'002.jpg',manifest:'/work/manifest.json',
                    mapping:[{id:'B001',translation:'Test',display:'Test'}],required_regions:['B001'],integrity_revision:'mapping',
                    required_count:1,review:[],source_jpeg:native}};
        case 'translation_output_publish':
            return {state:'verified',files:{pdf:'/out/002.pdf'}};
        case 'translation_output_checkpoint':
            logs[request.value.run_id ? pending : scanPending] = JSON.stringify(request.value);
            return {path:request.value.run_id ? pending : scanPending};
        case 'translation_draft_mapping':
            return {data:{pages:[{page_id:'002.jpg', manifest:'/work/manifest.json', mapping:[{id:'B001',translation:'Test',display:'Test'}], required_regions:['B001'], integrity_revision:'mapping', required_count:1, review:[],source_jpeg:native}]}};
        case 'translation_report':
            return {summary:{ok:2,look:0,fix:0}};
        default:throw new Error(op);
        }
    },
    build(state){
        state.timings.clean = 5;
        state.timings.photoshop_typeset_save = 6;
        state.cleanResult = {};
        state.savedFiles = {pdf:'/out/002.pdf'};
    }
};
vm.createContext(ctx);
vm.runInContext(renderer, ctx);
vm.runInContext(source.slice(source.indexOf('        function chapterRequest('),source.indexOf('        function build(')),ctx);
ctx.chapterMappingIssue = found => found.required_regions.length === found.mapping.length ? null : 'mapping_incomplete';
vm.runInContext(source.slice(source.indexOf('        function canRefreshPageLayout('),
    source.indexOf('        // ---------- Rà soát nhanh')), ctx);
const cfg = {project:'/out/project.json', profile:{vision_mode:'page'}, engine:{id:'art_draft'},
    output:{fsName:'/out'}, folder:{fsName:'/input'}, resumeSavedProfile:true, batchSize:2,
    maxBatches:1, note(){}, openFinalReport:false};
function readCheckpoint(){ return JSON.parse(logs[pending]); }
function reset() {
    attempts = [];
    indexed = [];
    elapsed = 0;
    hasRun = true;
    native = false;
    opened = [];
    aheadPlan = null;
    logs = {[pending]:JSON.stringify({run_id:run.id, pages:[exported], translation_failures:[]})};
}
reset();
payment = 'translation_visual_ocr_page';
assert.throws(()=>ctx.runStreamingVolume(cfg), /API HTTP 402.*[\s\S]*số dư/);
assert.strictEqual(attempts.filter(op=>op===payment).length, 1);
assert(!attempts.includes('translation_autopilot'));
assert.deepStrictEqual(readCheckpoint().pages, [exported]);
assert.deepStrictEqual(readCheckpoint().timings.pages['002.jpg'], {scan:1,baberu:2,visual_ocr:3});
assert.deepStrictEqual(readCheckpoint().timings.groups.next_group, [
    {at:'prior',status:'failed',draft:4}, {at:'latest',status:'completed',draft:5,review:6}
]);

payment = 'translation_auto_shorten';
attempts = [];
assert.throws(()=>ctx.runStreamingVolume(cfg), /API HTTP 402/);
assert(!attempts.includes('translation_draft_mapping'));
assert.strictEqual(readCheckpoint().timings.pages['002.jpg'].shorten, 4);
assert.deepStrictEqual(readCheckpoint().pages, [exported]);

payment = null;
const result = ctx.runStreamingVolume(cfg);
assert.strictEqual(result.nextStart, 2);
const saved = readCheckpoint();
assert.deepStrictEqual(saved.pages[0], exported);
assert.strictEqual(saved.pages[1].files.pdf, '/out/002.pdf');
assert.deepStrictEqual(saved.timings.pages['002.jpg'],
    {scan:1.4,baberu:6,visual_ocr:9,shorten:8,clean:5,photoshop_typeset_save:6});
assert.deepStrictEqual(saved.translation_failures, []);

reset();
hasRun = false;
payment = 'translation_visual_ocr_page';
assert.throws(()=>ctx.runStreamingVolume({...cfg,startIndex:1,batchSize:1}), /API HTTP 402/);
const beforeFirstRun = JSON.parse(logs[scanPending]);
assert.strictEqual(beforeFirstRun.run_id, null);
assert.deepStrictEqual(beforeFirstRun.timings.pages['002.jpg'], {scan:1,baberu:2,visual_ocr:3});
payment = null;
ctx.runStreamingVolume({...cfg,startIndex:1,batchSize:1});
assert.strictEqual(readCheckpoint().timings.pages['002.jpg'].visual_ocr, 6);

reset();
payment = null;
run.max_page_ordinal = 0;
ctx.runStreamingVolume(cfg);
assert.strictEqual(attempts.filter(op=>op==='translation_visual_ocr_batch').length, 1);
assert.strictEqual(readCheckpoint().timings.pages['002.jpg'].visual_ocr, 2);
assert.strictEqual(readCheckpoint().timings.pages['003.jpg'].visual_ocr, 4);
assert.deepStrictEqual(readCheckpoint().pages.map(page=>page.page), ['001.jpg','002.jpg']);

reset();
native = true;
for(const sourcePage of sources)sourcePage.fsName='/input/'+sourcePage.name;
ctx.runVolume({...cfg,ordered:true,indices:[1],scanIndices:[1],streamLimit:2,nextScanIndices:[2]});
assert.deepStrictEqual(opened,['002.jpg'],'the only Photoshop open for a JPEG is the export');
assert(!attempts.includes('translation_auto_ocr_page'));
assert(attempts.includes('translation_output_inspect'));
assert(!attempts.includes('translation_verify_jpeg'));
assert(!attempts.includes('translation_draft_mapping'));
assert.deepStrictEqual(Array.from(aheadPlan.pages,page=>page.page_id),['003.jpg']);

const buildSource = source.slice(source.indexOf('        function build('),source.indexOf('        // Shared volume pipeline'));
vm.runInContext(renderer + buildSource,ctx);
ctx.MTA.unmappedTranslations=()=>[];
ctx.options=()=>({});
ctx.pdfLayers={value:true};
ctx.png={value:false};
ctx.jpg={value:false};
ctx.alreadyClean={value:false};
ctx.colorModeIndex=()=>0;
ctx.prepareClean=()=>{ elapsed += 7000; return {}; };
ctx.app.activeDocument=null;
const timedState={timings:{}, mapping:[], doc:{name:'002.jpg', duplicate(){ elapsed+=9000; throw new Error('mock Photoshop failure'); }}};
assert.throws(()=>ctx.build(timedState,false,true,false), /mock Photoshop failure/);
assert.deepStrictEqual(timedState.timings,{clean:7,photoshop_typeset_save:9});
console.log('Volume timing, 402 checkpoint and resume PASS');
