const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');

// Verify the entire Photoshop_Typeset.jsx still parses cleanly as ExtendScript/ES3.
new Function(source.replace(/^#.*$/gm, ''));

const relayoutAndReview = source.slice(
    source.indexOf('        function reviewRelayout('),
    source.indexOf('        function currentLines('),
);
assert(relayoutAndReview.includes('function reviewRelayout('), 'Missing reviewRelayout');
assert(relayoutAndReview.includes('function openReview('), 'Missing openReview');
assert(relayoutAndReview.includes('function openTranslationReview('), 'Missing openTranslationReview');
assert(
    !source.slice(
        source.indexOf('        function reviewRelayout('),
        source.indexOf('        function openReview('),
    ).includes('translation_accept'),
    'reviewRelayout must never call translation_accept',
);

function makeRelayoutEnv(opts = {}) {
    const rpcCalls = [];
    const savedSnapshots = [];
    const sidecarWrites = [];
    const saves = [];
    let saveCount = 0;

    const layers = [];
    const strokeCalls = [];
    const group = {
        typename: 'LayerSet',
        name: opts.strokeOwner ? 'VIỀN TƯƠNG PHẢN AI' : 'TYPESET',
        layers,
        removed: false,
        remove() { this.removed = true; },
    };
    function makeLayer(name, text, visible = true) {
        const layer = {
            name,
            visible,
            parent: group,
            typename: 'ArtLayer',
            textItem: { contents: text },
            removed: false,
            remove() {
                if (opts.failRemove && this === oldLayer) throw Error('remove failed');
                this.removed = true;
                const idx = layers.indexOf(this);
                if (idx >= 0) layers.splice(idx, 1);
            },
        };
        return layer;
    }

    const oldLayer = makeLayer(
        opts.oldName || '[AI PHỤC HỒI] B001 | Câu cũ',
        opts.oldText || 'Câu cũ',
        opts.oldVisible !== undefined ? opts.oldVisible : true,
    );
    layers.push(oldLayer);

    const doc = {
        name: '001.pdf',
        width: { as: () => 960 },
        layers: [group],
    };

    const ctx = vm.createContext({
        MJSON: JSON,
        rpc(payload) {
            rpcCalls.push(payload);
            return { status: 'completed' };
        },
        reviewContext(item, chosenStyleId) {
            const currentLayer = layers.find(l => l.name.indexOf(item.region + ' |') >= 0);
            assert(currentLayer, 'Expected active region layer');
            return {
                at: { doc, text: currentLayer },
                old: currentLayer,
                group,
                region: { id: item.region },
                options: { styleId: chosenStyleId || null, fontRole: 'dialogue' },
                sidecar: { fsName: '/tmp/001.pdf.lettering.json' },
                snapshot: { schema: 1, options: {}, regions: {} },
            };
        },
        reviewSave(d) {
            saveCount += 1;
            if (opts.failSaveOn && opts.failSaveOn === saveCount) {
                throw Error(`disk write error #${saveCount}`);
            }
            const snap = layers.map(l => ({ name: l.name, visible: l.visible, text: l.textItem.contents }));
            saves.push(saveCount);
            savedSnapshots.push(snap);
        },
        MTA: {
            addBubbleText(d, grp, region, text, cfg) {
                const created = makeLayer(`${region} | ${text}`, text, true);
                layers.unshift(created);
                this._last = {
                    styleId: cfg.styleId || 'regular',
                    selection: { lines: cfg.lineCount || 1 },
                    content: text,
                };
                return created;
            },
            lastLayout() {
                return this._last;
            },
            artInpaintStrokeGroup(layer) { return opts.strokeOwner && layer.parent === group ? group : null; },
            addArtInpaintStroke(d, layer, pixels, nativeGray) {
                strokeCalls.push({ layer, nativeGray });
                if (opts.failStroke) return false;
                return true;
            },
            writeCheckpoint(file, content) {
                if (opts.failSidecar) throw Error('sidecar permission denied');
                sidecarWrites.push({ file: file.fsName, data: JSON.parse(content) });
            },
        },
    });

    vm.runInContext(relayoutAndReview, ctx);
    return { ctx, layers, group, oldLayer, rpcCalls, saves, savedSnapshots, sidecarWrites, strokeCalls };
}

// 1. Style/line-count/text relayout never sends translation_accept or approve_lettering.
{
    const env = makeRelayoutEnv({ oldName: 'B001 | Bản cũ', oldVisible: true });
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    const res = env.ctx.reviewRelayout(item, 'Bản cũ\nxuống dòng', 'run_1', '/tmp/project.json', 'shout', 2);
    assert.strictEqual(res.saved, true);
    assert.strictEqual(res.sidecarSaved, true);
    assert.strictEqual(env.rpcCalls.length, 0, 'Relayout must not call any approval RPC');
    assert.deepStrictEqual(env.saves, [1, 2]);
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0].textItem.contents, 'Bản cũ\nxuống dòng');
    assert.strictEqual(env.layers[0].visible, true);
    assert.strictEqual(env.sidecarWrites.length, 1);
    assert.strictEqual(env.sidecarWrites[0].data.regions.$B001.styleId, 'shout');
    assert.strictEqual(env.sidecarWrites[0].data.regions.$B001.lineCount, 2);
}

