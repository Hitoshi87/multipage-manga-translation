const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

const source = fs.readFileSync('Photoshop_Typeset.jsx', 'utf8');
// Verify ES3 syntax across the entire Photoshop_Typeset.jsx
new Function(source.replace(/^#.*$/gm, ''));

const importerCode = source.slice(
    source.indexOf('        function openFeedbackImporter('),
    source.indexOf('        function currentLines('),
);
assert(importerCode.includes('function openFeedbackImporter('), 'Missing openFeedbackImporter');

function runImporter(items, driver, rpcHandler) {
    const rpcCalls = [];
    const focused = [];
    const alerts = [];

    function makeControl(type, text) {
        let selection = null;
        const c = {
            type,
            text: typeof text === 'string' ? text : '',
            items: [],
            enabled: true,
            preferredSize: {},
            _children: [],
            add(childType, _, childText) {
                if (childType === 'item') {
                    const item = { text: _, index: this.items.length };
                    this.items.push(item);
                    return item;
                }
                const child = makeControl(childType, childText);
                this._children.push(child);
                return child;
            },
            removeAll() {
                this.items = [];
                selection = null;
            },
            show() {
                const all = [];
                (function walk(node) {
                    all.push(node);
                    node._children.forEach(walk);
                })(this);
                const find = (t, prefix) => {
                    const found = all.find(n => n.type === t && (!prefix || n.text.startsWith(prefix)));
                    assert(found, `Missing ${t}: ${prefix}`);
                    return found;
                };
                driver({ dlg: this, all, find, rpcCalls, focused, alerts });
            },
        };
        Object.defineProperty(c, 'selection', {
            get() { return selection; },
            set(v) { selection = typeof v === 'number' ? this.items[v] : v; },
        });
        if (Array.isArray(text)) text.forEach(t => c.add('item', t));
        return c;
    }

    const ctx = vm.createContext({
        Window: function (type, text) { return makeControl(type, text); },
        File: function (p) { this.fsName = p; this.exists = false; },
        Folder: function (p) { this.fsName = p; this.exists = false; this.getFiles = () => []; },
        ScriptUI: { newImage: f => ({ file: f.fsName }) },
        alert(m) { alerts.push(String(m)); },
        outputFolder: { fsName: '/tmp/out' },
        root: { fsName: '/tmp/root' },
        MTA: { uiVersion: '1107-ui.7' },
        reviewFocus(obj) { focused.push(obj); return { doc: {}, text: {} }; },
        rpc(payload) {
            rpcCalls.push(payload);
            if (payload.operation === 'feedback_discover') {
                return {
                    schema: 1,
                    candidates: items.filter(i => i.queue === 'candidate'),
                    conflicts: items.filter(i => i.queue === 'conflict'),
                };
            }
            if (payload.operation === 'translation_ocr_crop') {
                return { data: { crop: '/tmp/crop.png' } };
            }
            if (rpcHandler) return rpcHandler(payload);
            return { applied: true, idempotent: false, decision_id: 'dec_mock_1', held_out: false };
        },
    });
    vm.runInContext(importerCode + "\nopenFeedbackImporter({batchPath:'/tmp/pilot_batch_25.json',reviewer:'chuong'});", ctx);
    return { rpcCalls, focused, alerts };
}

const sampleItems = [
    {
        candidate_id: 'cand_ok_1',
        evidence_hash: 'ev_1',
        volume: 31,
        page: '005',
        region_id: 'B003',
        segment_id: 'seg_3',
        run_id: 'run_1',
        project: '/tmp/proj31.json',
        source_revision: 'rev_3',
        profile_revision: 1,
        manifest: '/tmp/m5.json',
        output_pdf: '/tmp/005.pdf',
        jp: 'ハハ、どこでも連れていくよ',
        project_semantic: 'Haha, đi đâu tôi cũng chở',
        project_status: 'needs_review',
        old: 'Haha, đi đâu tôi cũng chở',
        after: 'Haha, mấy em thích đi đâu anh cũng chở!',
        reason: 'đổi xưng hô',
        status_bucket: 'project_matches_old',
        conflicts: [],
        held_out: false,
        queue: 'candidate',
    },
    {
        candidate_id: 'cand_del_2',
        evidence_hash: 'ev_2',
        volume: 33,
        page: '011',
        region_id: 'B003',
        segment_id: 'seg_del',
        run_id: 'run_3',
        project: '/tmp/proj33.json',
        source_revision: 'rev_del',
        profile_revision: 1,
        manifest: '/tmp/m11.json',
        jp: '。。。',
        project_semantic: '...',
        project_status: 'needs_review',
        old: '...',
        after: '',
        status_bucket: 'project_matches_old',
        conflicts: ['deletion'],
        held_out: false,
        queue: 'conflict',
    },
    {
        candidate_id: 'cand_amb_3',
        evidence_hash: 'ev_3',
        volume: 32,
        page: '020',
        region_id: 'B005',
        segment_id: null,
        run_id: 'run_2',
        project: '/tmp/proj32.json',
        source_revision: null,
        jp: null,
        project_semantic: null,
        after: 'Bản sửa legacy',
        status_bucket: 'ambiguous_metadata',
        conflicts: ['ambiguous_metadata'],
        ambiguity_reasons: ['segment_missing'],
        held_out: false,
        queue: 'conflict',
    },
];

// 1. Verify rendering, navigation, explicit intents, non-approvable conflict lock, open source, and reconcile flow
let failOnce = true;
const out = runImporter(
    sampleItems,
    ({ all, find, rpcCalls, focused }) => {
        const list = find('listbox');
        assert.strictEqual(list.items.length, 3);
        assert.strictEqual(list.selection.index, 0);

        // Verify UI polish: diff highlight, collapsible tech details, progress bar, locked read-only text boxes
        const diffText = all.find(c => c.type === 'statictext' && c.text.startsWith('Thay đổi:'));
        assert(diffText && diffText.text.includes('→'), 'Must show word-level diff highlight');
        const techBtn = find('button', '▸ Thông tin kỹ thuật');
        const editBoxes = all.filter(c => c.type === 'edittext');
        // editBoxes: reviewerBox (0), jpBox (1), currentBox (2), afterBox (3), evidenceBox (4)
        assert.strictEqual(editBoxes[4].visible, false, 'Technical revision/hash box must start collapsed');
        techBtn.onClick();
        assert.strictEqual(editBoxes[4].visible, true, 'Technical box must expand on click');
        assert(techBtn.text.startsWith('▾ Thông tin kỹ thuật'));
        techBtn.onClick();
        assert.strictEqual(editBoxes[4].visible, false, 'Technical box must collapse again');

        // Locked read-only currentBox reverts accidental edits without using dimmed macOS readonly flag
        const lockedCur = editBoxes[2].text;
        editBoxes[2].text = 'Accidental typing';
        editBoxes[2].onChanging();
        assert.strictEqual(editBoxes[2].text, lockedCur, 'Locked read-only translation box must revert edits');

        // Progress bar starts at 0
        const progBar = find('progressbar');
        assert.strictEqual(progBar.value, 0);

        // First item is candidate -> approve buttons enabled, zero auto-approval on open
        assert.strictEqual(find('button', 'Duyệt nghĩa').enabled, true);
        assert.strictEqual(find('button', 'Duyệt lettering').enabled, true);
        assert.strictEqual(rpcCalls.filter(r => r.operation === 'feedback_apply_decision').length, 0);

        // Open source region focuses exact PDF & region
        find('button', 'Mở vùng nguồn trong Photoshop').onClick();
        assert.deepStrictEqual(JSON.parse(JSON.stringify(focused)), [{ file: '/tmp/005.pdf', region: 'B003' }]);

        // Navigate to deletion conflict -> Duyệt nghĩa & Duyệt lettering MUST be disabled!
        find('button', 'Câu tiếp →').onClick();
        assert.strictEqual(list.selection.index, 1);
        assert.strictEqual(find('button', 'Duyệt nghĩa').enabled, false, 'Deletion conflict must disable semantic approval');
        assert.strictEqual(find('button', 'Duyệt lettering').enabled, false, 'Deletion conflict must disable lettering approval');

        // Navigate to ambiguous legacy conflict -> all approval/record buttons disabled
        find('button', 'Câu tiếp →').onClick();
        assert.strictEqual(list.selection.index, 2);
        assert.strictEqual(find('button', 'Duyệt nghĩa').enabled, false);
        assert.strictEqual(find('button', 'Duyệt lettering').enabled, false);
        assert.strictEqual(find('button', 'Chỉ ghi nhận').enabled, false);

        // Navigate back to item 0 via ← Câu trước twice
        find('button', '← Câu trước').onClick();
        find('button', '← Câu trước').onClick();
        assert.strictEqual(list.selection.index, 0);

        // Explicit record_only
        find('button', 'Chỉ ghi nhận').onClick();
        assert.strictEqual(progBar.value, 1, 'Progress bar must increment after decision');
        const recCall = rpcCalls.filter(r => r.operation === 'feedback_apply_decision')[0];
        assert.strictEqual(recCall.decision.intent, 'record_only');
        assert.strictEqual(recCall.decision.reviewer, 'chuong');
        assert.strictEqual(recCall.decision.expected_source_revision, 'rev_3');

        // Explicit approve_lettering (first call simulates crash/error -> marks CẦN RECONCILE, then Reconcile recovers)
        find('button', 'Duyệt lettering').onClick();
        assert(list.selection.text.includes('[CẦN RECONCILE]'), 'Failed apply must mark item for reconciliation');
        find('button', 'Đối soát biên nhận (Reconcile)').onClick();
        const recRpc = rpcCalls.find(r => r.operation === 'feedback_reconcile');
        assert(recRpc && recRpc.receipts.length === 1, 'Reconcile must send pending receipt');

        // Explicit approve_semantic succeeds cleanly on retry
        find('button', 'Duyệt nghĩa').onClick();
        const semCall = rpcCalls.filter(r => r.operation === 'feedback_apply_decision').slice(-1)[0];
        assert.strictEqual(semCall.decision.intent, 'approve_semantic');
        assert(list.selection.text.includes('[DUYỆT NGHĨA]'));

        // Skip advances without writing to project (only read-only crop load for next item is allowed)
        const beforeSkipWrites = rpcCalls.filter(r => r.operation === 'feedback_apply_decision').length;
        find('button', 'Bỏ qua').onClick();
        assert.strictEqual(
            rpcCalls.filter(r => r.operation === 'feedback_apply_decision').length,
            beforeSkipWrites,
            'Skip must not send feedback_apply_decision RPC',
        );
    },
    payload => {
        if (payload.operation === 'feedback_apply_decision' && payload.decision.intent === 'approve_lettering' && failOnce) {
            failOnce = false;
            throw Error('Simulated crash after project save');
        }
        if (payload.operation === 'feedback_reconcile') {
            return { reconciled: [{ decision_id: 'dec_mock_1' }], still_pending: [], mismatched: [] };
        }
        return { applied: true, idempotent: false, decision_id: 'dec_mock_' + payload.decision.intent, held_out: false };
    },
);

assert(out.rpcCalls.some(r => r.operation === 'feedback_discover'));
assert(out.rpcCalls.some(r => r.operation === 'feedback_apply_decision'));
assert(out.rpcCalls.some(r => r.operation === 'feedback_reconcile'));
console.log('P2-B Feedback Importer ScriptUI: discovery, navigation, 3 explicit intents, conflict lock, open source and reconcile PASS');
