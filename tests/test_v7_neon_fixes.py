"""Regression tests for MMT V7 P1/P2 audit fixes and practical Vol 35 upgrades."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from manga_ai.balloon_clean import supported_mask
from manga_ai.cli import dispatch
from manga_ai.engine import (
    CLEAN_POLICY_VERSION,
    EVIDENCE_VERSION,
    _masks_match_boundary,
    clean_overlay,
    render_clean,
)
from manga_ai.io import write_json
from manga_ai.translation import context_repair, service


class P1DraftSafetyAndMaskProofTests(unittest.TestCase):
    def test_context_repair_never_rewrites_unverified_source(self):
        turn = {
            'id': 's1', 'jp': 'いらっしゃい！', 'source_status': 'unreviewed',
            'speaker': {'status': 'draft_confirmed', 'id': 'host'},
        }
        payload = {
            'segments': [turn],
            'series_memory': {'facts': [{'id': 'f1', 'kind': 'role', 'subject': 'host', 'value': 'chủ quán', 'target_ids': ['s1']}]},
            'story_rag': {'facts': [{'id': 's_1', 'kind': 'event', 'subject': 'host', 'value': 'mở quán', 'target_ids': ['s1']}]},
        }
        out, change = context_repair.repair(turn, 'Anh ơi!', payload, {'s1': 0}, allow_unverified=True)
        self.assertEqual(out, 'Anh ơi!')
        self.assertIsNone(change)

    def test_memory_workbench_inherits_saved_strict_flag_when_omitted(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            m = root / 'm' / 'manifest.json'
            write_json(m, {'schema': 1, 'width': 50, 'height': 50, 'regions': [
                {'id': 'B001', 'box': [5, 5, 20, 20], 'safe': [5, 5, 20, 20],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': 'テスト行'}]})
            service.save_profile(project, {'series_memory': {
                'binding': 'b.json', 'database': 'd.sqlite3', 'allow_unverified_context': False,
            }})
            service.index_page(project, m, '001.png', 1)
            # Request omits allow_unverified_context; saved strict=False must still apply.
            reg = dispatch({
                'operation': 'translation_memory', 'project': str(project),
                'settings': {'binding': 'b.json', 'database': 'd.sqlite3'},
                'action': 'register', 'series': 'S', 'edition': 'ja',
                'order_revision': 'v1', 'volume': 1, 'chapter': 1, 'create': True,
            })
            self.assertEqual(reg['source_count'], 0)

    def test_masks_match_boundary_exact_fringe_and_stray(self):
        base = np.zeros((100, 100), np.uint8)
        base[20:60, 20:60] = 255
        self.assertTrue(_masks_match_boundary(base, base.copy(), radius=1))
        self.assertFalse(_masks_match_boundary(base, None, radius=1))
        self.assertFalse(_masks_match_boundary(base, np.zeros((50, 50), np.uint8), radius=1))

        # 1-px single pixel fringe -> IoU = 1600/1601 >= 0.99 -> True.
        fringe = base.copy()
        fringe[19, 30] = 255
        self.assertTrue(_masks_match_boundary(fringe, base, radius=1))

        # Distant stray pixel -> False even though IoU >= 0.99.
        stray = base.copy()
        stray[0, 0] = 255
        self.assertFalse(_masks_match_boundary(stray, base, radius=1))

        # Low IoU fringe -> False.
        tiny = np.zeros((100, 100), np.uint8)
        tiny[50:52, 50:52] = 255
        tiny2 = tiny.copy()
        tiny2[49, 50] = 255
        self.assertFalse(_masks_match_boundary(tiny2, tiny, radius=1, min_iou=0.99))

    def test_clean_overlay_rechecks_protected_after_expected_and_enforces_proof_sha(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'masks').mkdir()
            rgb = np.full((200, 200, 3), 255, np.uint8)
            rgb[40:100, 40:100] = 0
            region = {
                'id': 'B001', 'box': [20, 20, 120, 120], 'safe': [25, 25, 110, 110],
                'outline': [[20, 20], [139, 20], [139, 139], [20, 139]],
                'detector': 'ai_balloon', 'detector_confidence': 0.99,
                'auto_clean': True, 'clean_method': 'model_supported_text',
                'fill': [255, 255, 255],
            }
            expected_mask = np.zeros((120, 120), np.uint8)
            expected_mask[30:90, 30:90] = 255
            # Saved mask is 1 px smaller on the right edge (still >= 0.99 IoU on 3600 px).
            saved_mask = expected_mask.copy()
            saved_mask[30:35, 89] = 0
            Image.fromarray(saved_mask).save(root / 'masks/B001.png')
            Image.fromarray(rgb).save(root / 'original.png')
            # HighRes SFX covers the exact 1-px fringe missing in saved_mask but present in expected_mask!
            manifest = {
                'schema': 1, 'evidence_version': 1, 'lang': 'jpn_vert',
                'width': 200, 'height': 200, 'regions': [region],
                'koharu_highres': {
                    'text': [], 'balloon': [], 'panel': [],
                    'sfx': [{'box': [108, 49, 4, 8], 'polygons': [[[108, 49], [112, 49], [112, 57], [108, 57]]]}],
                },
            }
            mapping = [{'id': 'B001', 'translation': 'Hi', 'clean': True, 'force': False}]
            with (patch('manga_ai.balloon_clean.page_evidence', return_value=(None, [], [])),
                  patch('manga_ai.balloon_clean.supported_mask', return_value=expected_mask)):
                _, res = clean_overlay(rgb, manifest, mapping, root)
            self.assertEqual(res['applied'], [])
            self.assertEqual(res['skip_reason_codes']['B001'], 'HIGHRES_PROTECTED')

            # Strict evidence_version=2 + cpu==cpu rejects 1-px drift even without SFX.
            region_v2 = {**region, 'proof_accel': 'cpu'}
            manifest_v2 = {
                'schema': 1, 'evidence_version': EVIDENCE_VERSION,
                'clean_policy_version': CLEAN_POLICY_VERSION,
                'lang': 'jpn_vert', 'width': 200, 'height': 200, 'regions': [region_v2],
            }
            with (patch.dict(os.environ, {'MANGA_ACCEL': 'cpu'}),
                  patch('manga_ai.balloon_clean.page_evidence', return_value=(None, [], [])),
                  patch('manga_ai.balloon_clean.supported_mask', return_value=expected_mask)):
                _, res_v2 = clean_overlay(rgb, manifest_v2, mapping, root)
            self.assertEqual(res_v2['applied'], [])

            # Tampered proof_sha256 rejected even when saved_mask equals expected_mask.
            Image.fromarray(expected_mask).save(root / 'masks/B001.png')
            region_sha = {**region, 'proof_sha256': '0' * 64}
            manifest_sha = {**manifest_v2, 'regions': [region_sha]}
            with (patch('manga_ai.balloon_clean.page_evidence', return_value=(None, [], [])),
                  patch('manga_ai.balloon_clean.supported_mask', return_value=expected_mask)):
                _, res_sha = clean_overlay(rgb, manifest_sha, mapping, root)
            self.assertEqual(res_sha['applied'], [])


class PracticalVol35AndPromptTests(unittest.TestCase):
    def test_prompt_restores_five_rules_from_0e6630b_and_stays_under_budget(self):
        from manga_ai.translation.prompts import compose
        text = compose({'vision_mode': 'off'})
        self.assertLess(len(text), 9000)
        # (a) Hepburn for place names, titles, set phrases
        self.assertIn('place names, titles, set phrases', text)
        self.assertIn('Hepburn romaji without macrons', text)
        # (b) Different speakers may legitimately use different pronouns
        self.assertIn('Different speakers may legitimately use different pronouns', text)
        # (c) Do not put “ạ” on every polite line
        self.assertIn('do not put “ạ” on every polite line', text)
        # (e) Ledger never evidence of future events
        self.assertIn('evidence of future events', text)
        # U4 salutation retention on polite speech + repeating_terms
        self.assertIn('です/ます', text)
        self.assertIn('repeating_terms', text)
        # (d) Vision prompt includes adjacent non-target text + compare with OCR
        vtext = compose({'vision_mode': 'target_crop'})
        self.assertIn('adjacent non-target text', vtext)
        self.assertIn('Compare the image with OCR', vtext)

    def test_qa_flags_bare_polite_vocative_only_when_polite_and_missing_title(self):
        from manga_ai.translation.qa import qa_warnings
        self.assertIn('bare_polite_vocative', qa_warnings(
            '味沢さん、お待ちしておりました。', 'Chào Ajisawa, tôi đợi anh nãy giờ.',
        ))
        self.assertNotIn('bare_polite_vocative', qa_warnings(
            '味沢さん、お待ちしておりました。', 'Chào anh Ajisawa, tôi đợi anh nãy giờ.',
        ))
        self.assertNotIn('bare_polite_vocative', qa_warnings(
            '味沢、待ってたぞ！', 'Chào Ajisawa, đợi mãi!',
        ))

    def test_repeating_jp_terms_is_causal_and_requires_two_occurrences(self):
        from manga_ai.translation.ledger import repeating_jp_terms
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            service.save_profile(project, {'group_size': 1, 'context_segments': 0, 'glossary': '既知用語 → Known'})
            for i, jp in enumerate([
                '希望の里へようこそ',
                '希望の里の料理です',
                '一度登場',
                '既知用語と既知用語',
                '希望の里と一度登場と既知用語と今回初出',
                '未来の地名が未来の地名',
            ], 1):
                m = root / f'p{i}' / 'manifest.json'
                write_json(m, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                    {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                     'fill': [255, 255, 255], 'auto_clean': False, 'source': jp}]})
                service.index_page(project, m, f'{i:03d}.png', i)
            run = service.prepare(project)['data']
            # Complete pages 1..4 and future page 6.
            vi_map = {
                0: 'Chào mừng đến Làng Hy Vọng.',
                1: 'Món ăn của Làng Hy Vọng.',
                2: 'Chỉ xuất hiện một lần.',
                3: 'Known và Known.',
                5: 'Địa danh tương lai.',
            }
            for idx, vi in vi_map.items():
                gid = run['groups'][idx]['id']
                sid = run['groups'][idx]['targets'][0]['id']
                reply = json.dumps({'translations': [{'id': sid, 'vi': vi, 'flags': []}]})
                with patch.object(service, 'call_provider', return_value=(reply, {})):
                    service.run_group(project, run['id'], gid)
            state = service.load(project)
            cur_run = state['runs'][-1]
            cur_group = cur_run['groups'][4]
            # Default min_count=1 catches the 2nd total occurrence (1 earlier + current) and ranks by count.
            found = repeating_jp_terms(state, cur_run, cur_group, glossary='既知用語 → Known')
            self.assertEqual([item['jp'] for item in found], ['希望の里', '一度登場'])
            self.assertEqual(found[0]['count'], 2)
            self.assertEqual(found[1]['count'], 1)
            self.assertIn('Làng Hy Vọng', found[0]['first_vi'])
            # Explicit min_count=2 still filters to terms seen >= 2 times earlier.
            found2 = repeating_jp_terms(state, cur_run, cur_group, glossary='既知用語 → Known', min_count=2)
            self.assertEqual([item['jp'] for item in found2], ['希望の里'])

    def test_repeating_jp_terms_allows_ocr_suspect_only_when_visual_ocr_agrees(self):
        from manga_ai.translation.evidence import revision
        from manga_ai.translation.ledger import repeating_jp_terms
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            service.save_profile(project, {'group_size': 1, 'context_segments': 0})
            pages_spec = [
                ('希望の里へ来たのが三ヵ月前', '希望の里へ来たのが三ヶ月前', ['ocr_suspect'], 'trại trẻ Hy Vọng'),
                ('北海の港へ来た', '南海の港へ来た', ['ocr_suspect'], 'cảng biển bắc'),
                ('未知の村へ来た', None, ['ocr_suspect'], 'làng lạ'),
                ('衝突の館へ来た', '衝突の館へ来た', ['glossary_conflict'], 'dinh thự'),
                '希望の里と北海の港と未知の村と衝突の館',
            ]
            for i, spec in enumerate(pages_spec, 1):
                jp = spec if isinstance(spec, str) else spec[0]
                m = root / f'p{i}' / 'manifest.json'
                write_json(m, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                    {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                     'fill': [255, 255, 255], 'auto_clean': False, 'source': jp}]})
                service.index_page(project, m, f'{i:03d}.png', i)
            pre = service.load(project)
            for idx in range(4):
                jp, vis_text, _, _ = pages_spec[idx]
                if vis_text is None:
                    continue
                pg = pre['pages'][idx]
                pg['image_digest'] = f'dig{idx}'
                pg['segments'][0]['visual_ocr'] = {
                    'status': 'proposed', 'origin': 'independent_vision_crop',
                    'based_on_revision': revision(jp), 'image_digest': f'dig{idx}',
                    'main_text': vis_text,
                }
            service.save(project, pre)
            run = service.prepare(project)['data']
            for idx in range(4):
                jp, vis_text, flags, vi = pages_spec[idx]
                gid = run['groups'][idx]['id']
                sid = run['groups'][idx]['targets'][0]['id']
                reply = json.dumps({'translations': [{'id': sid, 'vi': vi, 'flags': flags}]})
                with patch.object(service, 'call_provider', return_value=(reply, {})):
                    service.run_group(project, run['id'], gid)
            state = service.load(project)
            cur_run = state['runs'][-1]
            found = repeating_jp_terms(state, cur_run, cur_run['groups'][4])
            self.assertEqual([item['jp'] for item in found], ['希望の里'])

    def test_hybrid_closed_balloon_without_closed_white_component_disables_auto_clean(self):
        import cv2
        import numpy as np
        from PIL import Image
        from manga_ai.engine import analyse, clean_block_reason
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rgb = np.full((600, 600, 3), 255, np.uint8)
            cv2.ellipse(rgb, (110, 150), (60, 90), 0, 0, 360, (0, 0, 0), 2)
            cv2.putText(rgb, 'ABC', (85, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
            Image.fromarray(rgb).save(root / 'in.png')
            interior = np.zeros((180, 120), np.uint8)
            cv2.ellipse(interior, (60, 90), (55, 85), 0, 0, 360, 255, -1)
            cand = {
                'box': [50, 60, 120, 180], 'interior': interior,
                'detector': 'hybrid_closed_balloon', 'detector_confidence': 0.92,
                'geometry_evidence': 'text_groups_whitespace',
            }
            def words(_rgb, c, _lang, _cancel):
                x, y, w, h = c['box']
                return [{'text': 'こんにちは', 'confidence': 94, 'box': [x + w // 2 - 25, y + h // 2 - 15, 55, 25]}]
            with (patch('manga_ai.balloon_ai.detect', return_value=[cand]),
                  patch('manga_ai.comic_text_ai.detect', return_value=[]),
                  patch('manga_ai.comic_text_ai.detect_multiscale', return_value=[]),
                  patch('manga_ai.bubble_refinement.split_closed_balloons', side_effect=lambda _, cs: cs),
                  patch('manga_ai.head_protection.detect', return_value=[]),
                  patch('manga_ai.model_preview.ctd_mask', side_effect=lambda img: np.zeros(img.shape[:2], np.uint8)),
                  patch('manga_ai.engine.region_ocr', side_effect=words),
                  patch('manga_ai.engine.tesseract_path'),
                  patch('manga_ai.engine.pytesseract.get_languages', return_value=['jpn_vert'])):
                res = analyse(root / 'in.png', root / 'out', lang='jpn_vert', detector='ai')
            self.assertEqual(len(res['regions']), 1)
            region = res['regions'][0]
            self.assertFalse(region['auto_clean'])
            self.assertIn('Bong bóng tách cần hình học khép kín', region['warnings'])
            self.assertIsNotNone(clean_block_reason({'lang': 'jpn_vert', 'width': 600, 'height': 600}, region))

    def test_grayscale_direct_jpeg_and_highres_worker_released_after_batch(self):
        import sys
        from types import SimpleNamespace
        from manga_ai import input_memory, koharu_highres, volume_scan, worker_daemon

        self.assertLessEqual(koharu_highres._IDLE_SECONDS, 60)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            gray_jpg = root / '001.jpg'
            cmyk_jpg = root / '002.jpg'
            Image.new('L', (40, 60), 180).save(gray_jpg)
            Image.new('CMYK', (40, 60), (0, 0, 0, 50)).save(cmyk_jpg)
            self.assertTrue(volume_scan.can_scan(gray_jpg))
            self.assertFalse(volume_scan.can_scan(cmyk_jpg))
            rows = input_memory.inspect_inputs([str(gray_jpg), str(cmyk_jpg)])
            self.assertTrue(rows[0]['direct_jpeg'])
            self.assertFalse(rows[1]['direct_jpeg'])

            project = root / 'p.json'
            service.save_profile(project, {})
            released = []
            fake_hr = SimpleNamespace(release_worker=lambda: (released.append(1) or True))
            with (patch.dict(sys.modules, {'manga_ai.koharu_highres': fake_hr}),
                  patch.object(volume_scan, 'PAGES_ROOT', root / 'pages'),
                  patch.object(volume_scan, 'stage', return_value=[{'page_id': '001.jpg', 'ordinal': 1, 'status': 'fallback'}]),
                  patch.object(volume_scan, 'publish')):
                worker_daemon.scan_and_ocr_batch(
                    str(project), [{'input': str(gray_jpg), 'page_id': '001.jpg', 'ordinal': 1}], {},
                )
            self.assertEqual(len(released), 1)


class P2CoreFixesTests(unittest.TestCase):
    def test_sqlite_migration_backs_up_and_read_only_never_migrates(self):
        import sqlite3
        from manga_ai.translation.series_memory import SCHEMA_VERSION, SeriesMemory
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'series.sqlite3'
            with SeriesMemory(db, create=True) as store:
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            # Downgrade user_version to 3 to simulate a pre-v4 DB.
            with sqlite3.connect(db) as raw:
                raw.execute('PRAGMA user_version=3')
            bak = db.with_suffix('.v3.bak')
            self.assertFalse(bak.exists())
            # read_only=True must reject unmigrated DB without mutating or creating backup.
            with self.assertRaises(ValueError):
                SeriesMemory(db, read_only=True)
            self.assertFalse(bak.exists())
            # Normal open backs up .v3.bak and migrates to v4.
            with SeriesMemory(db) as store:
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertTrue(bak.is_file())
            # read_only=True succeeds on v4 and refuses write transactions.
            with SeriesMemory(db, read_only=True) as ro:
                with self.assertRaises(ValueError):
                    with ro.transaction(write=True):
                        pass

    def test_fts_failure_does_not_bump_user_version_to_4_and_logs_warning(self):
        import sqlite3
        from manga_ai.translation.series_memory import SeriesMemory
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'series.sqlite3'
            with SeriesMemory(db, create=True):
                pass
            with sqlite3.connect(db) as raw:
                raw.execute('PRAGMA user_version=3')
            with (patch.object(SeriesMemory, '_rebuild_fts', return_value=False),
                  self.assertLogs('manga_ai.translation.series_memory', level='WARNING')):
                with SeriesMemory(db) as store:
                    self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 3)
            # Subsequent open with FTS working retries and bumps to 4.
            with SeriesMemory(db) as store:
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 4)

    def test_decide_batch_checks_scope_for_all_statuses_and_rejects_non_dict(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_a = root / 'a.json'
            p_b = root / 'b.json'
            m = root / 'm' / 'manifest.json'
            write_json(m, {'schema': 1, 'width': 20, 'height': 20, 'regions': [
                {'id': 'B001', 'box': [1, 1, 10, 10], 'safe': [1, 1, 10, 10],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': 'テスト'}]})
            cfg_a = {'binding': 'a.binding.json', 'database': 'shared.sqlite3'}
            cfg_b = {'binding': 'b.binding.json', 'database': 'shared.sqlite3'}
            service.index_page(p_a, m, '001.png', 1)
            service.index_page(p_b, m, '001.png', 1)
            reg_a = dispatch({'operation': 'translation_memory', 'project': str(p_a), 'settings': cfg_a,
                              'action': 'register', 'series': 'SeriesA', 'edition': 'ja', 'order_revision': 'v1',
                              'volume': 1, 'chapter': 1, 'create': True})
            src_a, = dispatch({'operation': 'translation_memory', 'project': str(p_a), 'settings': cfg_a,
                               'action': 'sources', 'page_id': '001.png'})
            fact = dispatch({'operation': 'translation_memory', 'project': str(p_a), 'settings': cfg_a,
                             'action': 'propose', 'revision': reg_a['revision'], 'editor': 'ed',
                             'source_ref': src_a['reference'], 'source_revision': src_a['revision'],
                             'kind': 'term', 'subject': 'テスト', 'object': '', 'value': 'Test', 'valid_from': [1, 1, 1]})
            dispatch({'operation': 'translation_memory', 'project': str(p_b), 'settings': cfg_b,
                      'action': 'register', 'series': 'SeriesB', 'edition': 'ja', 'order_revision': 'v1',
                      'volume': 1, 'chapter': 1})
            # Cross-series reject must fail.
            with self.assertRaisesRegex(ValueError, 'không thuộc series'):
                dispatch({'operation': 'translation_memory', 'project': str(p_b), 'settings': cfg_b,
                          'action': 'decide_batch', 'revision': fact['revision'], 'editor': 'ed',
                          'decisions': [{'fact_id': fact['fact_id'], 'status': 'rejected'}]})
            # Non-dict decision item must raise ValueError, not AttributeError.
            with self.assertRaises(ValueError):
                dispatch({'operation': 'translation_memory', 'project': str(p_a), 'settings': cfg_a,
                          'action': 'decide_batch', 'revision': fact['revision'], 'editor': 'ed',
                          'decisions': ['not-a-dict']})

    def test_memory_unavailable_is_reported_and_fail_on_flag_blocks(self):
        from manga_ai.translation import autopilot, series_context
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            m = root / 'm' / 'manifest.json'
            write_json(m, {'schema': 1, 'width': 20, 'height': 20, 'regions': [
                {'id': 'B001', 'box': [1, 1, 10, 10], 'safe': [1, 1, 10, 10],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': 'テスト'}]})
            cfg = {'binding': 'missing.binding.json', 'database': 'missing.sqlite3'}
            service.save_profile(project, {'series_memory': cfg, 'group_size': 1})
            seg = service.index_page(project, m, '001.png', 1)['data']['segments'][0]
            snap = series_context.snapshot(project, cfg, {'targets': [seg]}, {seg['id']: seg}, service.load)
            self.assertEqual(snap['status'], 'unavailable')
            self.assertEqual(snap['error'], 'FileNotFoundError')

            reply = json.dumps({'translations': [{'id': seg['id'], 'vi': 'Test.', 'flags': []}]})
            with patch.object(service, 'call_provider', return_value=(reply, {})):
                rep = autopilot.autopilot(project, auto_exclude=False)
            self.assertEqual(rep['memory_fallback_count'], 1)
            self.assertEqual(rep['memory_fallback_groups'][0]['error'], 'FileNotFoundError')
            self.assertTrue(rep.get('warnings'))

            # With fail_on_memory_unavailable=True, run fails without calling provider.
            run2 = service.prepare(project)['data']
            with patch.object(service, 'call_provider') as cp:
                with self.assertRaisesRegex(ValueError, 'Series Memory không khả dụng'):
                    service.run_group(project, run2['id'], run2['groups'][0]['id'], fail_on_memory_unavailable=True)
            cp.assert_not_called()

    def test_finish_reason_length_and_permanent_errors_park_on_first_pass_and_exit_4(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from manga_ai.cli import main as cli_main
        from manga_ai.translation import autopilot, providers
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            m = root / 'm' / 'manifest.json'
            write_json(m, {'schema': 1, 'width': 20, 'height': 20, 'regions': [
                {'id': 'B001', 'box': [1, 1, 10, 10], 'safe': [1, 1, 10, 10],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': 'テスト'}]})
            service.save_profile(project, {'group_size': 1})
            service.index_page(project, m, '001.png', 1)

            err_exc = providers.ProviderResponseError(
                'API trả kết quả bị cắt do vượt giới hạn max_tokens (finish_reason=length)',
                {'finish_reason': 'length'},
            )
            self.assertEqual(autopilot.classify_error('truncated', {'finish_reason': 'length'}), 'permanent')
            with patch.object(service, 'call_provider', side_effect=err_exc) as cp:
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    code = cli_main(['translate', '--project', str(project), '--no-exclude', '--no-shorten', '--max-attempts', '3'])
            self.assertEqual(cp.call_count, 1, 'finish_reason=length must not retry identical payload')
            self.assertEqual(code, 4, 'permanent error parked on 1st pass -> exit 4')
            rep = json.loads(out.getvalue().splitlines()[1] if out.getvalue().count('{') == 1 else out.getvalue()[out.getvalue().index('\n{'):])
            self.assertTrue(rep['done'])
            self.assertEqual(rep['status'], 'completed_with_failures')
            self.assertEqual(len(rep['parked']), 1)
            self.assertTrue(rep['parked'][0]['permanent'])
            self.assertEqual(rep['failed'][0]['parked'], True)

            # Systemic error must NOT be marked parked=True in failed[].
            run2 = service.prepare(project)['data']
            with patch.object(service, 'call_provider', side_effect=ValueError('API HTTP 401')):
                rep_sys = autopilot.autopilot(project, run_id=run2['id'], auto_exclude=False)
            self.assertTrue(rep_sys['aborted'])
            self.assertEqual(rep_sys['parked'], [])
            self.assertEqual(rep_sys['failed'][0]['parked'], False)

    def test_configure_tessdata_requires_all_languages(self):
        from manga_ai import ocr_runtime
        with TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            tess = fake_root / 'models' / 'tessdata'
            tess.mkdir(parents=True)
            (tess / 'eng.traineddata').write_bytes(b'x')
            fake_mod = fake_root / 'manga_ai' / 'ocr_runtime.py'
            fake_mod.parent.mkdir(parents=True)
            fake_mod.write_text('', encoding='utf-8')
            with (patch.object(ocr_runtime, '__file__', str(fake_mod)),
                  patch.dict(os.environ, {}, clear=True)):
                ocr_runtime.configure_tessdata()
                self.assertNotIn('TESSDATA_PREFIX', os.environ)
                for lang in ocr_runtime.LANGUAGES:
                    (tess / f'{lang}.traineddata').write_bytes(b'x')
                ocr_runtime.configure_tessdata()
                self.assertEqual(os.environ.get('TESSDATA_PREFIX'), str(tess.resolve()))

    def test_art_draft_requires_head_model_and_skips_when_heads_none_and_tracks_flat_masks(self):
        from manga_ai import engine_art_draft
        from manga_ai.engines import _ENGINES
        self.assertIn('models/face/animeheadsv3.onnx', _ENGINES['art_draft'].required_models)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rgb = np.full((120, 120, 3), 240, np.uint8)
            rgb[40:60, 40:60] = 10
            region = {
                'id': 'B001', 'box': [10, 10, 100, 100], 'safe': [15, 15, 90, 90],
                'outline': [[10, 10], [109, 10], [109, 109], [10, 109]],
                'detector': 'ai_balloon', 'auto_clean': False, 'fill': [255, 255, 255],
            }
            manifest = root / 'manifest.json'
            write_json(manifest, {'schema': 1, 'width': 120, 'height': 120, 'regions': [region]})
            Image.fromarray(rgb).save(root / 'original.png')
            with (patch.object(engine_art_draft, 'detect_heads', return_value=None),
                  patch('manga_ai.model_preview.detailed_mask') as det,
                  patch('manga_ai.model_preview.lama_clean') as lama):
                res = engine_art_draft.render(manifest, [{'id': 'B001', 'translation': 'Hi', 'clean': True}])
            det.assert_not_called()
            lama.assert_not_called()
            self.assertEqual(res['applied'], [])
            self.assertEqual(res['skipped'], ['B001'])
            self.assertEqual(res['skip_reason_codes']['B001'], 'HEAD_PROTECTION_UNAVAILABLE')

    def test_koharu_foreign_mask_preserves_orphan_text_for_ocr_but_not_clean(self):
        from manga_ai import koharu_highres as kh
        def rect(x, y, w, h, **kw):
            return dict(box=[x, y, w, h], polygons=[[[x, y], [x + w, y], [x + w, y + h], [x, y + h]]], **kw)
        region = {'id': 'A', 'box': [0, 0, 80, 60]}
        page = {
            'text': [
                rect(10, 10, 15, 20, owner='A'),
                rect(35, 10, 15, 20),  # orphan (no owner)
            ],
            'sfx': [],
        }
        # For OCR crop (ocr=True), orphan text must NOT be masked out.
        self.assertIsNone(kh.foreign_mask(page, region, ocr=True))
        # For clean conflict safety (ocr=False), orphan text IS still flagged as foreign.
        clean_mask = kh.foreign_mask(page, region, ocr=False)
        self.assertIsNotNone(clean_mask)
        self.assertTrue(clean_mask[15, 40])


if __name__ == '__main__':
    unittest.main()