// 2. Failure at white stroke rolls back created layer and restores hidden old layer visibility.
{
    const env = makeRelayoutEnv({ oldVisible: false, failStroke: true });
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    assert.throws(
        () => env.ctx.reviewRelayout(item, 'Câu mới', 'run_1', '/tmp/project.json', 'regular', 0),
        /Chưa lưu file Photoshop.*viền tương phản/,
    );
    assert.strictEqual(env.saves.length, 0);
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0], env.oldLayer);
    assert.strictEqual(env.oldLayer.visible, false, 'Hidden uncleaned layer must stay hidden on rollback');
    assert.strictEqual(env.rpcCalls.length, 0);
}

// 2b. Relayout inside an existing art-inpaint stroke group: the editable-PDF path is requested,
// and an unverified stroke (missing/disabled/incorrect and not restorable) aborts before any save,
// removing only the new layer while the group still holds the original text.
{
    const env = makeRelayoutEnv({ oldVisible: true, strokeOwner: true, failStroke: true });
    env.ctx.MTA.addBubbleText = function (d, grp, region, text, cfg) {
        const created = { name: `${region} | ${text}`, visible: true, parent: grp, typename: 'ArtLayer',
            textItem: { contents: text },
            remove() { grp.layers.splice(grp.layers.indexOf(this), 1); } };
        grp.layers.unshift(created);
        this._last = { styleId: 'regular', selection: { lines: 1 }, content: text };
        return created;
    };
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    assert.throws(
        () => env.ctx.reviewRelayout(item, 'Câu mới', 'run_1', '/tmp/project.json', 'regular', 0),
        /Chưa lưu file Photoshop.*viền tương phản/,
    );
    assert.strictEqual(env.strokeCalls.length, 1);
    assert.strictEqual(env.strokeCalls[0].nativeGray, true, 'existing stroke group keeps the editable-PDF path');
    assert.strictEqual(env.saves.length, 0);
    assert.deepStrictEqual(env.layers, [env.oldLayer]);
    assert.strictEqual(env.group.removed, false, 'group that still holds the original text is kept');
    assert.strictEqual(env.oldLayer.visible, true);
}

// 3. Failure at Save #1 rolls back cleanly with zero disk writes.
{
    const env = makeRelayoutEnv({ oldVisible: true, failSaveOn: 1 });
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    assert.throws(
        () => env.ctx.reviewRelayout(item, 'Câu mới', 'run_1', '/tmp/project.json', 'regular', 0),
        /Chưa lưu file Photoshop.*disk write error #1/,
    );
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0], env.oldLayer);
    assert.strictEqual(env.oldLayer.visible, true);
    assert.strictEqual(env.sidecarWrites.length, 0);
}

