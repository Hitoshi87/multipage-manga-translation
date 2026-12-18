const assert = require('assert');
const fs = require('fs');
const renderer = fs.readFileSync('scripts/chapter_export.jsxinc', 'utf8');
const vm = require('vm');

const core = fs.readFileSync('scripts/core.jsxinc', 'utf8');
const script = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
const hide = core.slice(core.indexOf('    function hideUncleanedText('), core.indexOf('    function saveCopy('));
const owner = core.slice(core.indexOf('    var artStrokeGroupName'), core.indexOf('    function hasLayerEffects('));
const build = script.slice(script.indexOf('        function build('), script.indexOf('        // Shared volume pipeline:'));
let lastLayout;
const context = {
    app: {}, ElementPlacement: { INSIDE: 1 },
    tick: () => true, options: () => ({ fonts: { dialogue: 'font' } }),
    alreadyClean: { value: false }, savePsd: { value: false }, savePdf: { value: true },
    pdfLayers: { value: true }, png: { value: false }, jpg: { value: false },
    outputFolder: {}, colorModeIndex: () => 0, SaveOptions: { DONOTSAVECHANGES: 0 },
    prepareClean: () => ({ applied: ['B002', 'B003'], skipped: ['B001'],
        ink_clipped_ids: ['B003'], experimental: true }),
    MTA: {
        unmappedTranslations: () => [], resolveTextRole: () => 'dialogue',
        addOverlay() {}, layoutFlags: () => [{ id: 'B001', flags: ['at_min_size'] }],
        addBubbleText(doc, group, region) {
            let name = region.id;
            const layer = { id: region.id, visible: true, parent: group,
                get name() { return name; },
                set name(value) {
                    name = value;
                    // Photoshop revealed B001 when the layout review label was added.
                    if (value.startsWith('[RÀ SOÁT CHỮ:')) this.visible = true;
                },
                move(parent) { this.parent = parent; this.visible = true; } };
            doc.text.push(layer);
            lastLayout = { id: region.id };
            return layer;
        },
        lastLayout: () => lastLayout, cleanResultSummary: () => '',
        saveCopy(doc) {
            const [blocked, ok, clipped] = doc.text;
            for (const layer of [blocked, clipped]) {
                assert.strictEqual(layer.visible, false);
                assert.strictEqual(layer.parent.visible, false);
                assert.match(layer.name, /CẦN CLEAN.*CHỮ ẨN/);
            }
            assert.strictEqual(ok.visible, true);
            assert.strictEqual(ok.parent.visible, true);
            return { fsName: '/out/page.pdf' };
        }
    },
    state: {
        draft: true, visibleFallback: true,
        data: { regions: [{ id: 'B001' }, { id: 'B002' }, { id: 'B003' }] },
        mapping: [{ id: 'B001', translation: 'Cần clean' }, { id: 'B002', translation: 'Đã clean' },
            { id: 'B003', translation: 'Còn nét mực' }],
        doc: { name: 'page.jpg', duplicate() {
            return { text: [], layerSets: { add: () => ({ visible: true }) }, close() {} };
        } }
    }
};
vm.createContext(context);
vm.runInContext(owner + hide + renderer + build + '\nMTA.hideUncleanedText = hideUncleanedText; build(state, false, true, false);', context);
assert.deepStrictEqual(Array.from(context.state.manualText), ['B001', 'B003']);

const order = [];
context.prepareClean = () => ({applied: [], skipped: []});
context.MTA.saveCopy = (copy, folder, name, options, kind, files) => {
    order.push('save');
    files.pdf = '/out/page.pdf';
    return {fsName: files.pdf};
};
context.MTA.writeCheckpoint = () => order.push('sidecar');
context.MTA.verifyChapterOutput = (path, expected, width, height, editable) => {
    order.push('reopen');
    assert.strictEqual(path, '/out/page.pdf');
    assert.strictEqual(expected.length, 0);
    assert.deepStrictEqual([width, height, editable], [200, 400, true]);
    return {width, height, editable, layers:{}};
};
context.File = function(path) { this.fsName = path; };
context.MJSON = JSON;
context.state = {
    chapterIntegrity: true, mapping: [], data: {regions: []},
    doc: {name: 'page.jpg', duplicate() {
        return {width: {as: () => 200}, height: {as: () => 400},
            layerSets: {add: () => ({})}, close() { order.push('close working copy'); }};
    }},
};
vm.runInContext('build(state, false, true, false)', context);
assert.deepStrictEqual(order, ['save', 'sidecar', 'close working copy', 'reopen']);
assert.deepStrictEqual(context.state.nativeVerified.pdf, {width:200, height:400, editable:true, layers:{}});

