import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from manga_ai import cli
from manga_ai.io import read_json, write_json
from manga_ai.translation import evidence, grouping, service


class P3OcrAuditAndSelectiveVisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / 'project.json'
        service.save_profile(self.project, {'vision_mode': 'target_crop', 'group_size': 10})

    def add_page(self, page_id, ordinal, regions):
        folder = self.root / page_id.replace('.', '_')
        folder.mkdir(exist_ok=True)
        Image.new('RGB', (300, 400), 'white').save(folder / 'original.png')
        manifest_regions = [
            {
                'id': r.get('id', f'B{i + 1:03}'),
                'box': r.get('box', [20, 20 + i * 50, 120, 40]),
                'safe': r.get('safe', [22, 22 + i * 50, 116, 36]),
                'fill': [255, 255, 255],
                'auto_clean': False,
                'source': r['source'],
            }
            for i, r in enumerate(regions)
        ]
        manifest_path = folder / 'manifest.json'
        write_json(manifest_path, {'schema': 1, 'width': 300, 'height': 400, 'regions': manifest_regions})
        service.index_page(self.project, manifest_path, page_id, ordinal)
        return folder, manifest_path

    def test_sp1_sentinel_baberu_does_not_trigger_blanket_vision_or_pollute_prompt(self):
        self.add_page('001.jpg', 1, [
            {'id': 'B001', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
            {'id': 'B002', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
        ])
        with patch('manga_ai.baberu_ocr.read', side_effect=['はい！', '今日はいい天気ですね']):
            service.auto_ocr_page(self.project, '001.jpg')

        state = service.load(self.project)
        for seg in state['pages'][0]['segments']:
            self.assertEqual(seg['source_provenance']['based_on'], 'baberu')
            self.assertFalse(service._needs_visual_ocr(seg))

        with patch.object(service, 'call_provider') as call:
            res = service.visual_ocr_page(self.project, '001.jpg')['data']
        self.assertEqual(res['attempted'], 0)
        call.assert_not_called()

        run = service.prepare(self.project)['data']
        payload = grouping.payload_for_group(run['groups'][0])
        for row in payload['segments']:
            self.assertNotIn('ocr_alternative', row)
            self.assertNotIn('[AI tìm thấy chữ', json.dumps(row, ensure_ascii=False))

        audit = service.audit_ocr_sources(self.project)['data']
        self.assertEqual(audit['vision_eligibility']['eligible_segments'], 0)
        self.assertEqual(audit['vision_requests']['estimated_batch_requests'], 0)
        self.assertEqual(audit['prompt_payload_ocr']['sentinel_ocr_alternatives'], 0)

    def test_manual_edited_or_verified_ocr_never_retries_vision_and_hides_stale_raw_alternative(self):
        self.add_page('001.jpg', 1, [
            {'id': 'B001', 'source': '誤読１００円'},
            {'id': 'B002', 'source': '古い漢字四文字'},
        ])
        state = service.load(self.project)
        seg1, seg2 = state['pages'][0]['segments']
        service.edit_source(self.project, seg1['id'], '残り1800円', verified=False)
        service.edit_source(self.project, seg2['id'], '藤原代議士さん', verified=True)

        with patch.object(service, 'call_provider') as call:
            res = service.visual_ocr_page(self.project, '001.jpg')['data']
        self.assertEqual(res['attempted'], 0)
        call.assert_not_called()

        # auto_ocr_page must never overwrite manual/verified sources
        with patch('manga_ai.baberu_ocr.read', return_value='上書きテスト'):
            service.auto_ocr_page(self.project, '001.jpg')
        latest = service.load(self.project)['pages'][0]['segments']
        self.assertEqual(latest[0]['jp'], '残り1800円')
        self.assertEqual(latest[1]['jp'], '藤原代議士さん')

        run = service.prepare(self.project)['data']
        payload = grouping.payload_for_group(run['groups'][0])
        for row in payload['segments']:
            self.assertNotIn('ocr_alternative', row)

    def test_stale_revision_image_digest_and_missing_visual_provenance_are_blocked_from_prompt(self):
        self.add_page('001.jpg', 1, [
            {'id': 'B001', 'source': '残り100円'},
            {'id': 'B002', 'source': '残り200円'},
            {'id': 'B003', 'source': '残り300円'},
        ])
        state = service.load(self.project)
        page = state['pages'][0]
        s1, s2, s3 = page['segments']
        # s1: stale source_revision
        s1['visual_ocr'] = {
            'main_text': '残り999円',
            'uncertain': False,
            'furigana': [],
            'status': 'proposed',
            'origin': 'independent_vision_crop',
            'based_on_revision': 'old_revision_hash',
            'image_digest': page['image_digest'],
            'box': list(s1['box']),
        }
        # s2: stale image_digest
        s2['visual_ocr'] = {
            'main_text': '残り888円',
            'uncertain': False,
            'furigana': [],
            'status': 'proposed',
            'origin': 'independent_vision_crop',
            'based_on_revision': s2['source_revision'],
            'image_digest': 'different_image_digest',
            'box': list(s2['box']),
        }
        # s3: missing origin + invalid status (attempted auto-approval)
        s3['visual_ocr'] = {
            'main_text': '残り777円',
            'uncertain': False,
            'furigana': [],
            'status': 'verified',
            'origin': '',
            'based_on_revision': s3['source_revision'],
            'image_digest': page['image_digest'],
            'box': list(s3['box']),
        }
        service.save(self.project, state)

        audit = service.audit_ocr_sources(self.project)['data']
        self.assertEqual(audit['prompt_payload_ocr']['with_valid_visual_ocr'], 0)
        self.assertEqual(audit['prompt_payload_ocr']['stale_visual_ocr_blocked'], 3)
        self.assertEqual(audit['issues_summary']['stale_source_revision'], 1)
        self.assertEqual(audit['issues_summary']['stale_image_digest'], 1)
        self.assertEqual(audit['issues_summary']['missing_visual_provenance'], 1)
        self.assertEqual(audit['issues_summary']['invalid_visual_status'], 1)

        run = service.prepare(self.project)['data']
        payload = grouping.payload_for_group(run['groups'][0])
        for row in payload['segments']:
            self.assertNotIn('independent_visual_transcription', row)

    def test_crop_geometry_changed_with_same_source_image_invalidates_visual_ocr(self):
        _, manifest_path = self.add_page('001.jpg', 1, [{'id': 'B001', 'source': '残り100円'}])
        state = service.load(self.project)
        seg = state['pages'][0]['segments'][0]

        def provider(profile, system, payload):
            return json.dumps({'items': [{'id': seg['id'], 'main_text': '残り100円', 'uncertain': False}]}), {}

        with patch.object(service, 'call_provider', side_effect=provider) as call:
            service.visual_ocr_page(self.project, '001.jpg')
            self.assertEqual(call.call_count, 1)

        saved_seg = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(saved_seg['visual_ocr']['status'], 'proposed')
        self.assertEqual(saved_seg['visual_ocr']['box'], list(saved_seg['box']))

        # Case A: manifest crop box changed while original.png is byte-identical
        manifest = read_json(manifest_path)
        manifest['regions'][0]['box'] = [25, 25, 130, 45]
        manifest['regions'][0]['safe'] = [27, 27, 126, 41]
        write_json(manifest_path, manifest)

        audit_a = service.audit_ocr_sources(self.project)['data']
        self.assertEqual(audit_a['issues_summary']['crop_geometry_mismatch'], 1)
        self.assertEqual(audit_a['issues_summary']['manifest_crop_mismatch'], 1)
        with self.assertRaisesRegex(ValueError, 'Vùng crop'):
            service.visual_ocr_page(self.project, '001.jpg')

        # Restore manifest box, then test Case B: segment['box'] moved vs visual_ocr['box'] (same image_digest)
        manifest['regions'][0]['box'] = [30, 30, 120, 40]
        manifest['regions'][0]['safe'] = [32, 32, 116, 36]
        write_json(manifest_path, manifest)
        st2 = service.load(self.project)
        st2['pages'][0]['segments'][0]['box'] = [30, 30, 120, 40]
        service.save(self.project, st2)

        audit_b = service.audit_ocr_sources(self.project)['data']
        self.assertEqual(audit_b['issues_summary']['stale_crop_geometry'], 1)
        self.assertEqual(audit_b['prompt_payload_ocr']['stale_visual_ocr_blocked'], 1)
        self.assertEqual(audit_b['prompt_payload_ocr']['with_valid_visual_ocr'], 0)

        # Because crop geometry is stale, visual_ocr_page does NOT silently reuse old cache
        with patch.object(service, 'call_provider', side_effect=provider) as call2:
            res2 = service.visual_ocr_page(self.project, '001.jpg')['data']
        self.assertEqual(res2['attempted'], 1)
        self.assertEqual(call2.call_count, 1)

    def test_missing_source_provenance_is_audited_without_blanket_vision_retry(self):
        self.add_page('001.jpg', 1, [{'id': 'B001', 'source': 'こんにちは'}])
        state = service.load(self.project)
        state['pages'][0]['segments'][0].pop('source_provenance', None)
        service.save(self.project, state)

        audit = service.audit_ocr_sources(self.project)['data']
        self.assertEqual(audit['issues_summary']['missing_source_provenance'], 1)
        self.assertEqual(audit['vision_eligibility']['eligible_segments'], 0)
        self.assertEqual(audit['vision_requests']['estimated_batch_requests'], 0)

    def test_diff_classification_separates_formatting_punctuation_and_substantive_preserving_raw(self):
        self.assertEqual(evidence.classify_ocr_diff('大内さん', '大内さん'), 'exact')
        self.assertEqual(evidence.classify_ocr_diff('なんでも今日のために', 'なんでも\n今日のために'), 'formatting_only')
        self.assertEqual(evidence.classify_ocr_diff('大内さん乱暴は．．．', '大内さん乱暴は……'), 'punctuation_only')
        self.assertEqual(evidence.classify_ocr_diff('会社名義の貧産だし', '会社名義の資産だし'), 'substantive')

        self.add_page('001.jpg', 1, [
            {'id': 'B001', 'source': '大内さん乱暴は．．．'},
            {'id': 'B002', 'source': 'この家だって会社名義の貧産だし．．．'},
        ])
        state = service.load(self.project)
        s1, s2 = state['pages'][0]['segments']

        def vis_provider(_, __, payload):
            return json.dumps({'items': [
                {'id': s1['id'], 'main_text': '大内さん\n乱暴は……', 'uncertain': False},
                {'id': s2['id'], 'main_text': 'この家だって会社名義の資産だし……', 'uncertain': False},
            ]}), {}

        with patch.object(service, 'call_provider', side_effect=vis_provider):
            service.visual_ocr_page(self.project, '001.jpg')

        # Raw text preserved verbatim and visual_ocr remains proposed
        after_vis = service.load(self.project)['pages'][0]['segments']
        self.assertEqual(after_vis[0]['jp'], '大内さん乱暴は．．．')
        self.assertEqual(after_vis[0]['visual_ocr']['main_text'], '大内さん\n乱暴は……')
        self.assertEqual(after_vis[0]['visual_ocr']['status'], 'proposed')
        self.assertEqual(after_vis[1]['jp'], 'この家だって会社名義の貧産だし．．．')

        run = service.prepare(self.project)['data']
        group = run['groups'][0]
        reply = {'translations': [
            {'id': s1['id'], 'vi': 'Anh Oouchi đừng nóng!', 'flags': []},
            {'id': s2['id'], 'vi': 'Ngôi nhà này là tài sản công ty...', 'flags': []},
        ]}
        with patch.object(service, 'call_provider', return_value=(json.dumps(reply, ensure_ascii=False), {})):
            results = service.run_group(self.project, run['id'], group['id'])['data']['results']
        self.assertNotIn('ocr_suspect', results[0]['flags'])  # punctuation/newline only
        self.assertIn('ocr_suspect', results[1]['flags'])      # substantive kanji error

    def test_general_risk_signals_preserve_recall_and_cli_audit_separates_three_metrics(self):
        # Mix clean short bubbles + diverse general OCR risk classes (numbers, 4+ kanji, artifact @, long dense kanji)
        self.add_page('001.jpg', 1, [
            {'id': 'B001', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
            {'id': 'B002', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
            {'id': 'B003', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
            {'id': 'B004', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
            {'id': 'B005', 'source': '[AI tìm thấy chữ — cần kiểm tra]'},
        ])
        texts = [
            'うん、わかった',                                                          # clean short -> skip
            'MENU@\n歩く速さで',                                                      # artifact symbol -> eligible
            '２世はの廃棄物処理問題を考える会',                                         # digits + 4+ kanji -> eligible
            'この町にゴミの処理場ができりゃ実際その処理に困っている産業やら会社やらには感謝されるしよぉ絵も入ってくるべさ',  # long dense kanji -> eligible
            'ここんトコ頼みの網の林業もさっぱりの自治体にとっちゃ絵に描いたような一石二鳥だっぺよ',                      # 4+ kanji -> eligible
        ]
        with patch('manga_ai.baberu_ocr.read', side_effect=texts):
            service.auto_ocr_page(self.project, '001.jpg')

        res = cli.dispatch({
            'operation': 'translation_audit_ocr',
            'project': str(self.project),
            'worker_scope': str(self.project),
        })['data']
        self.assertEqual(res['vision_eligibility']['total_segments'], 5)
        self.assertEqual(res['vision_eligibility']['eligible_segments'], 4)
        self.assertEqual(res['vision_requests']['uncached_eligible_segments'], 4)
        self.assertEqual(res['vision_requests']['estimated_batch_requests'], 1)  # 4 crops share 1 request (<=8)
        self.assertEqual(res['prompt_payload_ocr']['segments_ready_for_prompt'], 5)
        self.assertEqual(res['prompt_payload_ocr']['sentinel_ocr_alternatives'], 0)


if __name__ == '__main__':
    unittest.main()
