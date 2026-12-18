const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const existing = new Set();
function File(path) {
  this.fsName = path;
  const parts = String(path).split('/');
  this.name = parts[parts.length - 1];
}
File.prototype.remove = function () { existing.delete(this.fsName); return true; };
File.prototype.copy = function (dest) { existing.add(dest); return true; };
Object.defineProperty(File.prototype, 'exists', {get() { return existing.has(this.fsName); }});
function Folder(path) { this.fsName = path; this.exists = true; }
Folder.temp = new Folder('/tmp');
const ctx = {
  File, Folder,
  app: {displayDialogs:'ALL'}, DialogModes:{NO:'NO'},
  PDFSaveOptions: function () {},
  PhotoshopSaveOptions: function () {},
  PDFEncoding: {JPEGHIGH: 'jpeg'},
  Extension: {LOWERCASE: 'lowercase'},
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
const saved = [];
const doc = {saveAs(file) { saved.push(file.fsName); existing.add(file.fsName); }};
const out = new Folder('/out');
const files = {};

ctx.MTA.saveCopy(doc, out, '100.jpg', {psd: false, pdf: true, pdfLayers: true}, 'chapter', files);
assert.strictEqual(files.pdf, '/out/100.pdf');
ctx.MTA.saveCopy(doc, out, '100.jpg', {psd: false, pdf: true}, 'chapter', files);
assert.strictEqual(files.pdf, '/out/100_1.pdf', 'existing output is not overwritten');
existing.add('/out/101.psd');
ctx.MTA.saveCopy(doc, out, '101.jpg', {psd: false, pdf: true}, 'chapter', files);
assert.strictEqual(files.pdf, '/out/101_1.pdf', 'another format also prevents a name collision');
ctx.MTA.saveCopy(doc, out, '100.jpg', {psd: false, pdf: true}, 'draft', files);
assert.strictEqual(files.pdf, '/out/100_DRAFT.pdf', 'trial draft naming is unchanged');

const layerAttempts = [];
const docWithCorruptPdfLayer = {
  saveAs(file, opts) {
    layerAttempts.push(Boolean(opts && opts.layers));
    if (opts && opts.layers === true) {
      throw new Error('Could not complete the Save a Copy command because of a disk error (-1).');
    }
    existing.add(file.fsName);
  }
};
assert.throws(()=>ctx.MTA.saveCopy(docWithCorruptPdfLayer, out, '081.jpeg', {psd: false, pdf: true, pdfLayers: true}, 'chapter', files),/disk error/);
assert.strictEqual(existing.has('/out/081.pdf'),false,'failed editable export must not silently produce a flat PDF');
assert.deepStrictEqual(layerAttempts, [true, true]);
assert.strictEqual(ctx.app.displayDialogs,'ALL');

// Native layer-effect mock: each layer id stores the stroke Photoshop would
// report back, so the helper is checked on read-back, not on the group name.
const fxWrites = [];
const shows = [];
const fxState = {};
const fxHidden = {};
let rejectGroupFx = false;
let ignoreWrites = false;
let ignoreShow = false;
ctx.DocumentMode = { GRAYSCALE: 'gray' };
ctx.ElementPlacement = { PLACEBEFORE: 'before', INSIDE: 'inside' };
ctx.BlendMode = { NORMAL: 'normal', PASSTHROUGH: 'pass' };
ctx.charIDToTypeID = id => id;
ctx.stringIDToTypeID = id => id;
function readDesc(values, cls, units = {}) {
  return {
    cls,
    hasKey: key => Object.prototype.hasOwnProperty.call(values, key),
    getObjectValue: key => values[key],
    getObjectType: key => values[key].cls,
    getBoolean: key => values[key],
    getUnitDoubleType: key => units[key],
    getDouble: key => values[key],
    getUnitDoubleValue: key => values[key],
    getEnumerationValue: key => values[key],
    getList: key => values[key],
  };
}
function strokeDesc(s) {
  const color = s.gray !== undefined ? readDesc({ 'Gry ': s.gray }, 'Grsc')
    : readDesc({ 'Rd  ': s.rgb[0], 'Grn ': s.rgb[1], 'Bl  ': s.rgb[2] }, 'RGBC');
  return readDesc({ enab: s.enabled, Styl: s.style, PntT: s.paint, 'Md  ': s.mode, Opct: s.opacity, 'Sz  ': s.size, 'Clr ': color }, undefined, { 'Sz  ': s.unit || '#Pxl', Opct: '#Prc' });
}
ctx.ActionReference = function () {
  this.putProperty = () => {};
  this.putClass = () => {};
  this.putIdentifier = (_, id) => { this.id = id; };
  this.putEnumerated = () => {};
};
ctx.ActionList = function () { this.refs = []; this.putReference = ref => { this.refs.push(ref); }; };
ctx.ActionDescriptor = function () {
  this.values = {};
  for (const method of ['putReference','putObject','putUnitDouble','putBoolean','putEnumerated','putDouble','putList']) {
    this[method] = (key, ...args) => { this.values[key] = args.at(-1); };
  }
};
ctx.executeActionGet = ref => {
  const s = fxState[ref.id], values = {};
  if (fxHidden[ref.id]) values.layerFXVisible = false;
  if (s) {
    const fx = {};
    if (s.master === false) fx.masterFXSwitch = false;
    if (s.multi) {
      const list = s.multi.map(strokeDesc);
      fx.frameFXMulti = { count: list.length, getObjectValue: i => list[i] };
    } else {
      fx.FrFX = strokeDesc(s);
    }
    values.Lefx = readDesc(fx);
  }
  return readDesc(values);
};
ctx.executeAction = (event, desc) => {
  if (event === 'Shw ') {
    const target = desc.values.null.refs[0].id;
    shows.push(target);
    if (!ignoreShow) delete fxHidden[target];
    return;
  }
  const id = desc.values.null.id !== undefined ? desc.values.null.id : ctx.app.activeDocument.activeLayer.id;
  if (rejectGroupFx && desc.values.null.id) throw Error('group stroke rejected');
  const v = desc.values['T   '].values.FrFX.values;
  fxWrites.push({ id: desc.values.null.id, enabled: v.enab });
  if (ignoreWrites) return;
  if (v.Styl === undefined) { fxState[id] = Object.assign({}, fxState[id], { enabled: v.enab }); return; }
  const c = v['Clr '].values;
  fxState[id] = { enabled: v.enab, style: v.Styl, paint: v.PntT, mode: v['Md  '], opacity: v.Opct, size: v['Sz  '],
    rgb: [c['Rd  '], c['Grn '], c['Bl  ']] };
};
function textIn(parent, id) {
  const text = { id, parent, move(target, place) {
    this.parent.layers.splice(this.parent.layers.indexOf(this), 1);
    this.parent = place === 'inside' ? target : target.parent;
    this.parent.layers.push(this);
  } };
  parent.layers.push(text);
  return text;
}
function reset() {
  fxWrites.length = 0;
  shows.length = 0;
  for (const k of Object.keys(fxState)) delete fxState[k];
  for (const k of Object.keys(fxHidden)) delete fxHidden[k];
  rejectGroupFx = false;
  ignoreWrites = false;
  ignoreShow = false;
}
let lastGroup;
const textSet = { layers: [], layerSets: { add() {
  lastGroup = { id: 10, parent: textSet, typename: 'LayerSet', layers: [],
    move() {}, remove() { assert.strictEqual(this.layers.length, 0); this.removed = true; } };
  return lastGroup;
} } };
const grayDoc = { mode: 'gray' };
const white = { enabled: true, style: 'OutF', paint: 'SClr', mode: 'Nrml', opacity: 100, size: 4, gray: 0 };

// Build: a new grayscale editable-PDF stroke goes on a Normal group and is read back.
const grayText = textIn(textSet, 11);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, grayText, 4), true);
const group = ctx.MTA.artInpaintStrokeGroup(grayText);
assert.strictEqual(group, lastGroup);
assert.strictEqual(group.blendMode, 'normal');
assert.strictEqual(group.layers[0], grayText);
assert.deepStrictEqual(fxWrites.splice(0), [{id:10, enabled:true}]);
assert.strictEqual(ctx.MTA.artStrokeActive(group, 4), true, 'written group stroke reads back as active');

