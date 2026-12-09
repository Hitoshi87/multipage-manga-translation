const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

// Verify ES3 syntax compatibility of both edited JSX files.
const mainSource = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
new Function(mainSource.replace(/^#.*$/gm, ''));
const coreSource = fs.readFileSync('scripts/core.jsxinc', 'utf8');
new Function(coreSource);

function makeCtx() {
    const written = {};
    const ctx = vm.createContext({
        $: {
            os: 'Macintosh OS',
            _pendingUs: 2500,
            get hiresTimer() {
                // Emulate real ExtendScript: every read returns elapsed us and resets to 0.
                const val = this._pendingUs;
                this._pendingUs = 1;
                return val;
            },
            gc() {},
            sleep() { this._pendingUs += 2500; },
            getenv() { return null; },
        },
        DialogModes: { NO: 1 },
        Extension: { LOWERCASE: 1 },
        DocumentMode: { RGB: 1, CMYK: 2 },
        ChangeMode: { RGB: 1, CMYK: 2 },
        BitsPerChannelType: { EIGHT: 8 },
        SaveOptions: { DONOTSAVECHANGES: 2 },
        PDFEncoding: { JPEGHIGH: 1 },
        PDFSaveOptions: function () {},
        PNGSaveOptions: function () {},
        Folder: Object.assign(function Folder(p) {
            this.fsName = typeof p === 'string' ? p : p.fsName;
            this.exists = true;
            this.create = () => true;
        }, { temp: { fsName: '/tmp' } }),
        File: function (p) {
            this.fsName = p;
            this.name = p.split('/').pop();
            this.parent = { fsName: p.split('/').slice(0, -1).join('/'), exists: true };
            this.exists = !!written[p];
            this.length = written[p] ? written[p].length : 0;
            this.encoding = 'UTF-8';
            this.open = mode => { this._mode = mode; return true; };
            this.write = str => {
                if (this._mode === 'a') written[p] = (written[p] || '') + str;
                else written[p] = str;
                this.exists = true;
                this.length = written[p].length;
            };
            this.close = () => {};
            this.remove = () => { delete written[p]; this.exists = false; };
            this.copy = dest => { written[dest] = written[p] || 'pdfbytes'; return true; };
        },
        app: {
            displayDialogs: 1,
            activeDocument: null,
            purge() {},
        },
    });
    vm.runInContext(fs.readFileSync('scripts/json.jsxinc', 'utf8'), ctx);
    vm.runInContext(coreSource, ctx);
    return { ctx, written };
}

// 1. Opt-in default OFF: zero events, begin returns null.
{
    const { ctx, written } = makeCtx();
    assert.strictEqual(ctx.MTA.perf.enabled(), false);
    assert.strictEqual(ctx.MTA.perf.begin('layout_dry_run'), null);
    assert.strictEqual(ctx.MTA.perf.record('layout_dry_run', { elapsed_ms: 5 }), null);
    assert.strictEqual(ctx.MTA.perf.buffered().length, 0);
    assert.strictEqual(Object.keys(written).length, 0);
}

// 2. Opt-in ON: monotonic clock, strict privacy whitelist, and flush to JSONL.
{
    const { ctx, written } = makeCtx();
    ctx.MTA.perf.configure({ enabled: true, file: '/tmp/p1_trace.jsonl', run_id: 'run_1', page_id: '005.jpg', reset: true });
    assert.strictEqual(ctx.MTA.perf.enabled(), true);
    ctx.$._pendingUs = 15000; // 15 ms elapsed
    const t0 = ctx.MTA.perf.monoMs();
    ctx.$._pendingUs = 25000; // 25 ms elapsed
    const t1 = ctx.MTA.perf.monoMs();
    assert(Math.abs((t1 - t0) - 25) < 0.01, `Monotonic clock must read $.hiresTimer once per call (got delta ${t1 - t0})`);

    ctx.$._pendingUs = 0;
    const tok = ctx.MTA.perf.begin('layout_dry_run', { count: 7 });
    ctx.$._pendingUs = 12300;
    ctx.MTA.perf.end(tok, { ok: true, dialogue: 'SECRET_DIALOGUE', api_key: 'sk-123' });
    const flushed = ctx.MTA.perf.flush();
    assert.strictEqual(flushed, 1);
    const raw = written['/tmp/p1_trace.jsonl'];
    assert(raw && !raw.includes('SECRET_DIALOGUE') && !raw.includes('sk-123'), 'Privacy fields must be stripped');
    const rec = JSON.parse(raw.trim());
    assert.strictEqual(rec.stage, 'layout_dry_run');
    assert.strictEqual(rec.run_id, 'run_1');
    assert.strictEqual(rec.page_id, '005.jpg');
    assert.strictEqual(rec.count, 7);
    assert.strictEqual(rec.ok, true);
    assert(rec.elapsed_ms > 0);
}

// 3. saveCopy separates pdf_save_first from pdf_save_retry on disk failure without flattening.
{
    const { ctx, written } = makeCtx();
    ctx.MTA.perf.configure({ enabled: true, file: '/tmp/p1_save.jsonl', page_id: '014.jpg', reset: true });
    let attempts = 0;
    const fakeDoc = {
        saveAs(file, opts) {
            attempts += 1;
            assert.strictEqual(opts.preserveEditing, true, 'Must preserve editable PDF on first and retry saves');
            assert.strictEqual(opts.layers, true, 'Must preserve layers on first and retry saves');
            if (attempts === 1) {
                const err = new Error('disk error (-1)');
                err.number = -1;
                throw err;
            }
            written[file.fsName] = 'x'.repeat(2048);
            file.exists = true;
            file.length = 2048;
        },
    };
    const folder = { fsName: '/tmp/out', exists: true, create() {} };
    ctx.MTA.saveCopy(fakeDoc, folder, '014.jpg', { psd: false, pdf: true, pdfLayers: true }, 'chapter', {});
    ctx.MTA.perf.flush();
    const lines = written['/tmp/p1_save.jsonl'].trim().split('\n').map(l => JSON.parse(l));
    assert.strictEqual(lines.length, 2);
    assert.strictEqual(lines[0].stage, 'pdf_save_first');
    assert.strictEqual(lines[0].ok, false);
    assert.strictEqual(lines[0].retry, false);
    assert.strictEqual(lines[0].error_code, '-1');
    assert.strictEqual(lines[1].stage, 'pdf_save_retry');
    assert.strictEqual(lines[1].ok, true);
    assert.strictEqual(lines[1].retry, true);
}

console.log('P1 JSX opt-in perf instrumentation, monotonic clock, privacy filter and save first/retry separation PASS');
