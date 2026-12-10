const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const jsxPath = path.join(__dirname, '..', 'Photoshop_Typeset.jsx');
const source = fs.readFileSync(jsxPath, 'utf8');

function createHarness(opts) {
    const o = opts || {};
    const opened = [];
    const closed = [];
    const rpcCalls = [];
    const createdDirs = [];
    const removedPaths = [];
    const existingFiles = new Set(o.existingFiles || []);
    let aheadPlan = null;
    let uniqueCounter = 0;

    function FileMock(p) {
        this.fsName = String(p);
        this.name = path.basename(this.fsName);
        Object.defineProperty(this, 'exists', {
            get: () => existingFiles.has(this.fsName),
        });
        this.remove = () => {
            existingFiles.delete(this.fsName);
            removedPaths.push(this.fsName);
            return true;
        };
    }
    function FolderMock(p) {
        this.fsName = String(p);
        this.name = path.basename(this.fsName);
        Object.defineProperty(this, 'exists', {
            get: () => existingFiles.has(this.fsName),
        });
        this.getFiles = () => {
            const prefix = this.fsName + '/';
            const children = [];
            for (const f of existingFiles) {
                if (!f.startsWith(prefix)) continue;
                const rest = f.slice(prefix.length);
                if (rest.includes('/')) continue;
                children.push(createdDirs.includes(f) ? new FolderMock(f) : new FileMock(f));
            }
            return children;
        };
        this.remove = () => {
            existingFiles.delete(this.fsName);
            removedPaths.push(this.fsName);
            return true;
        };
    }

    const sources = [
        { name: '001.jpg', fsName: '/input/001.jpg' },
        { name: '002.jpg', fsName: '/input/002.jpg' },
        { name: '003.jpg', fsName: '/input/003.jpg' },
        { name: '004.jpg', fsName: '/input/004.jpg' },
    ];
    let hasRun = false;
    const run = { id: 'run_1', max_page_ordinal: 2, groups: [] };

    const ctx = {
        File: FileMock,
        Folder: FolderMock,
        SaveOptions: { DONOTSAVECHANGES: 'no' },
        PurgeTarget: { ALLCACHES: 'all' },
        MJSON: JSON,
        $: { gc() {} },
        root: { fsName: '/root' },
        lang: { selection: { text: 'jpn_vert' } },
        rtl: { value: true },
        aiDetector: { value: true },
        magiOrder: { value: false },
        koharuOrder: { value: false },
        detailChoice: { selection: { index: 0 } },
        savePsd: { value: false },
        savePdf: { value: true },
        inputFolder: null,
        outputFolder: { fsName: '/out' },
        docs: [],
        cancelled: false,
        activeWorkerScope: null,
        volumeProgress: '',
        selectedEngine: () => ({ id: 'art_draft' }),
        tick: () => true,
        detect: () => ({ manifestPath: '/work/manifest.json' }),
        app: {
            documents: [],
            open(file) {
                opened.push(file.name);
                return {
                    name: file.name,
                    mode: 'DocumentMode.GRAYSCALE',
                    colorProfileName: 'Dot Gain 20%',
                    width: { as: () => 2000 },
                    height: { as: () => 3000 },
                    close() { closed.push(file.name); },
                };
            },
            purge() {},
        },
        MTA: {
            uiVersion: '1107-ui.7',
            snapshotScanAheadEnabled: !!o.globalFlag,
            volumeSourceFiles: () => sources,
            unique: () => 'u' + (++uniqueCounter),
            mkdir(p) {
                existingFiles.add(p);
                createdDirs.push(p);
                return new FolderMock(p);
            },
            snapshot(doc, dir) {
                const snap = dir.fsName + '/input.png';
                existingFiles.add(snap);
                return new FileMock(snap);
            },
            read: () => JSON.stringify({ width: 2000, height: 3000 }),
            validateManifest() {},
            writeCheckpoint() {},
            validOutput: () => true,
        },
        rpc(request) {
            rpcCalls.push(request);
            switch (request.operation) {
            case 'translation_load':
                return { profiles: [{ revision: 'r1' }], runs: hasRun ? [run] : [], pages: o.indexed || [] };
            case 'translation_profile':
                return {};
            case 'scan_and_ocr_batch':
                return {
                    pages: request.pages.map(p => ({
                        page_id: p.page_id,
                        ordinal: p.ordinal,
                        status: 'ready',
                        input_kind: 'snapshot',
                        layout: 'opencv',
                        timings: { scan: 2, baberu: 1 },
                    })),
                };
            case 'inspect_input_memory':
                return {
                    items: request.paths.map(p => {
                        if (o.inspectMap && o.inspectMap[p]) return o.inspectMap[p];
                        return { path: p, width: 2000, height: 3000, mode: 'L', raw_bytes: 18000000, heavy: false, orientation: 1, direct_jpeg: false };
                    }),
                };
            case 'translation_autopilot':
                hasRun = true;
                aheadPlan = request.scan_ahead || null;
                if (o.autopilotThrow) throw new Error(o.autopilotThrow);
                return { run_id: run.id, done: true, parked: [] };
            case 'translation_auto_shorten':
                return { shortened: [], done: true, timings: {} };
            case 'translation_draft_mapping':
                return {
                    data: {
                        pages: [{
                            page_id: '002.jpg',
                            manifest: '/work/manifest.json',
                            mapping: [{}],
                            required_count: 1,
                            review: [],
                            source_snapshot: true,
                        }],
                    },
                };
            case 'translation_verify_snapshot':
                return { verified: true };
            case 'translation_report':
                return { summary: { ok: 1, look: 0, fix: 0 } };
            default:
                throw new Error('Unexpected RPC: ' + request.operation);
            }
        },
        build(state) {
            state.cleanResult = {};
            state.savedFiles = { pdf: '/out/002.pdf' };
        },
    };

    vm.createContext(ctx);
    vm.runInContext(
        source.slice(source.indexOf('        function canRefreshPageLayout('), source.indexOf('        // ---------- Rà soát nhanh')),
        ctx
    );
    return {
        ctx,
        opened,
        closed,
        rpcCalls,
        removedPaths,
        existingFiles,
        getAheadPlan: () => aheadPlan,
    };
}