// 4. Failure at Save #2 reports saved part vs reconciliation part, and retry succeeds without losing edited layer.
{
    const env = makeRelayoutEnv({ oldName: 'B001 | Câu cũ', failSaveOn: 2 });
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    assert.throws(
        () => env.ctx.reviewRelayout(item, 'Câu đã sửa', 'run_1', '/tmp/project.json', 'regular', 1),
        /Đã lưu file Photoshop ở lần 1.*lưu lần 2.*sidecar chưa cập nhật/,
    );
    assert.strictEqual(env.saves.length, 1);
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0].textItem.contents, 'Câu đã sửa', 'Edited layer must survive save #2 error');
    assert.strictEqual(env.sidecarWrites.length, 0);

    // Retry succeeds cleanly once disk is writable again.
    const retryRes = env.ctx.reviewRelayout(item, 'Câu đã sửa', 'run_1', '/tmp/project.json', 'regular', 1);
    assert.strictEqual(retryRes.saved, true);
    assert.strictEqual(retryRes.sidecarSaved, true);
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0].textItem.contents, 'Câu đã sửa');
    assert.strictEqual(env.sidecarWrites.length, 1);
    assert.strictEqual(env.rpcCalls.length, 0);
}

// 5. Failure at Sidecar write reports PDF saved + sidecar pending, and retry preserves edited layer.
{
    let failSidecar = true;
    const env = makeRelayoutEnv({ oldName: 'B001 | Câu cũ' });
    env.ctx.MTA.writeCheckpoint = (file, content) => {
        if (failSidecar) throw Error('sidecar locked');
        env.sidecarWrites.push({ file: file.fsName, data: JSON.parse(content) });
    };
    const item = { region: 'B001', segment_id: 'seg_1', file: '/tmp/001.pdf' };
    assert.throws(
        () => env.ctx.reviewRelayout(item, 'Câu đã sửa', 'run_1', '/tmp/project.json', 'regular', 0),
        /Đã lưu file Photoshop thành công.*ghi sidecar.*thất bại/,
    );
    assert.deepStrictEqual(env.saves, [1, 2]);
    assert.strictEqual(env.layers[0].textItem.contents, 'Câu đã sửa');

    failSidecar = false;
    const retryRes = env.ctx.reviewRelayout(item, 'Câu đã sửa', 'run_1', '/tmp/project.json', 'regular', 0);
    assert.strictEqual(retryRes.sidecarSaved, true);
    assert.strictEqual(env.layers.length, 1);
    assert.strictEqual(env.layers[0].textItem.contents, 'Câu đã sửa');
    assert.strictEqual(env.sidecarWrites.length, 1);
}

