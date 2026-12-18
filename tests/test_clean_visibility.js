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
