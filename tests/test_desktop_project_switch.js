'use strict';
const assert = require('node:assert');
const fs = require('node:fs');
const moduleApi = require('node:module');
const path = require('node:path');

class FakeNode {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.parentElement = null;
    this._text = '';
    this._value = '';
    this.type = '';
    this.checked = false;
    this.disabled = false;
    this.open = false;
    this.placeholder = '';
    this.dataset = {};
    this.attrs = {};
    this.onclick = null;
    this.onsubmit = null;
    this.oninput = null;
    this.onchange = null;
  }
  get textContent() {
    if (this.children.length) return this.children.map(c => c.textContent).join('');
    return this._text;
  }
  set textContent(v) {
    this.children = [];
    this._text = String(v ?? '');
  }
  get value() {
    return this._value;
  }
  set value(v) {
    this._value = String(v ?? '');
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  append(...nodes) {
    for (const n of nodes) {
      n.parentElement = this;
      this.children.push(n);
    }
  }
  replaceChildren(...nodes) {
    this.children = [];
    this._text = '';
    this.append(...nodes);
    if (this.tag === 'select') {
      const first = this.children.find(c => c.tag === 'option');
      this._value = first ? first.value : '';
    }
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = node => {
      for (const child of node.children) {
        if (selector === 'input' && child.tag === 'input') out.push(child);
        else if (selector === 'input:checked' && child.tag === 'input' && child.checked) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }
}

function makeEnv(initialStorage = {}) {
  const ids = {
    envPanel: new FakeNode('details'),
    envSummary: new FakeNode('span'),
    envIssues: new FakeNode('ul'),
    runtimeRoot: new FakeNode('input'),
    saveRuntime: new FakeNode('button'),
    checkEnv: new FakeNode('button'),
    open: new FakeNode('form'),
    project: new FakeNode('input'),
    source: new FakeNode('input'),
    run: new FakeNode('select'),
    all: new FakeNode('button'),
    pages: new FakeNode('div'),
    render: new FakeNode('textarea'),
    allowHidden: new FakeNode('input'),
    reviewDraft: new FakeNode('input'),
    check: new FakeNode('button'),
    start: new FakeNode('button'),
    exportTarget: new FakeNode('span'),
    cancel: new FakeNode('button'),
    resume: new FakeNode('button'),
    status: new FakeNode('p'),
    results: new FakeNode('ul'),
    message: new FakeNode('p'),
  };
  const envSection = new FakeNode('section');
  envSection.append(ids.envPanel);
  ids.allowHidden.checked = true;
  const doc = {
    getElementById: id => ids[id] ?? null,
    createElement: tag => new FakeNode(tag),
    createTextNode: text => { const n = new FakeNode('#text'); n.textContent = text; return n; },
  };
  const store = new Map(Object.entries(initialStorage));
  const storage = {
    getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: k => { store.delete(k); },
  };
  let nextTimer = 1;
  const timers = {
    setInterval: () => nextTimer++,
    clearInterval: () => {},
  };
  return { ids, envSection, doc, storage, timers };
}

async function flush() {
  for (let i = 0; i < 6; i++) await Promise.resolve();
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function loadAppModule() {
  const tsPath = path.join(__dirname, '..', 'apps', 'mmt-desktop', 'src', 'app.ts');
  const source = fs.readFileSync(tsPath, 'utf8');
  if (typeof moduleApi.stripTypeScriptTypes !== 'function') {
    throw new Error('Node >= 22.13 is required for module.stripTypeScriptTypes');
  }
  const js = moduleApi.stripTypeScriptTypes(source);
  const url = 'data:text/javascript;base64,' + Buffer.from(js, 'utf8').toString('base64');
  return import(url);
}

async function main() {
  const { mountApp, projectDisplayName } = await loadAppModule();
  assert.strictEqual(projectDisplayName('/workspace/Chef/Vol35/project.json'), 'Vol35/project.json');
  assert.strictEqual(projectDisplayName('C:\\Manga\\Vol36\\project.json'), 'Vol36/project.json');

  const calls = [];
  const handlers = {
    check_environment: async () => ({ root: '/repo', source: 'repo_fallback', ready: true, photoshop_apps: ['/Applications/Adobe Photoshop 2025/Adobe Photoshop 2025.app'], engines_ready: 3, engines_total: 3, missing: [], warnings: [] }),
    open_project: async ({ project }) => {
      if (project === '/tmp/VolA/project.json') {
        return { project, runs: [{ id: 'runA' }], pages: [{ page_id: '001.png' }, { page_id: '002.png' }] };
      }
      if (project === '/tmp/VolC/project.json') {
        return { project, runs: [{ id: 'runC' }], pages: [{ page_id: '010.png' }] };
      }
      if (project === '/tmp/Empty/project.json') {
        return { project, runs: [], pages: [{ page_id: '001.png' }] };
      }
      throw new Error('Không tìm thấy project B');
    },
    start_export: async ({ config }) => {
      calls.push({ cmd: 'start_export', config });
      return 'export123456';
    },
    read_export_status: async () => ({ state: 'running', running: true, pages: {} }),
    set_runtime_root: async ({ path: p }) => ({ root: p || '/repo', source: p ? 'override' : 'repo_fallback', ready: false, missing: ['Thiếu Python .venv'], warnings: [] }),
  };
  const invoke = async (cmd, args = {}) => handlers[cmd](args);

  // 1. Open A -> type B -> submit B (fails) -> click Start MUST NOT export A.
  {
    const { ids, doc, storage, timers } = makeEnv();
    const app = mountApp(doc, invoke, storage, timers);
    await flush();
    assert.strictEqual(ids.start.disabled, true);
    assert.strictEqual(ids.check.disabled, true);
    assert.strictEqual(ids.exportTarget.textContent, 'Chưa mở project');

    ids.project.value = '/tmp/VolA/project.json';
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    assert.strictEqual(ids.start.disabled, false);
    assert.strictEqual(ids.check.disabled, false);
    assert.strictEqual(ids.run.value, 'runA');
    assert.strictEqual(ids.exportTarget.textContent, 'Sẽ xuất: VolA/project.json');
    assert.strictEqual(ids.exportTarget.getAttribute('title'), '/tmp/VolA/project.json');
    assert.strictEqual(ids.exportTarget.dataset.loaded, 'true');
    ids.all.onclick();
    assert.strictEqual(ids.pages.querySelectorAll('input:checked').length, 2);

    // Edit input to B -> immediately clears A and locks buttons.
    ids.project.value = '/tmp/VolB/project.json';
    ids.project.oninput();
    assert.strictEqual(ids.start.disabled, true);
    assert.strictEqual(ids.check.disabled, true);
    assert.strictEqual(ids.run.value, '');
    assert.strictEqual(ids.pages.querySelectorAll('input').length, 0);
    assert.strictEqual(ids.exportTarget.textContent, 'Chưa mở project');
    assert.strictEqual(app.getLoadedProject(), undefined);

    // Submit B -> fails -> stays locked, clicking start does not call start_export.
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    assert.match(ids.message.textContent, /Không tìm thấy project B/);
    assert.strictEqual(ids.start.disabled, true);
    ids.start.onclick();
    await flush();
    assert.strictEqual(calls.length, 0, 'start_export must never run after B failed');

    // Re-open A, then submit B directly WITHOUT triggering oninput first.
    ids.project.value = '/tmp/VolA/project.json';
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    ids.all.onclick();
    ids.project.value = '/tmp/VolB/project.json';
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    assert.strictEqual(ids.start.disabled, true);
    assert.strictEqual(ids.run.value, '');
    ids.start.onclick();
    await flush();
    assert.strictEqual(calls.length, 0, 'start_export must never run when B fails without oninput');
    assert.throws(() => app.selection(), /chưa được mở/);

    // Open project with 0 runs keeps start disabled.
    ids.project.value = '/tmp/Empty/project.json';
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    assert.strictEqual(ids.start.disabled, true);

    // Open C and export succeeds with C (never A).
    ids.project.value = '/tmp/VolC/project.json';
    ids.open.onsubmit({ preventDefault() {} });
    await flush();
    assert.strictEqual(ids.exportTarget.textContent, 'Sẽ xuất: VolC/project.json');
    ids.all.onclick();
    ids.start.onclick();
    await flush();
    assert.strictEqual(calls.length, 1);
    assert.strictEqual(calls[0].config.project, '/tmp/VolC/project.json');
    assert.strictEqual(calls[0].config.run_id, 'runC');
  }

  // 2. Out-of-order open: slow A resolves AFTER B failed -> A must NOT arm export.
  {
    const { ids, envSection, doc, storage, timers } = makeEnv();
    const slowA = deferred();
    const failB = deferred();
    const origOpen = handlers.open_project;
    handlers.open_project = ({ project }) => (project.includes('VolA') ? slowA.promise : failB.promise);
    try {
      const app = mountApp(doc, invoke, storage, timers);
      await flush();
      ids.project.value = '/tmp/VolA/project.json';
      ids.open.onsubmit({ preventDefault() {} });
      ids.project.value = '/tmp/VolB/project.json';
      ids.project.oninput();
      ids.open.onsubmit({ preventDefault() {} });
      failB.reject(new Error('B lỗi'));
      await flush();
      slowA.resolve({ project: '/tmp/VolA/project.json', runs: [{ id: 'runA' }], pages: [{ page_id: '001.png' }] });
      await flush();
      assert.strictEqual(app.getLoadedProject(), undefined);
      assert.strictEqual(ids.start.disabled, true);
      assert.strictEqual(ids.exportTarget.textContent, 'Chưa mở project');

      // Runtime override reports missing .venv and expands envPanel.
      ids.runtimeRoot.value = '/custom/mmt';
      ids.saveRuntime.onclick();
      await flush();
      assert.strictEqual(envSection.dataset.ready, 'false');
      assert.strictEqual(ids.envPanel.open, true);
      assert.match(ids.envIssues.textContent, /Thiếu Python \.venv/);
    } finally {
      handlers.open_project = origOpen;
    }
  }

  console.log('Desktop project switch & runtime panel tests PASS');
}

main().catch(err => { console.error(err); process.exit(1); });
