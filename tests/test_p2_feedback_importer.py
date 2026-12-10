import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai import cli, feedback_importer
from manga_ai.io import write_json
from manga_ai.translation import service
from tests import test_translation_continuity as fixtures


class P2FeedbackImporterTests(unittest.TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)
        self.work_tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.work_tmp.name)
        state = service.load(self.project)
        self.page0 = state['pages'][0]
        self.seg0 = self.page0['segments'][0]
        self.page1 = state['pages'][1]
        self.seg1 = self.page1['segments'][0]
        service.save_profile(self.project, {
            'group_size': 2,
            'context_segments': 2,
            'dialogue_review': False,
            'max_input_chars': 32000,
        })
        run = service.prepare(self.project)['data']
        self.run_id = run['id']
        with patch.object(service, 'call_provider', side_effect=lambda _p, _s, payload: fixtures.ContinuityTests.answer(payload)):
            for group in run['groups']:
                service.run_group(self.project, self.run_id, group['id'])

    def tearDown(self):
        self.work_tmp.cleanup()

    def _row(self, segment_id=None):
        sid = segment_id or self.seg0['id']
        state = service.load(self.project)
        run = next(r for r in state['runs'] if r['id'] == self.run_id)
        for group in run['groups']:
            for row in group['results']:
                if row['id'] == sid:
                    return row
        raise AssertionError('Missing segment result')

    def _make_job_files(self, name, page_stem, manifest, edits, result_edits, skipped=None):
        jdir = self.work / name
        jdir.mkdir(parents=True, exist_ok=True)
        je = jdir / 'job-edit.json'
        rs = jdir / 'result.json'
        write_json(je, [{
            'page': page_stem,
            'source': str(jdir / f'{page_stem}.pdf'),
            'manifest': str(manifest),
            'edits': edits,
        }])
        write_json(rs, {
            page_stem: {
                'edits': result_edits,
                'skipped': skipped or [],
                'output': str(jdir / f'out_{page_stem}.pdf'),
            }
        })
        return {'volume': 31, 'job': name, 'job_edit': je, 'result': rs}

    def test_1_three_intents_and_idempotent_duplicate_import(self):
        row0 = copy.deepcopy(self._row(self.seg0['id']))
        base_text = row0['semantic_translation']
        self.assertEqual(row0['status'], 'needs_review')

        # Intent 1: record_only does NOT change semantic/lettering/status/history
        r_rec = feedback_importer.apply_decision(self.project, {
            'decision_id': 'dec_rec_1',
            'candidate_id': 'cand_1',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'record_only',
            'reviewer': 'chuong',
            'text': 'Bản ghi nhận nháp',
            'expected_semantic': base_text,
            'expected_status': 'needs_review',
        })
        self.assertTrue(r_rec['applied'])
        row_after_rec = self._row(self.seg0['id'])
        self.assertEqual(row_after_rec['status'], 'needs_review')
        self.assertEqual(row_after_rec['semantic_translation'], base_text)
        self.assertEqual(row_after_rec.get('history', []), [])
        self.assertIsNone(row_after_rec.get('lettering_status'))

        # Intent 2: approve_lettering preserves semantic_translation, needs_review, and empty history
        r_let = feedback_importer.apply_decision(self.project, {
            'decision_id': 'dec_let_1',
            'candidate_id': 'cand_1',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'approve_lettering',
            'reviewer': 'chuong',
            'text': 'Bản rút gọn đẹp',
            'expected_source_revision': row0['source_revision'],
            'expected_semantic': base_text,
            'expected_status': 'needs_review',
        })
        self.assertTrue(r_let['applied'])
        row_after_let = self._row(self.seg0['id'])
        self.assertEqual(row_after_let['status'], 'needs_review')
        self.assertEqual(row_after_let['semantic_translation'], base_text)
        self.assertEqual(row_after_let.get('history', []), [])
        self.assertEqual(row_after_let['lettering_translation'], 'Bản rút gọn đẹp')
        self.assertEqual(row_after_let['lettering_status'], 'human_approved')

        # Intent 3: approve_semantic updates meaning, appends 1 history, clears lettering
        sem_decision = {
            'decision_id': 'dec_sem_1',
            'candidate_id': 'cand_1',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'approve_semantic',
            'reviewer': 'chuong',
            'text': 'Bản dịch nghĩa đã duyệt',
            'expected_source_revision': row0['source_revision'],
            'expected_semantic': base_text,
            'expected_status': 'needs_review',
        }
        r_sem = feedback_importer.apply_decision(self.project, sem_decision)
        self.assertTrue(r_sem['applied'])
        row_after_sem = self._row(self.seg0['id'])
        self.assertEqual(row_after_sem['status'], 'human_approved')
        self.assertEqual(row_after_sem['semantic_translation'], 'Bản dịch nghĩa đã duyệt')
        self.assertEqual(len(row_after_sem['history']), 1)
        self.assertNotIn('lettering_translation', row_after_sem)

        # Retry/duplicate import with same decision_id -> idempotent, 0 extra history!
        r_dup = feedback_importer.apply_decision(self.project, sem_decision)
        self.assertFalse(r_dup['applied'])
        self.assertTrue(r_dup['idempotent'])
        self.assertEqual(len(self._row(self.seg0['id'])['history']), 1)

        # Reusing decision_id with different text -> ConflictError!
        with self.assertRaises(feedback_importer.ConflictError):
            feedback_importer.apply_decision(self.project, {**sem_decision, 'text': 'Câu khác'})

    def test_2_source_revision_stale_rejected(self):
        row0 = self._row(self.seg0['id'])
        old_rev = row0['source_revision']
        service.edit_source(self.project, self.seg0['id'], '新しいセリフ', verified=True)
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'revision nguồn'):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_stale_src',
                'candidate_id': 'cand_s',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Bản dịch mới',
                'expected_source_revision': old_rev,
            })
        self.assertEqual(self._row(self.seg0['id'])['status'], 'needs_review')

    def test_3_profile_and_context_stale_rejected(self):
        # Context stale: edit source of seg0 (which is in context of group 2 containing page2/seg2)
        state = service.load(self.project)
        run = next(r for r in state['runs'] if r['id'] == self.run_id)
        group_with_ctx = next((g for g in run['groups'] if g.get('context')), None)
        if group_with_ctx is not None:
            ctx_seg_id = group_with_ctx['context'][0]['id']
            target_row = group_with_ctx['results'][0]
            target_seg = next(s for p in state['pages'] for s in p['segments'] if s['id'] == target_row['id'])
            service.edit_source(self.project, ctx_seg_id, '文脈が変わった', verified=True)
            with self.assertRaisesRegex(feedback_importer.ConflictError, 'Ngữ cảnh nguồn đã thay đổi'):
                feedback_importer.apply_decision(self.project, {
                    'decision_id': 'dec_stale_ctx',
                    'candidate_id': 'cand_ctx',
                    'run_id': self.run_id,
                    'segment_id': target_row['id'],
                    'region_id': target_seg['region_id'],
                    'intent': 'approve_semantic',
                    'reviewer': 'chuong',
                    'text': 'Bản dịch mới',
                    'expected_source_revision': target_row['source_revision'],
                })

        # Profile stale
        row0 = self._row(self.seg0['id'])
        service.save_profile(self.project, {
            'group_size': 2,
            'context_segments': 2,
            'dialogue_review': False,
            'max_input_chars': 32000,
            'style_prompt': 'Đổi profile mới',
        })
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'Profile đã thay đổi'):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_stale_prof',
                'candidate_id': 'cand_p',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'intent': 'approve_lettering',
                'reviewer': 'chuong',
                'text': 'Rút gọn',
                'expected_source_revision': row0['source_revision'],
            })

    def test_3b_project_matches_after_skips_text_overwrite_and_sidecar_valid(self):
        row0 = self._row(self.seg0['id'])
        same_text = row0['semantic_translation']
        res = feedback_importer.apply_decision(self.project, {
            'decision_id': 'dec_same_after',
            'candidate_id': 'cand_same',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'approve_semantic',
            'reviewer': 'chuong',
            'text': same_text,
            'expected_source_revision': row0['source_revision'],
            'expected_semantic': same_text,
            'expected_status': 'needs_review',
        })
        self.assertTrue(res['applied'])
        self.assertFalse(res['text_overwritten'])
        self.assertEqual(self._row(self.seg0['id'])['status'], 'human_approved')

        # Valid sidecar discovery matches segment cleanly
        stem1 = Path(self.page1['page_id']).stem
        valid_sc = self.work / f'{stem1}.pdf.lettering.json'
        write_json(valid_sc, {
            'schema': 1,
            'options': {},
            'regions': {f'${self.seg1["region_id"]}': {'text': 'Chữ sửa trong sidecar', 'styleId': 'regular', 'lineCount': 2}},
        })
        sc_rep = feedback_importer.discover_sidecar_candidates(self.project, [valid_sc], series='Test', volume=31)
        self.assertEqual(sc_rep['summary']['candidate_queue'], 1)
        self.assertEqual(sc_rep['candidates'][0]['segment_id'], self.seg1['id'])
        self.assertEqual(sc_rep['candidates'][0]['after'], 'Chữ sửa trong sidecar')

    def test_4_two_editors_concurrent_conflict_detected(self):
        row0 = copy.deepcopy(self._row(self.seg0['id']))
        base_text = row0['semantic_translation']
        # Editor A reads state and commits first
        feedback_importer.apply_decision(self.project, {
            'decision_id': 'dec_ed_a',
            'candidate_id': 'cand_c',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'approve_semantic',
            'reviewer': 'editor_a',
            'text': 'Bản sửa của Editor A',
            'expected_source_revision': row0['source_revision'],
            'expected_semantic': base_text,
            'expected_status': 'needs_review',
        })
        # Editor B submits based on stale snapshot -> optimistic concurrency rejects!
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'Xung đột đồng thời'):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_ed_b',
                'candidate_id': 'cand_c',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'editor_b',
                'text': 'Bản sửa của Editor B',
                'expected_source_revision': row0['source_revision'],
                'expected_semantic': base_text,
                'expected_status': 'needs_review',
            })
        self.assertEqual(self._row(self.seg0['id'])['semantic_translation'], 'Bản sửa của Editor A')

    def test_5_wrong_layer_or_region_mismatch_rejected(self):
        row0 = self._row(self.seg0['id'])
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'Lệch vùng layer'):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_layer_1',
                'candidate_id': 'cand_l',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'expected_layer_region': 'B999',
                'expected_source_revision': row0['source_revision'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Sai layer',
            })
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'Nhầm vùng/layer'):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_layer_2',
                'candidate_id': 'cand_l',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': 'B999',
                'expected_source_revision': row0['source_revision'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Sai region',
            })

    def test_6_two_jobs_same_bubble_and_7_deletion_and_9_held_out_and_10_legacy(self):
        row0 = self._row(self.seg0['id'])
        base_text = row0['semantic_translation']
        stem0 = Path(self.page0['page_id']).stem
        stem1 = Path(self.page1['page_id']).stem
        row1 = self._row(self.seg1['id'])

        # Job 1 touches seg0 (normal edit) and seg1 (deletion: after == '')
        job1 = self._make_job_files(
            'job_compare',
            stem0,
            self.page0['manifest'],
            [
                {'id': self.seg0['region_id'], 'old': base_text, 'after': 'Bản sửa job 1', 'reason': 'xưng hô'},
                {'id': 'B999', 'old': 'x', 'after': 'y', 'reason': 'missing result test'},
            ],
            [{'id': self.seg0['region_id'], 'after': 'Bản sửa job 1', 'font': 'Test'}],
            skipped=['B999'],
        )
        # Job 2 ALSO touches seg0 -> multi_job_same_bubble conflict!
        job2 = self._make_job_files(
            'job_polish',
            stem0,
            self.page0['manifest'],
            [{'id': self.seg0['region_id'], 'old': base_text, 'after': 'Bản sửa job 2', 'reason': 'polish'}],
            [{'id': self.seg0['region_id'], 'after': 'Bản sửa job 2', 'font': 'Test'}],
        )
        # Job 3 touches seg1 with deletion (after == '') on a held-out page!
        job3 = self._make_job_files(
            'job_delete',
            stem1,
            self.page1['manifest'],
            [{'id': self.seg1['region_id'], 'old': row1['semantic_translation'], 'after': '', 'reason': 'xóa rác'}],
            [{'id': self.seg1['region_id'], 'after': '', 'font': 'Test'}],
        )

        report = feedback_importer.discover_job_candidates(
            [job1, job2, job3],
            {31: self.project},
            held_out_pages={'31': {stem1}},
        )
        self.assertEqual(report['summary']['requested'], 4)
        self.assertEqual(report['summary']['matched'], 3)
        self.assertEqual(report['summary']['missing_result'], 1)
        self.assertEqual(report['summary']['deletions'], 1)
        self.assertEqual(report['summary']['multi_job_bubbles'], 1)
        self.assertEqual(report['summary']['held_out_items'], 1)

        # Both job1 and job2 entries on seg0 MUST be in conflict queue (never auto-pick last edit!)
        seg0_items = [i for i in report['items'] if i['segment_id'] == self.seg0['id']]
        self.assertEqual(len(seg0_items), 2)
        for it in seg0_items:
            self.assertEqual(it['queue'], 'conflict')
            self.assertIn('multi_job_same_bubble', it['conflicts'])
            self.assertFalse(it['human_approved'])

        # Deletion on held-out page flagged for both deletion and held_out (corpus_eligible=False)
        del_item = next(i for i in report['items'] if i['segment_id'] == self.seg1['id'])
        self.assertIn('deletion', del_item['conflicts'])
        self.assertIn('held_out_page', del_item['conflicts'])
        self.assertTrue(del_item['held_out'])
        self.assertFalse(del_item['corpus_eligible'])
        # Deletion cannot be approved as semantic or lettering
        with self.assertRaises(feedback_importer.ConflictError):
            feedback_importer.apply_decision(self.project, {
                'decision_id': 'dec_del',
                'candidate_id': del_item['candidate_id'],
                'run_id': self.run_id,
                'segment_id': self.seg1['id'],
                'region_id': self.seg1['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': '',
            })

        # Legacy project missing metadata (no runs / invalid sidecar) -> ambiguous_metadata conflict
        legacy_proj = self.work / 'legacy.json'
        write_json(legacy_proj, {'id': 'legacy', 'pages': [], 'runs': [], 'profiles': []})
        legacy_sc = self.work / '005.pdf.lettering.json'
        write_json(legacy_sc, {'schema': 1, 'options': {}, 'regions': {'$B001': {'text': 'Câu cũ'}}})
        sc_rep = feedback_importer.discover_sidecar_candidates(legacy_proj, [legacy_sc])
        self.assertEqual(sc_rep['summary']['conflict_queue'], 1)
        self.assertIn('ambiguous_metadata', sc_rep['conflicts'][0]['conflicts'])

    def test_8_crash_between_project_save_and_receipt_and_reconcile_and_cli(self):
        row0 = self._row(self.seg0['id'])
        receipt = self.work / 'receipts' / 'dec_crash_1.json'
        decision = {
            'decision_id': 'dec_crash_1',
            'candidate_id': 'cand_crash',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'intent': 'approve_semantic',
            'reviewer': 'chuong',
            'evidence_hash': 'ev_abc123',
            'text': 'Bản dịch sau phục hồi crash',
            'expected_source_revision': row0['source_revision'],
            'expected_semantic': row0['semantic_translation'],
            'expected_status': 'needs_review',
        }
        with self.assertRaisesRegex(RuntimeError, 'Simulated crash'):
            feedback_importer.apply_decision_with_receipt(
                self.project,
                decision,
                receipt,
                simulate_crash_after_project_save=True,
            )

        # Project WAS saved with decision, while external receipt is still 'pending'
        self.assertEqual(json.loads(receipt.read_text('utf-8'))['status'], 'pending')
        self.assertEqual(self._row(self.seg0['id'])['status'], 'human_approved')
        self.assertEqual(len(self._row(self.seg0['id'])['history']), 1)

        # Reconcile via CLI RPC (under project_lock) promotes receipt to committed with 0 extra history
        rec_out = cli.dispatch({
            'operation': 'feedback_reconcile',
            'project': str(self.project),
            'receipts': [str(receipt)],
        })
        self.assertEqual(len(rec_out['reconciled']), 1)
        self.assertEqual(json.loads(receipt.read_text('utf-8'))['status'], 'committed')
        self.assertEqual(len(self._row(self.seg0['id'])['history']), 1)

        # Retrying apply_decision_with_receipt via CLI RPC is idempotent -> 0 extra history!
        retry_out = cli.dispatch({
            'operation': 'feedback_apply_decision',
            'project': str(self.project),
            'decision': decision,
            'receipt_path': str(receipt),
        })
        self.assertTrue(retry_out['idempotent'])
        self.assertFalse(retry_out['applied'])
        self.assertEqual(len(self._row(self.seg0['id'])['history']), 1)

    def test_9_backend_enforces_held_out_and_blocks_legacy_or_unverified_client_rpc(self):
        row0 = self._row(self.seg0['id'])
        stem0 = Path(self.page0['page_id']).stem

        # 9a. Missing expected_source_revision cannot be approved
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'expected_source_revision'):
            feedback_importer.apply_decision(self.project, {
                'candidate_id': 'cand_no_rev',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Thiếu revision',
            })

        # 9b. Client passing ambiguous_metadata conflict is rejected by backend
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'ambiguous_metadata'):
            feedback_importer.apply_decision(self.project, {
                'candidate_id': 'cand_amb',
                'run_id': self.run_id,
                'segment_id': self.seg0['id'],
                'region_id': self.seg0['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Không được duyệt',
                'expected_source_revision': row0['source_revision'],
                'conflicts': ['ambiguous_metadata'],
            })

        # 9c. Server-side held-out enforcement ignores client held_out=False / corpus_eligible=True spoofing,
        #     and deterministic decision_id makes omitted-ID retries idempotent.
        spoofed = {
            'candidate_id': 'cand_ho',
            'run_id': self.run_id,
            'segment_id': self.seg0['id'],
            'region_id': self.seg0['region_id'],
            'volume': '31',
            'intent': 'approve_semantic',
            'reviewer': 'chuong',
            'text': 'Duyệt trên trang held-out',
            'expected_source_revision': row0['source_revision'],
            'held_out': False,
            'corpus_eligible': True,
        }
        out1 = feedback_importer.apply_decision(self.project, spoofed, held_out_pages={'31': {stem0}})
        self.assertTrue(out1['applied'])
        self.assertTrue(out1['held_out'])
        self.assertFalse(out1['corpus_eligible'])
        saved_dec = service.load(self.project)['feedback_decisions'][out1['decision_id']]
        self.assertTrue(saved_dec['held_out'])
        self.assertFalse(saved_dec['corpus_eligible'])

        # Retrying without decision_id generates the exact same deterministic decision_id -> idempotent!
        out2 = feedback_importer.apply_decision(self.project, spoofed, held_out_pages={'31': {stem0}})
        self.assertTrue(out2['idempotent'])
        self.assertEqual(out2['decision_id'], out1['decision_id'])
        self.assertEqual(len(self._row(self.seg0['id'])['history']), 1)

        # 9d. Legacy segment with None source_revision on BOTH row and segment is rejected (no None == None bypass!)
        state = service.load(self.project)
        state['pages'][1]['segments'][0]['source_revision'] = None
        for g in state['runs'][-1]['groups']:
            for r in g['results']:
                if r['id'] == self.seg1['id']:
                    r['source_revision'] = None
        service.save(self.project, state)
        with self.assertRaisesRegex(feedback_importer.ConflictError, 'Thiếu source_revision'):
            feedback_importer.apply_decision(self.project, {
                'candidate_id': 'cand_legacy_none',
                'run_id': self.run_id,
                'segment_id': self.seg1['id'],
                'region_id': self.seg1['region_id'],
                'intent': 'approve_semantic',
                'reviewer': 'chuong',
                'text': 'Không được vượt qua None==None',
                'expected_source_revision': 'fake_rev',
            })


if __name__ == '__main__':
    unittest.main()