// 1) Snapshot scan-ahead enabled: snapshots at most 1 mode-L page, attaches explicit snapshot contract,
// verifies source_snapshot at export, and cleans up scratch directory after autopilot returns.
{
    const h = createHarness();
    h.ctx.runVolume({
        project: '/out/project.json',
        profile: { vision_mode: 'off' },
        engine: { id: 'art_draft' },
        output: { fsName: '/out' },
        folder: { fsName: '/input' },
        ordered: true,
        indices: [1],
        scanIndices: [1],
        streamLimit: 2,
        nextScanIndices: [2, 3],
        snapshotScanAhead: true,
        openReport: false,
        note() {},
    });
    const plan = h.getAheadPlan();
    assert(plan, 'scan_ahead plan should be attached');
    assert.strictEqual(plan.max_items, 1);
    assert.strictEqual(plan.pages.length, 1, 'bounded queue defaults to 1 item');
    assert.strictEqual(plan.pages[0].page_id, '003.jpg');
    assert.strictEqual(plan.pages[0].input_kind, 'snapshot');
    assert.strictEqual(plan.pages[0].color_mode, 'DocumentMode.GRAYSCALE');
    assert.strictEqual(plan.pages[0].color_profile, 'Dot Gain 20%');
    assert.deepStrictEqual(Array.from(plan.pages[0].size), [2000, 3000]);
    assert.strictEqual(h.opened.filter(n => n === '003.jpg').length, 1);
    assert.strictEqual(h.closed.filter(n => n === '003.jpg').length, 1);
    assert(h.rpcCalls.some(r => r.operation === 'translation_verify_snapshot' && r.page_id === '003.jpg' === false && r.page_id === '002.jpg'));
    assert(!h.rpcCalls.some(r => r.operation === 'translation_verify_jpeg'), 'must not call verify_jpeg for source_snapshot');
    assert(!h.existingFiles.has(plan.pages[0].snapshot), 'scratch snapshot must be cleaned up after autopilot');
}

// 2) HTTP 402 during autopilot still cleans up snapshot scratch in finally.
{
    const h = createHarness({ autopilotThrow: 'API HTTP 402 Payment Required' });
    const res = h.ctx.runVolume({
        project: '/out/project.json',
        profile: { vision_mode: 'off' },
        engine: { id: 'art_draft' },
        output: { fsName: '/out' },
        folder: { fsName: '/input' },
        ordered: true,
        indices: [1],
        scanIndices: [1],
        streamLimit: 2,
        nextScanIndices: [2],
        snapshotScanAhead: true,
        openReport: false,
        note() {},
    });
    assert.strictEqual(res.aborted, true);
    const plan = h.getAheadPlan();
    assert(plan && plan.pages[0].snapshot);
    assert(!h.existingFiles.has(plan.pages[0].snapshot), 'scratch snapshot must be cleaned up on HTTP 402');
}

// 3) Byte budget exceeded skips Photoshop open cleanly.
{
    const h = createHarness();
    h.ctx.runVolume({
        project: '/out/project.json',
        profile: { vision_mode: 'off' },
        engine: { id: 'art_draft' },
        output: { fsName: '/out' },
        folder: { fsName: '/input' },
        ordered: true,
        indices: [1],
        scanIndices: [1],
        streamLimit: 2,
        nextScanIndices: [2],
        snapshotScanAhead: true,
        snapshotScanAheadByteBudget: 1024 * 1024, // 1 MiB < 2000*3000*4 = 24 MiB
        openReport: false,
        note() {},
    });
    assert.strictEqual(h.getAheadPlan(), null);
    assert.deepStrictEqual(h.opened, ['002.jpg'], 'must not open 003.jpg when decoded byte budget exceeded');
}

// 4) Direct RGB JPEG upcoming page does NOT open Photoshop even when snapshotScanAhead is true.
{
    const h = createHarness({
        inspectMap: {
            '/input/003.jpg': { path: '/input/003.jpg', width: 2000, height: 3000, mode: 'RGB', raw_bytes: 18000000, heavy: false, orientation: 1, direct_jpeg: true },
        },
    });
    h.ctx.runVolume({
        project: '/out/project.json',
        profile: { vision_mode: 'off' },
        engine: { id: 'art_draft' },
        output: { fsName: '/out' },
        folder: { fsName: '/input' },
        ordered: true,
        indices: [1],
        scanIndices: [1],
        streamLimit: 2,
        nextScanIndices: [2],
        snapshotScanAhead: true,
        openReport: false,
        note() {},
    });
    const plan = h.getAheadPlan();
    assert(plan && plan.pages.length === 1);
    assert.strictEqual(plan.pages[0].input_kind, undefined, 'direct RGB JPEG stays plain jpeg entry');
    assert.deepStrictEqual(h.opened, ['002.jpg'], 'direct RGB JPEG must not open Photoshop for snapshot');
}

console.log('P7 snapshot scan-ahead JSX tests PASS');
