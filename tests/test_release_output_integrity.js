const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const jsx = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
const core = fs.readFileSync('scripts/core.jsxinc', 'utf8');
const scope = {};
vm.createContext(scope);
vm.runInContext(jsx.slice(jsx.indexOf('        function chapterMappingIssue('),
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

const doc = {width: {as: () => 100}, height: {as: () => 100}, layers: [], close() {}};
const original = {};
const verify = {
    File: function(path) { this.name = path; },
    validOutput: () => true,
    SaveOptions: {DONOTSAVECHANGES: 0}, LayerKind: {TEXT: 'text'},
    app: {activeDocument: original, open: () => doc},
};
vm.createContext(verify);
vm.runInContext(core.slice(core.indexOf('    function verifyChapterOutput('), core.indexOf('    function saveCopy(')), verify);
const expected = [{name: '[MMT B001] Test', visible: true, text: 'Dòng 1\nDòng 2'}];
doc.layers = [{name: expected[0].name, kind: 'text', visible: true, textItem: {contents: 'Dòng 1\rDòng 2'}}];
verify.verifyChapterOutput('page.pdf', expected, 100, 100, true);
assert.strictEqual(verify.app.activeDocument, original);
doc.layers[0].visible = false;
assert.throws(() => verify.verifyChapterOutput('page.pdf', expected, 100, 100, true), /không khớp/);
doc.layers = [];
assert.throws(() => verify.verifyChapterOutput('page.pdf', expected, 100, 100, true), /Thiếu layer chữ/);
assert.throws(() => verify.verifyChapterOutput('page.pdf', [], 80, 100, false), /Kích thước/);
console.log('Chapter region identity and native layer verification contracts PASS');
