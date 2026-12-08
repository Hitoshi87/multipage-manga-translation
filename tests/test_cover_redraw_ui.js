const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('scripts/redraw_tools.jsxinc', 'utf8');

function exercise({selection = true, choice = 1, fail = false, changed = true} = {}) {
    const request = [], layers = [], history = [], removed = [];
    const patchDoc = {close() { this.closed = true; }};
    const unit = value => ({as: unit => { assert.strictEqual(unit, 'px'); return value; }});
    const previous = () => {};
    const saved = {old: true};
    const doc = {
        width: unit(200), height: unit(120), activeHistoryState: saved,
        selection: {get bounds() {
            if (!selection) throw Error('missing selection');
            return [-0.1, 18.6, 87.2, 60.8].map(unit);
        }},
        suspendHistory(label, action) {
            history.push(label);
            this.activeHistoryState = {redraw: true};
            vm.runInContext(action, context);
        }
    };
    const context = vm.createContext({
        app: {open() {return patchDoc;}}, SaveOptions: {DONOTSAVECHANGES: 1}, root: {fsName: '/root'}, $: {global: {MTAApplyCoverRedraw: previous}},
        coverRedraw: {}, tick() {}, run(fn) { fn(); }, selectedDoc() { return doc; }, state: saved,
        File: function (name) { this.remove = () => removed.push(name); },
        Window: function () {
            this.add = () => this;
            this.show = () => choice;
        },
        MTA: {
            unique() { return 'job'; },
            mkdir(fsName) { return {fsName, remove() { removed.push(fsName); }}; },
            snapshot(target, folder) { assert.strictEqual(target, doc); return {fsName: folder.fsName + '/input.png'}; },
            duplicateOverlay(target, image, name) {
                assert.strictEqual(target, doc);
                assert.strictEqual(image, patchDoc);
                assert.strictEqual(image.closed, undefined);
                if (fail) throw Error('failed layer');
                layers.push({name});
            }
        },
        rpc(payload) {
            request.push(JSON.parse(JSON.stringify(payload)));
            return {changed_pixels: changed ? 93 : 0, preview: 'preview.png', overlay: 'overlay.png'};
        }
    });
    vm.runInContext(source, context);
    context.MTARedrawTools.install({...context, coverButton: context.coverRedraw, titleButton: {},
        invalidate() { context.state = null; }});
    if (!selection || fail) {
        assert.throws(context.coverRedraw.onClick, selection ? /failed layer/ : /Rectangular Marquee/);
        assert.strictEqual(doc.activeHistoryState, saved);
    } else context.coverRedraw.onClick();
    assert.strictEqual(context.$.global.MTAApplyCoverRedraw, previous);
    assert.strictEqual(removed.length, selection ? 4 : 0);
    assert.strictEqual(!!patchDoc.closed, selection && choice === 1 && changed);
    assert.strictEqual(context.state, layers.length ? null : saved);
    return {request, history, layers};
}
const done = exercise();
assert.deepStrictEqual(done.request[0].bounds, [0, 18, 88, 61]);
assert.strictEqual(done.request[0].operation, 'cover_redraw');
assert.strictEqual(done.layers.length, 1);
assert.deepStrictEqual(done.history, ['Redraw chữ bìa']);
for (const options of [{selection: false}, {choice: 2}, {changed: false}, {fail: true}]) {
    assert.strictEqual(exercise(options).layers.length, 0);
}
console.log('Cover redraw: Marquee pixels, preview, single history entry, cancel and rollback PASS');