// Relayout with an intact group stroke keeps it and only disables the style stroke on the text.
fxState[10] = Object.assign({}, white);
fxState[20] = Object.assign({}, white, { gray: undefined, rgb: [0, 0, 0], size: 2 });
const replacement = textIn(group, 20);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, replacement, 4), true);
assert.strictEqual(ctx.MTA.artInpaintStrokeGroup(replacement), group);
assert.deepStrictEqual(fxWrites.splice(0), [{id:undefined, enabled:false}], 'existing group effect survives relayout');
assert.strictEqual(fxState[20].enabled, false);
assert.deepStrictEqual(fxState[10], white, 'designer-intact group stroke is not rewritten');

// Relayout into a group whose name survived but whose stroke did not: rewrite, then verify.
const broken = {
  missing: null,
  disabled: Object.assign({}, white, { enabled: false }),
  black: Object.assign({}, white, { gray: 100 }),
  rgb_red: Object.assign({}, white, { gray: undefined, rgb: [255, 0, 0] }),
  inside: Object.assign({}, white, { style: 'InsF' }),
  multiply: Object.assign({}, white, { mode: 'Mltp' }),
  wrong_size: { ...white, size: 6 },
  close_size: { ...white, size: 3.99 },
  faint: { ...white, opacity: 99 },
  gradient: { ...white, paint: 'GrFl' },
  wrong_unit: { ...white, unit: '#Prc' },
  zero_size: Object.assign({}, white, { size: 0 }),
  zero_opacity: Object.assign({}, white, { opacity: 0 }),
  master_off: Object.assign({}, white, { master: false }),
  multi_without_white: { multi: [Object.assign({}, white, { gray: 100 })] },
};
for (const [name, state] of Object.entries(broken)) {
  reset();
  if (state) fxState[10] = state;
  group.blendMode = 'normal';
  const relaid = textIn(group, 30);
  assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, relaid, 4), true, name + ': stroke restored');
  assert.deepStrictEqual(fxWrites.splice(0), [{id:10, enabled:true}], name + ': group stroke rewritten by explicit id');
  assert.strictEqual(ctx.MTA.artStrokeActive(group, 4), true, name + ': restored stroke reads back');
  assert.strictEqual(fxState[10].size, 4);
  assert.strictEqual(relaid.parent, group, name + ': text stays editable inside the group');
  group.layers.splice(group.layers.indexOf(relaid), 1);
}

