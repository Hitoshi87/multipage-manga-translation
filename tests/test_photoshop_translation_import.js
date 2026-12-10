const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const jsx = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
const start = jsx.indexOf('        openText.onClick = function ()');
const end = jsx.indexOf('        importResult.onClick', start);
assert(start >= 0 && end > start);
assert(jsx.includes("'Mở TXT/DOCX/XLSX'"));

for (const os of ['Macintosh', 'Windows']) {
    const calls = [];
    const filePath = '/sandbox/Trang 01.XLSX';
    const folderPath = '/sandbox/Bản dịch';
    let cancelled = false;
    function Folder() {}
    Folder.selectDialog = label => {
        assert(label.includes('TXT/DOCX/XLSX'));
        return cancelled ? null : {fsName: folderPath};
    };
    const ctx = {
        $: {os}, Folder, openText: {}, openTranslations: {}, translation: {},
        File: {openDialog(label, filter) {
            assert(label.includes('TXT/DOCX/XLSX'));
            if (os === 'Windows') assert(filter.endsWith('*.txt;*.docx;*.xlsx'));
            else {
                assert(filter(new Folder()));
                for (const name of ['a.TXT', 'b.docx', 'c.XLSX']) assert(filter({name}));
                assert(!filter({name: 'c.xlsx.bak'}));
            }
            return cancelled ? null : {fsName: filePath};
        }},
        run: fn => fn(), tick: () => {},
        rpc(request) {
            calls.push([request.operation, request.path]);
            return {text: 'Lời thoại XLSX', files: ['01.xlsx']};
        }
    };
    vm.runInNewContext(jsx.slice(start, end), ctx);
    ctx.openText.onClick();
    ctx.openTranslations.onClick();
    assert.strictEqual(ctx.translation.text, 'Lời thoại XLSX');
    cancelled = true;
    ctx.openText.onClick();
    ctx.openTranslations.onClick();
    assert.deepStrictEqual(calls, [['import', filePath], ['import', folderPath]]);
}
console.log('Photoshop TXT/DOCX/XLSX import dialog and RPC routing PASS');