// Painted review_ids (1107 and pale-edge clipped) stay visible with [CẦN DUYỆT CLEAN],
// while guarded 1107 regions, unpainted review_ids, and ink_clipped_ids stay hidden.
context.prepareClean = () => ({
    applied: [],
    skipped: ['B001', 'B002', 'B003', 'B004', 'B005', 'B006'],
    review_ids: ['B001', 'B002', 'B003', 'B004', 'B005', 'B006'],
    ink_clipped_ids: ['B006'],
    skip_reason_codes: {
        B001: '1107_REVIEW_FLAT_TEXT_BACKGROUND_FIELD',
        B003: '1107_HIGHRES_PROTECTED',
        B004: '1107_ROLE_GUARD_BANNER_BOX',
        B005: '1107_REVIEW_NO_UNIQUE_TEXT_OWNER',
    },
    layer_split: 'regions',
    region_layers: [
        { id: 'B001', pixels: 4200, file: '/tmp/b1.png', x: 0, y: 0, w: 60, h: 70 },
        { id: 'B002', pixels: 1800, file: '/tmp/b2.png', x: 0, y: 0, w: 30, h: 60 },
        { id: 'B003', pixels: 120, file: '/tmp/b3.png', x: 0, y: 0, w: 12, h: 10 },
        { id: 'B004', pixels: 50, file: '/tmp/b4.png', x: 0, y: 0, w: 10, h: 5 },
        { id: 'B006', pixels: 900, file: '/tmp/b6.png', x: 0, y: 0, w: 30, h: 30 },
    ],
    experimental: true,
    full_page: true,
    mask_pixels: 7070,
});
context.MTA.addRegionOverlays = () => 5;
context.MTA.layoutFlags = () => [];
context.MTA.saveCopy = (doc) => {
    const byId = Object.fromEntries(doc.text.map(l => [l.id, l]));
    for (const id of ['B001', 'B002']) {
        assert.strictEqual(byId[id].visible, true, `${id} should remain visible`);
        assert.match(byId[id].name, /\[CẦN DUYỆT CLEAN\]/);
        assert.doesNotMatch(byId[id].name, /CHỮ ẨN/);
    }
    for (const id of ['B003', 'B004', 'B005', 'B006']) {
        assert.strictEqual(byId[id].visible, false, `${id} must stay hidden`);
        assert.match(byId[id].name, /CẦN CLEAN.*CHỮ ẨN/);
    }
    return { fsName: '/out/1107.pdf' };
};
context.state = {
    draft: true, visibleFallback: true,
    data: { regions: ['B001', 'B002', 'B003', 'B004', 'B005', 'B006'].map(id => ({ id })) },
    mapping: ['B001', 'B002', 'B003', 'B004', 'B005', 'B006'].map(id => ({ id, translation: `Text ${id}` })),
    doc: { name: '1107.jpg', duplicate() {
        return { text: [], layerSets: { add: () => ({ visible: true }) }, close() {} };
    } },
};
vm.runInContext('build(state, false, true, false)', context);
assert.deepStrictEqual(Array.from(context.state.cleanReview), ['B001', 'B002']);
assert.deepStrictEqual(Array.from(context.state.manualText), ['B003', 'B004', 'B005', 'B006']);

// Single-overlay fallback uses painted_ids rather than assuming every review_id was painted.
context.prepareClean = () => ({
    applied: [],
    skipped: ['B001', 'B002'],
    review_ids: ['B001', 'B002'],
    painted_ids: ['B001'],
    skip_reason_codes: { B001: '1107_REVIEW_FLAT_TEXT_BACKGROUND_FIELD', B002: '1107_REVIEW_NO_UNIQUE_TEXT_OWNER' },
    layer_split: 'single',
    full_page: true,
    mask_pixels: 5000,
    overlay: '/tmp/overlay.png',
});
context.MTA.saveCopy = (doc) => {
    const byId = Object.fromEntries(doc.text.map(l => [l.id, l]));
    assert.strictEqual(byId.B001.visible, true);
    assert.strictEqual(byId.B002.visible, false);
    return { fsName: '/out/single.pdf' };
};
context.state = {
    draft: true, visibleFallback: true,
    data: { regions: [{ id: 'B001' }, { id: 'B002' }] },
    mapping: [{ id: 'B001', translation: 'A' }, { id: 'B002', translation: 'B' }],
    doc: { name: 'single.jpg', duplicate() {
        return { text: [], layerSets: { add: () => ({ visible: true }) }, close() {} };
    } },
};
vm.runInContext('build(state, false, true, false)', context);
assert.deepStrictEqual(Array.from(context.state.cleanReview), ['B001']);
assert.deepStrictEqual(Array.from(context.state.manualText), ['B002']);