// Preserved without rewrite: a white outside stroke inside a multi-stroke list.
for (const [name, state] of Object.entries({
  multi_with_white: { multi: [Object.assign({}, white, { gray: 100 }), white] },
  rgb_white: Object.assign({}, white, { gray: undefined, rgb: [255, 255, 255] }),
})) {
  reset();
  fxState[10] = state;
  const relaid = textIn(group, 31);
  assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, relaid, 4), true, name);
  assert.deepStrictEqual(fxWrites.splice(0), [], name + ': active stroke kept');
  group.layers.splice(group.layers.indexOf(relaid), 1);
}

// Smaller pages request a fractional pixel width. Reuse that size on relayout.
reset();
const narrowText = textIn(group, 35);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, narrowText, 2.375), true);
assert.strictEqual(ctx.MTA.artStrokeActive(group, 4), false);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, narrowText, 2.375), true);
assert.deepStrictEqual(fxWrites.splice(0), [{id:10, enabled:true}]);
group.layers.splice(group.layers.indexOf(narrowText), 1);

// A pass-through group regains the Normal mode that the native save fix relies on.
reset();
fxState[10] = Object.assign({}, white);
group.blendMode = 'pass';
const passText = textIn(group, 32);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, passText, 4), true);
assert.strictEqual(group.blendMode, 'normal');
group.layers.splice(group.layers.indexOf(passText), 1);

// "Hide all effects" on the group is not cleared by rewriting the stroke; show effects, then verify.
reset();
fxState[10] = Object.assign({}, white);
fxHidden[10] = true;
const hiddenText = textIn(group, 34);
assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, hiddenText, 4), true);
assert.deepStrictEqual(shows, [10], 'hidden group effects are shown again by explicit id');
assert.strictEqual(ctx.MTA.artStrokeActive(group, 4), true);
group.layers.splice(group.layers.indexOf(hiddenText), 1);

// Failures on an existing group report false, so relayout throws and keeps the document unsaved.
for (const [name, setup] of Object.entries({
  rejected: () => { rejectGroupFx = true; },
  silent_no_op: () => { ignoreWrites = true; },
  effects_stay_hidden: () => { fxState[10] = Object.assign({}, white); fxHidden[10] = true; ignoreShow = true; },
})) {
  reset();
  setup();
  const relaid = textIn(group, 33);
  assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, relaid, 4), false, name + ': unverified stroke is not reported as success');
  assert.strictEqual(relaid.parent, group, name + ': existing group and its text are left for relayout rollback');
  assert.notStrictEqual(group.removed, true);
  group.layers.splice(group.layers.indexOf(relaid), 1);
}

// RGB keeps the direct stroke path.
reset();
const rgbText = textIn(textSet, 21);
assert.strictEqual(ctx.MTA.addArtInpaintStroke({mode:'rgb', activeLayer:null}, rgbText, 4), true);
assert.strictEqual(rgbText.parent, textSet);
assert.deepStrictEqual(fxWrites.splice(0), [{id:undefined, enabled:true}]);

// Build failures (rejected write, or a write that does not read back) restore the text and remove the new group.
for (const [name, setup] of Object.entries({
  rejected: () => { rejectGroupFx = true; },
  silent_no_op: () => { ignoreWrites = true; },
})) {
  reset();
  setup();
  const untouched = textIn(textSet, 22);
  assert.strictEqual(ctx.MTA.addArtInpaintStroke(grayDoc, untouched, 4), false, name);
  assert.strictEqual(untouched.parent, textSet, name + ': failure restores the editable text to its original parent');
  assert.strictEqual(lastGroup.removed, true, name + ': empty group removed');
}

const source = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
assert(source.includes('draft:true,chapterOutput:!!request'), 'full chapter keeps draft review status');
const renderer = fs.readFileSync('scripts/chapter_export.jsxinc', 'utf8');
assert(renderer.includes("s.chapterOutput?'chapter':(s.draft?'draft':'typeset')"), 'only chapter output uses the plain name');
assert(renderer.includes('TYPESET — NHÁP CHƯA DUYỆT'), 'draft layer remains labelled for review');
console.log('Chapter output names, collision handling and draft review status PASS');
