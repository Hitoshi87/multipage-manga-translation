const assert = require('assert');
const fs = require('fs');
const renderer = fs.readFileSync('scripts/chapter_export.jsxinc', 'utf8');
const vm = require('vm');

const jsx = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
const core = fs.readFileSync('scripts/core.jsxinc', 'utf8');
const scope = {};
vm.createContext(scope);
vm.runInContext(renderer + jsx.slice(jsx.indexOf('        function chapterMappingIssue('),
    jsx.indexOf('        function cleanupChapterStage(')), scope);

function mapping(required, ids) {
    return JSON.stringify({
        required_regions: required, integrity_revision: 'revision',
        mapping: ids.map(id => ({id, translation: 'Ví dụ', display: 'Ví dụ'}))
    });
}
function issue(required, ids) {
    return vm.runInContext('chapterMappingIssue(JSON.parse(' + JSON.stringify(mapping(required, ids)) + '))', scope);
}
assert.strictEqual(issue(['B001'], []), 'mapping_incomplete');
assert.strictEqual(issue(['B001'], ['B002']), 'mapping_unexpected_region');
assert.strictEqual(issue(['B001', 'B002'], ['B001', 'B001']), 'mapping_duplicate_region');
assert.strictEqual(issue(['B001'], ['B001']), null);
assert.strictEqual(issue([], []), null);

function File() { this.remove = () => { this.removed = true; }; }
const exported = new File();
const userEdit = new File();
const scratch = {exists: true, getFiles: () => [exported],
    remove() { this.exists = false; }};
const start = jsx.indexOf('for(var bx=0;bx<order.length;bx++)');
const barrierEnd = jsx.indexOf('var d=null,owned=false;', start);
assert(start >= 0 && barrierEnd > start);
const recovery = { File, order:[0,1], cfg:{label:''}, published:[],
    tick: () => recovery.published.length === 0,
    scratch, userEdit };
vm.createContext(recovery);
vm.runInContext(renderer + jsx.slice(jsx.indexOf('        function cleanupChapterStage('),
    jsx.indexOf('        function build(')), recovery);
assert.throws(() => vm.runInContext(jsx.slice(start, barrierEnd) +
    'try { published.push(bi); } finally { cleanupChapterStage(scratch); }}', recovery), /Đã hủy/);
assert.deepStrictEqual(recovery.published, [0]);
assert(exported.removed && !scratch.exists && !userEdit.removed);
recovery.cleanupChapterStage(scratch);  // Idempotent after a retry.

const doc = {width: {as: () => 100}, height: {as: () => 100}, layers: [], close() {}};
const original = {};
const verify = {
    File: function(path) { this.name = path; this.length = 1234; },
    validOutput: () => true,
    SaveOptions: {DONOTSAVECHANGES: 0}, LayerKind: {TEXT: 'text'},
    app: {activeDocument: original, open: () => doc},
};
vm.createContext(verify);
vm.runInContext(core.slice(core.indexOf('    function verifyChapterOutput('), core.indexOf('    function saveCopy(')), verify);
const expected = [{id: 'B001', name: '[MMT B001] Test', visible: true, text: 'Dòng 1\nDòng 2'}];
doc.layers = [{name: expected[0].name, kind: 'text', visible: true, textItem: {contents: 'Dòng 1\rDòng 2'}}];
const proof = verify.verifyChapterOutput('page.pdf', expected, 100, 100, true);
assert.deepStrictEqual(JSON.parse(JSON.stringify(proof)), {editable:true, bytes:1234, width:100, height:100,
    layers:{$B001:{visible:true, text:'Dòng 1\nDòng 2'}}});
assert.strictEqual(verify.app.activeDocument, original);
doc.layers[0].visible = false;
assert.throws(() => verify.verifyChapterOutput('page.pdf', expected, 100, 100, true), /không khớp/);
const hidden = [{...expected[0], visible: false}];
assert.strictEqual(verify.verifyChapterOutput('page.pdf', hidden, 100, 100, true, true).layers.$B001.visible, false);
assert.throws(() => verify.verifyChapterOutput('page.pdf', hidden, 100, 100, true), /không khớp/);
doc.layers = [];
const flat = verify.verifyChapterOutput('page.pdf', expected, 100, 100, false);
assert.strictEqual(flat.editable, false);
assert.deepStrictEqual(Object.keys(flat.layers), []);
assert.throws(() => verify.verifyChapterOutput('page.pdf', expected, 100, 100, true), /Thiếu layer chữ/);
assert.throws(() => verify.verifyChapterOutput('page.pdf', [], 80, 100, false), /Kích thước/);
console.log('Chapter region identity and native layer verification contracts PASS');
