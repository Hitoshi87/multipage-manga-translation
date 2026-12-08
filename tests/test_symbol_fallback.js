const assert = require('node:assert');
const fs = require('node:fs');
const vm = require('node:vm');

const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);

const norm = v => JSON.parse(JSON.stringify(v));
assert.deepStrictEqual(norm(ctx.MTA.findSymbolRuns('Xin chào')), []);
assert.deepStrictEqual(norm(ctx.MTA.findSymbolRuns('Thích quá ♡♪!')), [[10, 12]]);
assert.deepStrictEqual(norm(ctx.MTA.findSymbolRuns('★ Tuyệt vời ♥')), [[0, 1], [12, 13]]);
console.log('Symbol glyph fallback runs PASS');
