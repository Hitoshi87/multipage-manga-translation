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


if __name__ == '__main__':
    unittest.main()