// 6. UI workflow: Quick Review separates Apply (layer-only) from explicit approval panel (semantic vs lettering),
//    never infers intent from identical/trimmed/cased/wrapped text, surfaces real RPC errors, and blocks cross-row copy.
function runUiScenario(scenario) {
    const dialogs = [];
    const alerts = [];
    const rpcCalls = [];
    const relayoutCalls = [];

    function makeControl(type, text, props) {
        let selection = null;
        const c = {
            type,
            text: typeof text === 'string' ? text : '',
            props: props || {},
            items: [],
            enabled: true,
            preferredSize: {},
            add(childType, _, childText, childProps) {
                if (childType === 'item') {
                    const item = { text: _, index: this.items.length };
                    this.items.push(item);
                    return item;
                }
                const child = makeControl(childType, childText, childProps);
                this._children.push(child);
                return child;
            },
            _children: [],
            removeAll() {
                this.items = [];
                selection = null;
            },
            show() {
                dialogs.push(this);
                const all = [];
                (function walk(node) {
                    all.push(node);
                    node._children.forEach(walk);
                })(this);
                const find = (t, prefix) => {
                    const found = all.find(n => n.type === t && (!prefix || n.text.startsWith(prefix)));
                    assert(found, `Missing ${t}: ${prefix}`);
                    return found;
                };
                if (this.text === 'Rà soát nhanh' && scenario.onQuickReview) {
                    scenario.onQuickReview({ dlg: this, all, find, rpcCalls, relayoutCalls, alerts });
                } else if (this.text === 'Duyệt bản dịch' && scenario.onApprovalDialog) {
                    scenario.onApprovalDialog({ dlg: this, all, find, rpcCalls, relayoutCalls, alerts });
                }
            },
        };
        Object.defineProperty(c, 'selection', {
            get() { return selection; },
            set(v) { selection = typeof v === 'number' ? this.items[v] : v; },
        });
        if (Array.isArray(text)) text.forEach(t => c.add('item', t));
        return c;
    }

    const projectData = {
        pages: [{
            page_id: '001.jpg',
            segments: [
                { id: 'seg_1', jp: 'おはよう' },
                { id: 'seg_2', jp: 'ありがとう' },
            ],
        }],
        runs: [{
            id: 'run1',
            groups: [{
                id: 'g1',
                results: [
                    {
                        id: 'seg_1',
                        status: 'needs_review',
                        flags: [],
                        semantic_translation: 'Chào buổi sáng',
                        lettering_translation: 'Chào sáng',
                        lettering_status: 'human_approved',
                    },
                    {
                        id: 'seg_2',
                        status: 'needs_review',
                        flags: [],
                        semantic_translation: 'Cảm ơn nhiều',
                        lettering_translation: '',
                    },
                ],
            }],
        }],
    };

    const saves = [];
    const sidecarWrites = [];
    const layers = [];
    const group = { typename: 'LayerSet', name: 'TYPESET', layers };
    function makeLayer(name, text, visible = true) {
        return {
            name,
            visible,
            parent: group,
            typename: 'ArtLayer',
            textItem: { contents: text },
            remove() {
                const idx = layers.indexOf(this);
                if (idx >= 0) layers.splice(idx, 1);
            },
        };
    }
    layers.push(makeLayer('B001 | Cảm ơn nhiều', 'Cảm ơn nhiều', true));
    const doc = { name: '001.pdf', width: { as: () => 960 }, layers: [group] };

    const ctx = vm.createContext({
        Window: function (type, text) { return makeControl(type, text); },
        File: function (p) { this.fsName = p; this.exists = p.endsWith('.lettering.json'); },
        alert(msg) { alerts.push(String(msg)); },
        outputFolder: { fsName: '/out' },
        reviewDoc: null,
        latestDraftLog: () => ({ fsName: '/out/log.json' }),
        selectedStyleProfile: () => null,
        reviewContext(item, id) {
            const currentLayer = layers.find(l => l.name.indexOf(item.region + ' |') >= 0);
            assert(currentLayer, 'Missing current layer in UI scenario');
            return {
                at: { doc, text: currentLayer },
                old: currentLayer,
                group,
                region: { id: item.region },
                options: { styleId: id || null },
                sidecar: { fsName: '/out/001.pdf.lettering.json' },
                snapshot: { schema: 1, options: {}, regions: {} },
            };
        },
        reviewSave() {
            saves.push(layers.map(l => ({ name: l.name, visible: l.visible, text: l.textItem.contents })));
        },
        rpc(payload) {
            rpcCalls.push(payload);
            if (payload.operation === 'review_queue') {
                return {
                    run_id: 'run1',
                    items: [{
                        key: 'k1',
                        page: 1,
                        region: 'B001',
                        segment_id: 'seg_2',
                        file: '/out/001.pdf',
                        vi: 'Cảm ơn nhiều',
                        jp: 'ありがとう',
                        reasons: ['overflow'],
                        severity: 'fix',
                    }],
                };
            }
            if (payload.operation === 'translation_load') {
                return JSON.parse(JSON.stringify(projectData));
            }
            if (scenario.rpcHandler) return scenario.rpcHandler(payload);
            return { status: 'completed', data: {} };
        },
        MTA: {
            read: file => file.fsName.endsWith('.lettering.json')
                ? JSON.stringify({ schema: 1, options: {}, regions: { $B001: { styleId: null, text: 'Cảm ơn nhiều' } } })
                : JSON.stringify({ project: '/out/project.json', run_id: 'run1' }),
            suggestLayouts: () => [{ text: 'Cảm ơn\nnhiều', size: 18, lines: 2 }],
            addBubbleText(d, grp, region, text, cfg) {
                const created = makeLayer(`${region} | ${text}`, text, true);
                layers.unshift(created);
                relayoutCalls.push({ region: region.id, text, styleId: cfg.styleId, lineCount: cfg.lineCount });
                this._last = { styleId: cfg.styleId || null, selection: { lines: cfg.lineCount || 1 }, content: text };
                return created;
            },
            lastLayout() { return this._last; },
            addWhiteStroke: () => true,
            writeCheckpoint(file, content) { sidecarWrites.push({ file: file.fsName, data: JSON.parse(content) }); },
        },
    });
    for (const f of ['scripts/json.jsxinc', 'scripts/lettering_styles.jsxinc']) {
        vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
    }
    vm.runInContext(relayoutAndReview + "\nopenReview('/out/project.json');", ctx);
    return { dialogs, alerts, rpcCalls, relayoutCalls, saves, sidecarWrites, layers };
}

