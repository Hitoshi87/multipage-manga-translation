const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('scripts/redraw_tools.jsxinc', 'utf8');

function exercise(choice, found = {contours: [[[11, 25], [15, 25], [15, 30]]], paper: 252}) {
    const requests = [], redraws = [], removed = [], prepared = [];
    const px = n => ({as: () => n});
    const doc = {selection: {bounds: [1.25, 20.3, 108.7, 199.2].map(px)}, width: px(100), height: px(220)};
    const context = vm.createContext({
        doc, app: {}, root: {fsName: '/tool'}, titleRedraw: {}, state: 'existing',
        run: fn => fn(), tick() {}, selectedDoc: () => doc, alert() {}, win: {close() {}},
        Window: function () { this.add = () => ({add: () => ({})}); this.show = () => choice; },
        rpc(arg) { requests.push(JSON.parse(JSON.stringify(arg))); return found; },
        MTA: {
            unique: () => 'job', mkdir: fsName => ({fsName, remove() { removed.push('folder'); }}),
            snapshot: () => ({fsName: '/tool/input.png', remove() { removed.push('input'); }}),
            prepareTitleRemove(target) {
                assert.strictEqual(target, doc);
                prepared.push(true);
            },
            redrawTitleSelection(target, contours, paper) {
                assert.strictEqual(target, doc);
                redraws.push({contours, paper});
            }
        }
    });
    vm.runInContext(source, context);
    context.MTARedrawTools.install({...context, coverButton: {}, titleButton: context.titleRedraw,
        invalidate() { context.state = null; }, closeWindow() { context.win.close(); }});
    context.titleRedraw.onClick();
    return {requests, redraws, removed, prepared, state: context.state};
}
const exact = exercise(1);
assert.deepStrictEqual(exact.redraws, [{contours: null, paper: null}]);
assert.deepStrictEqual(exact.requests, []);
const filtered = exercise(2);
assert.deepStrictEqual(filtered.requests[0].bounds, [1, 20, 100, 200]);
assert.strictEqual(filtered.requests[0].operation, 'title_contours');
assert.strictEqual(filtered.redraws[0].paper, 252);
assert.deepStrictEqual(filtered.removed, ['input', 'folder']);
assert.strictEqual(filtered.state, null);
assert.deepStrictEqual(exercise(2, {contours: []}).redraws, []);
assert.deepStrictEqual(exercise(0).redraws, []);
const remove = exercise(3);
assert.deepStrictEqual(remove.prepared, [true]);
assert.deepStrictEqual(remove.requests, []);
assert.deepStrictEqual(remove.redraws, []);
assert.strictEqual(remove.state, null);
console.log('Title redraw: exact selection, pixel bounds, filtering, safe decline and cancel PASS');
