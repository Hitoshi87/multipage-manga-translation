const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const memSrc = fs.readFileSync('scripts/series_memory.jsxinc', 'utf8');
const mainSrc = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');

// Both files parse cleanly as plain JS (no ES6 syntax errors beyond directives).
new Function(memSrc.replace(/^#.*$/gm, ''));
new Function(mainSrc.replace(/^#.*$/gm, ''));

// Test MTAMemory preserves series_root and allow_unverified_context on save.
function runMemoryDialog(initial, mutate) {
  const controls = {};
  const dropdowns = [];
  const checkboxes = [];
  const buttons = {};
  function makeControl(type, label) {
    let sel = null;
    const c = {
      type, text: typeof label === 'string' ? label : '', value: false, enabled: true,
      items: [], preferredSize: [],
      add(t, _, lbl) {
        if (t === 'item') {
          const item = { text: lbl, index: this.items.length };
          this.items.push(item);
          return item;
        }
        return makeControl(t, lbl);
      },
      removeAll() { this.items = []; sel = null; },
    };
    Object.defineProperty(c, 'selection', {
      get() { return sel; },
      set(v) { sel = typeof v === 'number' ? this.items[v] : v; },
    });
    if (Array.isArray(label)) label.forEach(x => c.add('item', x));
    if (type === 'dropdownlist') dropdowns.push(c);
    if (type === 'checkbox') checkboxes.push(c);
    if (type === 'button') buttons[label] = c;
    return c;
  }
  const win = makeControl('dialog', 'Series Memory');
  win.close = () => {};
  win.show = () => {
    if (mutate) mutate({ dropdowns, checkboxes, buttons });
    buttons['Bật cho lượt mới'].onClick();
    return 1;
  };
  const ctx = {
    Window: function () { return win; },
    File: function (p) { this.fsName = p; this.name = p.split('/').pop(); },
    MJSON: JSON,
    decodeURI,
    confirm: () => true,
    prompt: () => null,
  };
  vm.createContext(ctx);
  vm.runInContext(memSrc, ctx);
  const rpc = () => ({
    scope: { series: 'Chef', edition: 'ja', order_revision: 'v1' },
    facts: [], pages: [], revision: 'r1', source_count: 0, counts: {},
  });
  return ctx.MTAMemory.open('/workspace/Vol35/project.json', initial, rpc, 'Chef');
}

const preserved = runMemoryDialog({
  binding: 'vol35.memory.json', database: 'series-memory.sqlite3',
  series_root: '..', allow_unverified_context: false,
});
assert.strictEqual(preserved.series_root, '..');
assert.strictEqual(preserved.allow_unverified_context, false);

const toggled = runMemoryDialog({
  binding: 'vol35.memory.json', database: 'series-memory.sqlite3',
}, ({ dropdowns, checkboxes }) => {
  // First dropdown is seriesRoot (['.', '..', '../..']).
  dropdowns[0].selection = 2;
  const draftBox = checkboxes.find(c => c.text.includes('Chế độ nháp'));
  assert(draftBox, 'allowDraft checkbox must exist');
  assert.strictEqual(draftBox.value, true, 'allowDraft defaults to true');
});
assert.strictEqual(toggled.series_root, '../..');
assert.strictEqual(toggled.allow_unverified_context, true);

// Test easyEngine prefers 1107 -> art_draft -> baseline.
const easyEngineSlice = mainSrc.slice(
  mainSrc.indexOf('        function easyEngineById('),
  mainSrc.indexOf('        function easyProfile(')
);
const eCtx = {
  engines: [
    { id: 'baseline', version: 'baseline-1', label: 'Baseline', ready: true },
    { id: '1107', version: '1107-shadow-0.5', label: '1107', ready: true },
    { id: 'art_draft', version: 'art-draft-0.1', label: 'Art', ready: true },
  ],
  easyEngineChoice: { selection: { index: 0 } },
  confirm: () => true,
};
vm.createContext(eCtx);
vm.runInContext(easyEngineSlice, eCtx);
assert.strictEqual(eCtx.easyEngine().id, '1107');
eCtx.engines[1].ready = false;
assert.strictEqual(eCtx.easyEngine().id, 'art_draft');
eCtx.engines[2].ready = false;
assert.strictEqual(eCtx.easyEngine().id, 'baseline');

// Test loadEngines upgrades default detailChoice 1 -> 3 when koharu_highres is ready.
const loadSlice = mainSrc.slice(
  mainSrc.indexOf('        function loadEngines()'),
  mainSrc.indexOf('        engineChoice.onChange=')
);
const lCtx = {
  rpc: () => ({
    engines: [{ id: 'baseline', version: '1', label: 'B', ready: true }],
    default: 'baseline',
    ui_features: { scan_ai: { ready: true }, koharu_highres: { ready: true }, magi: { ready: false } },
  }),
  featureReady(n) { return !!(lCtx.uiFeatures[n] && lCtx.uiFeatures[n].ready); },
  engines: [], uiFeatures: {}, aiDetector: { value: true }, magiOrder: { value: false },
  detailChoice: { selection: { index: 1 } },
  engineChoice: { removeAll() {}, add() {}, selection: null },
  status: {},
};
vm.createContext(lCtx);
vm.runInContext(loadSlice, lCtx);
lCtx.loadEngines();
assert.strictEqual(lCtx.detailChoice.selection, 3);

// Stale hardcoded deepseek-v4.1-flash-1017 model ID removed from easyModelName default.
assert(!mainSrc.includes('deepseek-v4.1-flash-1017'));

console.log('Series Memory UI + Tab Auto defaults PASS');