// 6a. Apply only updates layer; opening approval dialog focuses exact segment seg_2, does NOT auto-overwrite boxes,
//     and explicit lettering approval calls ONLY translation_approve_lettering.
{
    let approvedLetteringChecked = false;
    const out = runUiScenario({
        onQuickReview({ find, all, rpcCalls, relayoutCalls }) {
            find('button', 'Áp dụng lời sửa').onClick();
            assert.strictEqual(relayoutCalls.length, 1);
            // Only review_queue was called so far — zero approval RPCs!
            assert.deepStrictEqual(rpcCalls.map(r => r.operation), ['review_queue']);
            const msg = all.filter(c => c.type === 'statictext').slice(-1)[0];
            assert(msg.text.includes('Trạng thái duyệt trong project chưa đổi'));
            find('button', 'Mở duyệt câu…').onClick();
        },
        onApprovalDialog({ all, find, rpcCalls }) {
            const list = find('listbox');
            assert.strictEqual(list.selection.index, 1, 'Must pre-select exact segment seg_2 without searching');
            const editboxes = all.filter(c => c.type === 'edittext');
            // Order: jp (0), layerRef (1), vi (2), lettering (3), score (4)
            assert.strictEqual(editboxes[1].text, 'Cảm ơn nhiều', 'Layer text shown read-only for reference');
            assert.strictEqual(editboxes[2].text, 'Cảm ơn nhiều');
            assert.strictEqual(editboxes[3].text, '', 'Must not silently copy layer text into lettering box');

            // Switching to seg_1 disables cross-segment copy buttons.
            list.selection = 0;
            list.onChange();
            assert.strictEqual(find('button', 'Chép chữ layer vào bản dịch nghĩa').enabled, false);
            assert.strictEqual(find('button', 'Chép chữ layer vào bản rút gọn').enabled, false);

            // Switch back to seg_2, explicitly copy to lettering box, and explicitly approve lettering.
            list.selection = 1;
            list.onChange();
            assert.strictEqual(find('button', 'Chép chữ layer vào bản rút gọn').enabled, true);
            find('button', 'Chép chữ layer vào bản rút gọn').onClick();
            assert.strictEqual(editboxes[3].text, 'Cảm ơn nhiều');
            find('button', 'Duyệt bản rút gọn').onClick();
            approvedLetteringChecked = true;
            assert.deepStrictEqual(
                rpcCalls.filter(r => r.operation !== 'review_queue' && r.operation !== 'translation_load').map(r => r.operation),
                ['translation_approve_lettering'],
            );
        },
    });
    assert(approvedLetteringChecked);
    assert.strictEqual(out.rpcCalls.some(r => r.operation === 'translation_accept'), false);
}

// 6b. Explicit semantic approval surfaces real stale/profile RPC error (never swallowed) and does not mutate UI row.
{
    let errorChecked = false;
    const out = runUiScenario({
        rpcHandler(payload) {
            if (payload.operation === 'translation_accept') {
                throw Error('Bản dịch không khớp revision nguồn');
            }
            return { status: 'completed', data: {} };
        },
        onQuickReview({ find }) {
            find('button', 'Áp dụng lời sửa').onClick();
            find('button', 'Mở duyệt câu…').onClick();
        },
        onApprovalDialog({ find, alerts }) {
            const list = find('listbox');
            const beforeText = list.selection.text;
            find('button', 'Lưu và xác nhận câu').onClick();
            assert.strictEqual(list.selection.text, beforeText, 'Failed approval must not mark row approved');
            assert.strictEqual(alerts.length, 1);
            assert(alerts[0].includes('File Photoshop vẫn giữ layer đã lưu'), 'Must clarify Photoshop file is already saved');
            assert(alerts[0].includes('Bản dịch không khớp revision nguồn'), 'Must surface real backend error');
            errorChecked = true;
        },
    });
    assert(errorChecked);
    assert.strictEqual(out.alerts.length, 1);
}

console.log('H0 review intent separation, failure-point rollback/reconciliation and explicit approval wiring PASS');
