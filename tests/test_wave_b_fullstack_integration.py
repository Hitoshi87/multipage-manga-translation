"""Wave-B Full-Stack Integration Tests:
- 7 new CLI/daemon RPC operations & input validation
- SFX scan -> translate -> upsert -> placement end-to-end
- Advanced hard-region redraw RPC
- Header/MENU detection & badge preservation RPC
- Context-aware font recommendation RPC (dialogue + SFX)
- Bubble archetype learning summary RPC + engine/feedback_importer pipeline wiring
- Service export_mapping context_font non-breaking integrity_revision invariant
- Baberu skip_blank=True call-site safety with mocked vs real readers
- 5 Desktop Studio backend endpoints (studio_scan_sfx, studio_update_sfx, studio_detect_headers,
  studio_recommend_fonts, studio_advanced_redraw)
- Photoshop ExtendScript ES3 redraw_tools (hardRedrawButton, sfxButton, headerMenuButton) &
  core.jsxinc suggestTextRole parity
- Desktop frontend HTML/TS Wave-B controls check
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from manga_ai import (
    baberu_ocr,
    cli,
    engine,
    engine_learning,
    feedback_importer,
    lettering_styles,
    ocr_highres,
)
try:
    from manga_ai import desktop_studio
except ImportError:
    desktop_studio = None
from manga_ai.io import read_json, validate_manifest, write_json
from manga_ai.translation import service

REPO = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def _make_screentone(height: int, width: int, pitch: int = 6, dot: int = 2, bg: int = 248, ink: int = 55) -> np.ndarray:
    canvas = np.full((height, width, 3), bg, np.uint8)
    for y in range(0, height, pitch):
        for x in range(0, width, pitch):
            canvas[y:min(height, y + dot), x:min(width, x + dot)] = ink
    return canvas


def _make_sfx_test_page(path: Path) -> list[list[int]]:
    """Create a synthetic manga page with one white dialogue bubble and one standalone SFX."""
    img = np.full((700, 560, 3), 252, np.uint8)
    # Bubble at top-right
    bubble_box = [320, 60, 180, 140]
    cv2.ellipse(img, (410, 130), (86, 66), 0, 0, 360, (255, 255, 255), -1)
    cv2.ellipse(img, (410, 130), (86, 66), 0, 0, 360, (15, 15, 15), 3)
    cv2.putText(img, 'HI', (382, 142), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (15, 15, 15), 3, cv2.LINE_AA)
    # Bold standalone SFX outside the bubble
    cv2.putText(img, 'BOOM!', (60, 420), cv2.FONT_HERSHEY_DUPLEX, 2.2, (12, 12, 12), 7, cv2.LINE_AA)
    Image.fromarray(img).save(path)
    return [bubble_box]


def _make_header_menu_page(path: Path) -> None:
    """Create a synthetic manga page with a dark MENU badge above a bold title banner in top 22%."""
    img = np.full((900, 640, 3), 252, np.uint8)
    # Dark pill badge [MENU.115]
    cv2.rectangle(img, (60, 32), (210, 68), (18, 18, 18), -1)
    cv2.putText(img, 'MENU.115', (70, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (250, 250, 250), 2, cv2.LINE_AA)
    # Chapter subtitle directly beneath badge
    cv2.putText(img, 'SPECIAL DISH', (60, 118), cv2.FONT_HERSHEY_DUPLEX, 1.35, (16, 16, 16), 4, cv2.LINE_AA)
    Image.fromarray(img).save(path)


def _make_project_fixture(root: Path, *, text_vi: str = 'Xin chào thế giới!') -> tuple[Path, Path, Path, str]:
    raw_dir = root / 'vol' / 'raw'
    raw_dir.mkdir(parents=True)
    img_path = raw_dir / '001.png'
    _make_sfx_test_page(img_path)

    if desktop_studio is not None:
        created = desktop_studio.create_project({
            'folder': str(raw_dir),
            'project_path': str(root / 'vol' / 'project.json'),
            'series_name': 'The Chef Test',
            'preset': 'balanced',
            'portable': True,
        })
        proj = Path(created['project'])
    else:
        proj = root / 'vol' / 'project.json'
        proj.parent.mkdir(parents=True, exist_ok=True)
        service.save_profile(proj, {
            'series_name': 'The Chef Test',
            'base_url': 'https://api.example.com/v1',
            'model': 'test-model',
            'key_env': 'MANGA_TRANSLATION_API_KEY',
        })
    mdir = root / 'vol' / 'pages' / 'p1'
    mdir.mkdir(parents=True)
    shutil.copyfile(img_path, mdir / 'original.png')
    manifest = {
        'schema': 1,
        'width': 560,
        'height': 700,
        'regions': [
            {
                'id': 'B001',
                'box': [320, 60, 180, 140],
                'safe': [340, 80, 140, 100],
                'outline': [[320, 60], [500, 60], [500, 200], [320, 200]],
                'fill': [255, 255, 255],
                'auto_clean': True,
                'source': 'こんにちは！',
            },
            {
                'id': 'B002',
                'box': [40, 520, 220, 110],
                'safe': [60, 540, 180, 70],
                'fill': [255, 255, 255],
                'auto_clean': True,
                'source': '逃がすかッ！！',
                'jaggedness': 0.72,
            },
        ],
    }
    mpath = mdir / 'manifest.json'
    write_json(mpath, manifest)
    service.index_page(proj, mpath, '001.png', 1)
    run = service.prepare(proj)['data']
    gid = run['groups'][0]['id']
    tids = [t['id'] for t in run['groups'][0]['targets']]
    reply = json.dumps({'translations': [
        {'id': tids[0], 'vi': text_vi, 'flags': []},
        {'id': tids[1], 'vi': 'ĐỪNG HÒNG CHẠY!!', 'flags': []},
    ]})
    with patch.object(service, 'call_provider', return_value=(reply, {'usage': {'prompt_tokens': 80, 'completion_tokens': 30}})):
        service.run_group(proj, run['id'], gid)
    return proj, mpath, mdir / 'original.png', run['id']


class WaveBRpcIntegrationTests(unittest.TestCase):
    def test_sfx_scan_translate_upsert_placement_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig = root / 'original.png'
            bubbles = _make_sfx_test_page(orig)
            manifest_path = root / 'manifest.json'
            manifest = {
                'schema': 1,
                'width': 560,
                'height': 700,
                'regions': [{
                    'id': 'B001',
                    'box': bubbles[0],
                    'safe': [340, 80, 140, 100],
                    'fill': [255, 255, 255],
                    'auto_clean': True,
                    'source': 'テスト',
                }],
            }
            write_json(manifest_path, manifest)
            regions_before = copy.deepcopy(manifest['regions'])

            # 1) sfx_scan_page with manifest + save_manifest=True
            scanned = cli.dispatch({
                'operation': 'sfx_scan_page',
                'manifest': str(manifest_path),
                'save_manifest': True,
                'available_fonts': ['MTOJamai', 'Bangers-Regular', 'Pangolin-Regular'],
            })
            self.assertIn('sfx_regions', scanned)
            self.assertGreaterEqual(len(scanned['sfx_regions']), 1)
            first = scanned['sfx_regions'][0]
            self.assertIn('font_recommendation', first)
            self.assertIn('postscript_font', first['font_recommendation'])
            # Manifest regions must NEVER be mutated
            persisted = validate_manifest(read_json(manifest_path))
            self.assertEqual(persisted['regions'], regions_before)
            self.assertEqual(len(persisted['sfx_regions']), len(scanned['sfx_regions']))

            # 2) sfx_translate RPC
            tr = cli.dispatch({
                'operation': 'sfx_translate',
                'jp': 'ジュワァァ〜',
                'context_hint': 'kitchen fry',
                'box': first['box'],
                'available_fonts': ['Pangolin-Regular', 'MTOJamai'],
            })
            self.assertTrue(tr['matched'])
            self.assertEqual(tr['vi_sfx'], 'Xèo xèo')
            self.assertIn('font_recommendation', tr)
            self.assertEqual(tr['font_recommendation']['role'], 'sfx_sizzle')
            self.assertEqual(tr['font_recommendation']['postscript_font'], 'Pangolin-Regular')

            # 3) sfx_upsert_region RPC + placement
            updated_entry = {
                **first,
                'jp': 'ジュワー',
                'raw_ocr': 'ジュワー',
                'vi_sfx': tr['vi_sfx'],
                'mode': 'gloss_beside',
            }
            up = cli.dispatch({
                'operation': 'sfx_upsert_region',
                'manifest': str(manifest_path),
                'sfx_region': updated_entry,
                'page_size': [560, 700],
            })
            self.assertEqual(up['sfx_region']['id'], first['id'])
            self.assertEqual(up['sfx_region']['vi_sfx'], 'Xèo xèo')
            self.assertEqual(up['placement']['mode'], 'gloss_beside')
            self.assertEqual(up['placement']['text'], '*xèo xèo*')
            self.assertFalse(up['placement']['clean_required'])
            after = validate_manifest(read_json(manifest_path))
            self.assertEqual(after['regions'], regions_before)

            # Validation errors
            with self.assertRaises(ValueError):
                cli.dispatch({'operation': 'sfx_scan_page', 'input': str(orig), 'save_manifest': True})
            with self.assertRaises(ValueError):
                cli.dispatch({'operation': 'sfx_translate', 'jp': 123})
            with self.assertRaises(ValueError):
                cli.dispatch({'operation': 'sfx_upsert_region', 'manifest': str(manifest_path), 'sfx_region': 'bad'})

    def test_advanced_redraw_rpc_screentone_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            canvas = _make_screentone(260, 260, pitch=6, dot=2, bg=246, ink=55)
            # Draw bold black lettering in the middle over screentone
            cv2.putText(canvas, 'SFX', (72, 150), cv2.FONT_HERSHEY_DUPLEX, 1.8, (10, 10, 10), 6, cv2.LINE_AA)
            src = root / 'tone.png'
            Image.fromarray(canvas).save(src)
            out_dir = root / 'out_redraw'

            res = cli.dispatch({
                'operation': 'advanced_redraw',
                'input': str(src),
                'bounds': [55, 85, 205, 175],
                'out': str(out_dir),
                'mode': 'auto',
                'protect_line_art': True,
                'allow_ai_lama': False,
            })
            self.assertGreater(res['changed_pixels'], 50)
            self.assertTrue(Path(res['overlay']).is_file())
            self.assertTrue(Path(res['preview']).is_file())
            self.assertEqual(res['bg_type'], 'screentone')
            self.assertGreaterEqual(res['quality_score'], 0.4)

            with self.assertRaises(ValueError):
                cli.dispatch({'operation': 'advanced_redraw', 'input': str(src), 'bounds': [0, 0, 5, 5], 'out': str(out_dir)})

    def test_header_menu_detect_rpc_and_manifest_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page_img = root / 'original.png'
            _make_header_menu_page(page_img)
            manifest_path = root / 'manifest.json'
            manifest = {
                'schema': 1, 'width': 640, 'height': 900,
                'regions': [{
                    'id': 'B001', 'box': [100, 500, 180, 120], 'safe': [115, 515, 150, 90],
                    'fill': [255, 255, 255], 'auto_clean': True, 'source': 'テスト',
                }],
            }
            write_json(manifest_path, manifest)
            regions_before = copy.deepcopy(manifest['regions'])

            res = cli.dispatch({
                'operation': 'header_menu_detect',
                'manifest': str(manifest_path),
                'save_manifest': True,
            })
            self.assertTrue(res.get('saved'))
            self.assertGreaterEqual(len(res['header_regions']), 1)
            banner = res['header_regions'][0]
            self.assertEqual(banner['kind'], 'chapter_banner')
            self.assertIsNotNone(banner['keep_badge_bounds'])
            # keep_badge_bounds and clean_bounds must not overlap
            kb = banner['keep_badge_bounds']
            cb = banner['clean_bounds']
            inter_x = max(0, min(kb[2], cb[2]) - max(kb[0], cb[0]))
            inter_y = max(0, min(kb[3], cb[3]) - max(kb[1], cb[1]))
            self.assertEqual(inter_x * inter_y, 0)

            saved = validate_manifest(read_json(manifest_path))
            self.assertEqual(saved['regions'], regions_before)
            self.assertEqual(len(saved['header_regions']), len(res['header_regions']))

    def test_context_font_recommend_and_bubble_learning_summary_rpcs(self):
        fonts = ['MTOAstroCity', '000SamaritanTB', 'MTOJamai', 'Itim-Regular', 'Bangers-Regular', 'Pangolin-Regular']
        dlg = cli.dispatch({
            'operation': 'context_font_recommend',
            'kind': 'dialogue',
            'region': {'box': [100, 400, 220, 180], 'jaggedness': 0.7},
            'text_vi': 'ĐỪNG CHẠY!!',
            'text_jp': '逃げるな！！',
            'available_fonts': fonts,
            'page_height': 1440,
        })
        self.assertEqual(dlg['role'], 'shout')
        self.assertEqual(dlg['postscript_font'], 'MTOJamai')
        self.assertTrue(dlg['bold'])

        sfx = cli.dispatch({
            'operation': 'context_font_recommend',
            'kind': 'sfx',
            'region': {'box': [40, 80, 260, 80], 'angle_deg': -20},
            'text_vi': 'XOẸT!',
            'text_jp': 'ザシュッ',
            'available_fonts': fonts,
        })
        self.assertEqual(sfx['role'], 'sfx_slash')
        self.assertEqual(sfx['postscript_font'], 'Bangers-Regular')

        with self.assertRaises(ValueError):
            cli.dispatch({'operation': 'context_font_recommend', 'kind': 'invalid'})

        with tempfile.TemporaryDirectory() as tmp:
            store_file = Path(tmp) / 'engine_learning.json'
            engine_learning.learn_from_page_regions(
                [{'id': 'B001', 'box': [10, 10, 50, 62], 'safe': [14, 14, 42, 54], 'source': 'あっ'}],
                store_path=store_file,
            )
            summary = cli.dispatch({'operation': 'bubble_learning_summary', 'store_path': str(store_file)})
            self.assertEqual(set(summary['archetypes']), set(engine_learning.BUBBLE_ARCHETYPES))
            self.assertIn('archetype_priors', summary)
            self.assertGreaterEqual(summary['archetype_observations']['micro_pill'], 1)
            self.assertIn('safe_inset_ratio', summary['archetype_priors']['micro_pill'])


class WaveBPipelineWiringTests(unittest.TestCase):
    def test_export_mapping_context_fonts_preserve_integrity_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, _, _, run_id = _make_project_fixture(Path(tmp))
            plain = service.export_mapping(proj, run_id, draft=True)['data']['pages'][0]
            with_fonts = service.export_mapping(proj, run_id, draft=True, include_context_fonts=True)['data']['pages'][0]

            # integrity_revision MUST be identical whether include_context_fonts is False or True
            self.assertIsNotNone(plain['integrity_revision'])
            self.assertEqual(plain['integrity_revision'], with_fonts['integrity_revision'])
            # Default mapping rows stay lean; review rows carry context_font; opt-in mapping carries context_font
            self.assertNotIn('context_font', plain['mapping'][0])
            self.assertIn('context_font', plain['review'][0])
            self.assertIn('context_font', with_fonts['mapping'][0])
            self.assertEqual(with_fonts['mapping'][1]['context_font']['role'], 'shout')

            # CLI dispatch passes include_context_fonts cleanly
            via_cli = cli.dispatch({
                'operation': 'translation_draft_mapping',
                'project': str(proj),
                'run_id': run_id,
                'include_context_fonts': True,
            })['data']['pages'][0]
            self.assertEqual(via_cli['integrity_revision'], plain['integrity_revision'])
            self.assertIn('context_font', via_cli['mapping'][0])

    def test_ocr_highres_skip_blank_safety_with_mocks_and_real_baberu(self):
        blank = np.full((48, 48, 3), 255, dtype=np.uint8)
        # Mock reader without skip_blank kwarg must NEVER receive skip_blank
        seen_kwargs = []
        def strict_mock(image, *, cancel=None):
            seen_kwargs.append(('called', cancel))
            return 'モック'
        out = ocr_highres._call_read(strict_mock, blank, cancel=None, skip_blank=True)
        self.assertEqual(out, 'モック')
        self.assertEqual(len(seen_kwargs), 1)

        # Real baberu_ocr.read with skip_blank=True short-circuits blank crops without calling sessions()
        baberu_ocr.clear_crop_cache()
        st = {}
        with patch.object(baberu_ocr, 'sessions', side_effect=AssertionError('sessions must not be called for blank crop')):
            res = ocr_highres._call_read(baberu_ocr.read, blank, cancel=None, stats=st, skip_blank=True)
        self.assertEqual(res, '')
        self.assertTrue(st.get('skipped_blank'))

    def test_engine_analyse_attaches_archetype_and_feedback_importer_learns_only_non_held_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = np.full((320, 260, 3), 240, np.uint8)
            cv2.ellipse(img, (130, 160), (75, 95), 0, 0, 360, (255, 255, 255), -1)
            cv2.ellipse(img, (130, 160), (75, 95), 0, 0, 360, (15, 15, 15), 3)
            cv2.putText(img, 'HI', (105, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (15, 15, 15), 3)
            src = root / 'p.png'
            Image.fromarray(img).save(src)
            out_dir = root / 'scan'
            fake_words = [{'text': 'Hello', 'confidence': 95.0, 'box': [95, 135, 70, 45], 'ocr_pass': 'base'}]
            with patch.dict(os.environ, {
                'MMT_APP_DATA_DIR': str(root / 'scan_appdata'),
                'MMT_SHARED_LIBRARY_DIR': '0',
            }), patch.object(engine, 'ocr_words', return_value=fake_words), \
                 patch.object(engine, 'region_ocr', return_value=fake_words):
                res = engine.analyse(src, out_dir, lang='eng')
            manifest = validate_manifest(read_json(res['manifest']))
            self.assertGreaterEqual(len(manifest['regions']), 1)
            for reg in manifest['regions']:
                self.assertIn(reg.get('archetype'), engine_learning.BUBBLE_ARCHETYPES)

            # Feedback importer feeds engine_learning on non-held-out page, skips held-out page
            proj, _, _, run_id = _make_project_fixture(root)
            state = service.load(proj)
            seg0 = state['pages'][0]['segments'][0]
            row0 = state['runs'][-1]['groups'][0]['results'][0]
            learn_dir = root / 'learn_appdata'
            shared_dir = root / 'shared_library'
            shared_dir.mkdir(parents=True, exist_ok=True)
            # Pre-seed shared library (13 observations) to ensure default store_path=None
            # inherits shared priors instead of resetting observations to 1 on first write.
            shared_store = shared_dir / engine_learning.STORE_FILENAME
            for idx in range(13):
                engine_learning.learn_from_page_regions(
                    [{'id': f'S{idx}', 'box': [10, 10, 120, 90], 'source': 'テスト'}],
                    store_path=shared_store,
                )
            with patch.dict(os.environ, {
                'MMT_APP_DATA_DIR': str(learn_dir),
                'MMT_SHARED_LIBRARY_DIR': str(shared_dir),
            }):
                engine_learning.clear_cache()
                before_obs = sum(engine_learning.summary()['archetype_observations'].values())
                self.assertEqual(before_obs, 13)
                # Held-out page must NOT increment learning store
                feedback_importer.apply_decision(
                    proj,
                    {
                        'decision_id': 'dec_held',
                        'candidate_id': 'c_held',
                        'run_id': run_id,
                        'segment_id': seg0['id'],
                        'region_id': seg0['region_id'],
                        'intent': 'record_only',
                        'reviewer': 'tester',
                        'text': 'Nháp',
                        'held_out': True,
                    },
                    held_out_pages={},
                )
                after_held = sum(engine_learning.summary()['archetype_observations'].values())
                self.assertEqual(after_held, before_obs)

                # Non-held-out decision MUST preserve inherited 13 observations and increment to 14
                feedback_importer.apply_decision(
                    proj,
                    {
                        'decision_id': 'dec_ok',
                        'candidate_id': 'c_ok',
                        'run_id': run_id,
                        'segment_id': seg0['id'],
                        'region_id': seg0['region_id'],
                        'intent': 'approve_lettering',
                        'reviewer': 'tester',
                        'text': 'Xin chào!',
                        'expected_source_revision': row0['source_revision'],
                    },
                    held_out_pages={},
                )
                after_ok = sum(engine_learning.summary()['archetype_observations'].values())
                self.assertEqual(after_ok, before_obs + 1)
                # Original shared store file must remain untouched (13 observations)
                shared_obs = sum(engine_learning.summary(shared_store)['archetype_observations'].values())
                self.assertEqual(shared_obs, 13)


@unittest.skipIf(desktop_studio is None, 'Desktop Studio branch only')
class WaveBDesktopStudioEndpointsTests(unittest.TestCase):
    def test_all_five_studio_endpoints_via_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj, mpath, _, run_id = _make_project_fixture(root)

            # 1) studio_scan_sfx
            sfx_res = cli.dispatch({
                'operation': 'studio_scan_sfx',
                'project': str(proj),
                'page_id': '001.png',
                'save_manifest': True,
            })
            self.assertEqual(sfx_res['page_id'], '001.png')
            self.assertGreaterEqual(sfx_res['count'], 1)
            sfx0 = sfx_res['sfx_regions'][0]
            self.assertIn('font_recommendation', sfx0)
            self.assertIn('placement', sfx0)

            # 2) studio_update_sfx
            up_res = cli.dispatch({
                'operation': 'studio_update_sfx',
                'project': str(proj),
                'page_id': '001.png',
                'sfx_region': {'id': sfx0['id'], 'jp': 'ドン', 'mode': 'replace'},
                'auto_translate': True,
            })
            self.assertEqual(up_res['sfx_region']['vi_sfx'], 'ĐÙNG!')
            self.assertEqual(up_res['placement']['mode'], 'replace')
            self.assertIn('postscript_font', up_res['font_recommendation'])

            # 3) studio_recommend_fonts (page mode + single region mode)
            recs = cli.dispatch({
                'operation': 'studio_recommend_fonts',
                'project': str(proj),
                'page_id': '001.png',
                'run_id': run_id,
            })
            self.assertEqual(len(recs['recommendations']), 2)
            self.assertEqual(recs['recommendations'][1]['recommendation']['role'], 'shout')
            self.assertGreaterEqual(len(recs['sfx_recommendations']), 1)

            single_rec = cli.dispatch({
                'operation': 'studio_recommend_fonts',
                'kind': 'dialogue',
                'region': {'is_cloud': True, 'box': [10, 10, 160, 120]},
                'text_vi': '(Thật sao...)',
            })
            self.assertEqual(single_rec['recommendation']['role'], 'thought')

            # 4) studio_detect_headers on a page with header banner
            _make_header_menu_page(mpath.parent / 'original.png')
            hdr_res = cli.dispatch({
                'operation': 'studio_detect_headers',
                'project': str(proj),
                'page_id': '001.png',
                'save_manifest': True,
            })
            self.assertGreaterEqual(len(hdr_res['header_regions']), 1)
            hdr0 = hdr_res['header_regions'][0]
            self.assertIn('font_recommendation', hdr0)
            self.assertEqual(hdr0['font_recommendation']['role'], 'title_menu')

            # 5) studio_advanced_redraw on header clean_bounds
            rd_res = cli.dispatch({
                'operation': 'studio_advanced_redraw',
                'project': str(proj),
                'page_id': '001.png',
                'bounds': hdr0['clean_bounds'],
                'mode': 'auto',
                'allow_ai_lama': False,
            })
            self.assertGreater(rd_res['changed_pixels'], 0)
            self.assertTrue(Path(rd_res['overlay']).is_file())


@unittest.skipUnless(NODE, 'Node.js required for JSX/TS integration checks')
class WaveBJsxAndFrontendIntegrationTests(unittest.TestCase):
    def test_jsx_redraw_tools_hard_redraw_sfx_and_header_menu_buttons(self):
        script = r"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync('scripts/redraw_tools.jsxinc', 'utf8');
const stylesSrc = fs.readFileSync('scripts/lettering_styles.jsxinc', 'utf8');
const jsonSrc = fs.readFileSync('scripts/json.jsxinc', 'utf8');

function makeContext({selection = [20, 40, 180, 140], dialogChoice = 1, failOverlay = false, sfxModeIdx = 0} = {}) {
  const rpcs = [], overlays = [], history = [], createdSets = [], createdLayers = [], removed = [];
  const px = n => ({as: () => n});
  const savedState = {saved: true};
  const patchDoc = {close() { this.closed = true; }};
  const makeLayerHost = (hostName) => ({
    name: hostName,
    artLayers: {
      add() {
        const layer = {
          host: hostName, name: '', kind: null, rotated: null,
          textItem: {},
          rotate(a) { this.rotated = a; }
        };
        createdLayers.push(layer);
        return layer;
      }
    }
  });
  const doc = {
    width: px(600), height: px(800), resolution: 72, activeHistoryState: savedState,
    selection: { get bounds() { if (!selection) throw Error('no selection'); return selection.map(px); } },
    artLayers: makeLayerHost('doc').artLayers,
    layerSets: Object.assign([], {
      add() {
        const s = makeLayerHost('');
        doc.layerSets.push(s);
        createdSets.push(s);
        return s;
      }
    }),
    suspendHistory(label, action) {
      history.push(label);
      this.activeHistoryState = {step: label};
      vm.runInContext(action, ctx);
    }
  };
  let lastWindow = null;
  const ctx = vm.createContext({
    app: {open() { return patchDoc; }},
    SaveOptions: {DONOTSAVECHANGES: 1},
    LayerKind: {TEXT: 'TEXT'},
    TextType: {POINTTEXT: 'POINTTEXT'},
    Direction: {HORIZONTAL: 'HORIZONTAL'},
    Justification: {CENTER: 'CENTER', LEFT: 'LEFT', RIGHT: 'RIGHT'},
    AnchorPosition: {MIDDLECENTER: 'MC'},
    UnitValue: (v, u) => ({v, u}),
    SolidColor: function () { this.rgb = {}; },
    $: {global: {}},
    root: {fsName: '/tool'},
    File: function (name) { this.fsName = name; this.remove = () => removed.push(name); },
    Window: function (kind, title) {
      const w = {
        kind, title, controls: {}, buttons: {},
        add(type, _, labelOrItems) {
          if (type === 'listbox') {
            const lb = {items: [], selection: null, add(_, t) { const it = {text: t, index: lb.items.length}; lb.items.push(it); return it; }};
            w.controls.listbox = lb;
            return lb;
          }
          if (type === 'dropdownlist') {
            const dd = {items: labelOrItems || [], selection: {index: sfxModeIdx}};
            w.controls.dropdown = dd;
            return dd;
          }
          if (type === 'edittext') {
            const ed = {text: labelOrItems || ''};
            (w.controls.edits = w.controls.edits || []).push(ed);
            return ed;
          }
          if (type === 'checkbox') {
            const cb = {value: false};
            w.controls.checkbox = cb;
            return cb;
          }
          if (type === 'button') {
            const btn = {label: labelOrItems};
            w.buttons[labelOrItems] = btn;
            return btn;
          }
          if (type === 'group') {
            return { add: (t, b, l) => w.add(t, b, l) };
          }
          return {text: labelOrItems || ''};
        },
        show() {
          if (title.indexOf('SFX') >= 0 && w.buttons['Tra từ điển SFX']) {
            w.controls.edits[0].text = 'ジュワー';
            w.buttons['Tra từ điển SFX'].onClick();
            w.controls.dropdown.selection = {index: sfxModeIdx};
          }
          if (title.indexOf('MENU') >= 0 && w.controls.edits && w.controls.edits[0]) {
            w.controls.edits[0].text = 'Món cá chép trứ danh';
          }
          return dialogChoice;
        }
      };
      lastWindow = w;
      return w;
    },
    tick() {},
    run(fn) { fn(); },
    selectedDoc() { return doc; },
    MTA: {
      unique() { return 'u1'; },
      mkdir(fsName) { return {fsName, remove() { removed.push(fsName); }}; },
      snapshot() { return {fsName: '/tool/input.png', remove() { removed.push('input'); }}; },
      duplicateOverlay(target, image, name) {
        if (failOverlay) throw Error('overlay boom');
        overlays.push(name);
      },
      addWhiteStroke(d, l, sz, rgb) { l.stroke = {sz, rgb}; return true; }
    },
    rpc(payload) {
      const p = JSON.parse(JSON.stringify(payload));
      rpcs.push(p);
      if (p.operation === 'advanced_redraw') {
        return {overlay: '/tool/redraw_overlay.png', preview: '/tool/redraw_preview.png', changed_pixels: 240, bg_type: 'screentone', method_used: 'screentone_lattice', quality_score: 0.92};
      }
      if (p.operation === 'sfx_scan_page') {
        return {sfx_regions: [{id: 'SFX001', box: [50, 300, 160, 70], angle_deg: -15, visual_style: 'culinary_sizzle', bg_complexity: 'screentone', redraw_difficulty: 'medium', raw_ocr: '', font_recommendation: {postscript_font: 'Pangolin-Regular', role: 'sfx_sizzle', size_px: 34, bold: true, italic: false, stroke_px: 3, stroke_rgb: [255,255,255], fill_rgb: [175,45,25]}}]};
      }
      if (p.operation === 'sfx_translate') {
        return {matched: true, vi_sfx: 'Xèo xèo', recommended_mode: 'replace', font_recommendation: {postscript_font: 'Pangolin-Regular', role: 'sfx_sizzle', size_px: 36, bold: true, italic: false, stroke_px: 3, stroke_rgb: [255,255,255], fill_rgb: [175,45,25]}};
      }
      if (p.operation === 'header_menu_detect') {
        return {header_regions: [{id: 'HDR001', kind: 'chapter_banner', box: [40, 20, 420, 120], keep_badge_bounds: [40, 20, 180, 60], clean_bounds: [40, 64, 460, 140], suggested_alignment: 'center', recommended_font_role: 'title_menu', ocr_title: ''}]};
      }
      throw Error('unexpected rpc: ' + p.operation);
    }
  });
  vm.runInContext(jsonSrc, ctx);
  vm.runInContext(stylesSrc, ctx);
  vm.runInContext(source, ctx);
  const coverButton = {}, titleButton = {}, hardRedrawButton = {}, sfxButton = {}, headerMenuButton = {};
  let invalidated = 0;
  ctx.MTARedrawTools.install({
    root: ctx.root, rpc: ctx.rpc, tick: ctx.tick, run: ctx.run, selectedDoc: ctx.selectedDoc,
    coverButton, titleButton, hardRedrawButton, sfxButton, headerMenuButton,
    getAvailableFonts: () => ['Pangolin-Regular', '000SamaritanTB'],
    getTitleFont: () => '000SamaritanTB',
    invalidate: () => { invalidated++; },
    closeWindow: () => {}
  });
  return {ctx, doc, savedState, rpcs, overlays, history, createdSets, createdLayers, hardRedrawButton, sfxButton, headerMenuButton, getInvalidated: () => invalidated};
}

// 1) hardRedrawButton happy path + rollback on error
const hOk = makeContext();
hOk.hardRedrawButton.onClick();
assert.strictEqual(hOk.rpcs[0].operation, 'advanced_redraw');
assert.deepStrictEqual(hOk.rpcs[0].bounds, [20, 40, 180, 140]);
assert.strictEqual(hOk.rpcs[0].protect_line_art, true);
assert.deepStrictEqual(hOk.overlays, ['REDRAW — Vùng khó']);
assert.deepStrictEqual(hOk.history, ['Redraw vùng khó']);
assert.strictEqual(hOk.getInvalidated(), 1);

const hFail = makeContext({failOverlay: true});
assert.throws(() => hFail.hardRedrawButton.onClick(), /overlay boom/);
assert.strictEqual(hFail.doc.activeHistoryState, hFail.savedState);

// 2) sfxButton scan -> translate -> replace redraw + styled text layer
const sOk = makeContext({sfxModeIdx: 0});
sOk.sfxButton.onClick();
assert.deepStrictEqual(sOk.rpcs.map(r => r.operation), ['sfx_scan_page', 'sfx_translate', 'advanced_redraw']);
assert.deepStrictEqual(sOk.overlays, ['REDRAW — SFX001']);
assert.strictEqual(sOk.createdSets[0].name, 'SFX — Tiếng động');
assert.strictEqual(sOk.createdLayers[0].textItem.contents, 'Xèo xèo');
assert.strictEqual(sOk.createdLayers[0].textItem.font, 'Pangolin-Regular');
assert.strictEqual(sOk.createdLayers[0].rotated, -15);

// 3) sfxButton gloss_beside skips redraw and wraps *...*
const sGloss = makeContext({sfxModeIdx: 1});
sGloss.sfxButton.onClick();
assert.deepStrictEqual(sGloss.rpcs.map(r => r.operation), ['sfx_scan_page', 'sfx_translate']);
assert.deepStrictEqual(sGloss.overlays, []);
assert.strictEqual(sGloss.createdLayers[0].textItem.contents, '*xèo xèo*');

// 4) headerMenuButton cleans ONLY clean_bounds (never keep_badge_bounds!) and creates TIÊU ĐỀ / MENU layer
const mOk = makeContext();
mOk.headerMenuButton.onClick();
assert.deepStrictEqual(mOk.rpcs.map(r => r.operation), ['header_menu_detect', 'advanced_redraw']);
assert.deepStrictEqual(mOk.rpcs[1].bounds, [40, 64, 460, 140]);
assert.deepStrictEqual(mOk.overlays, ['REDRAW — Tiêu đề / MENU']);
assert.strictEqual(mOk.createdLayers[0].name, 'TIÊU ĐỀ / MENU');
assert.strictEqual(mOk.createdLayers[0].textItem.contents, 'Món cá chép trứ danh');
assert.strictEqual(mOk.createdLayers[0].textItem.font, '000SamaritanTB');

console.log('JSX_WAVE_B_OK');
"""
        proc = subprocess.run([NODE, '-e', script], cwd=REPO, capture_output=True, text=True, check=True)
        self.assertIn('JSX_WAVE_B_OK', proc.stdout)

    def test_suggest_text_role_es3_and_python_parity(self):
        cases = [
            ({'box': [10, 10, 180, 120], 'bubble_font_style': 'dialogue'}, 'ĐỪNG CHẠY!!', 'dialogue'),
            ({'box': [10, 10, 180, 120]}, 'MENU.115: Canh cá', 'box'),
            ({'box': [10, 10, 180, 120]}, '[Tối hôm đó tại Ginza]', 'box'),
            ({'box': [10, 10, 180, 120]}, 'KHÔNG ĐƯỢC!!', 'shout'),
            ({'box': [10, 10, 180, 120]}, 'Cái gì?!', 'shout'),
            ({'box': [10, 10, 180, 120]}, 'Chào buổi sáng.', 'dialogue'),
        ]
        js_code = f"""
const fs = require('fs'), vm = require('vm');
const ctx = {{}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
const cases = {json.dumps([[r, t] for r, t, _ in cases])};
console.log(JSON.stringify(cases.map(([r, t]) => ctx.MTA.suggestTextRole(r, t))));
"""
        proc = subprocess.run([NODE, '-e', js_code], cwd=REPO, capture_output=True, text=True, check=True)
        js_results = json.loads(proc.stdout)
        for (region, text, expected), js_got in zip(cases, js_results):
            if desktop_studio is not None:
                py_got = desktop_studio.suggest_text_role(region, text)
                self.assertEqual(py_got, expected)
            self.assertEqual(js_got, expected)

    @unittest.skipIf(desktop_studio is None, 'Desktop Studio frontend branch only')
    def test_desktop_html_and_ui_helpers_wave_b_controls(self):
        html = (REPO / 'apps/mmt-desktop/index.html').read_text(encoding='utf-8')
        for elem_id in (
            'openSfxAssistBtn', 'openHeaderAssistBtn', 'recommendFontsBtn',
            'sfxModal', 'sfxScanPageBtn', 'sfxQuickJp', 'sfxQuickLookupBtn', 'sfxList',
            'headerModal', 'headerDetectBtn', 'headerList',
        ):
            self.assertIn(f'id="{elem_id}"', html)

        js_code = r"""
const assert = require('node:assert');
const fs = require('node:fs');
const moduleApi = require('node:module');
(async () => {
  const src = fs.readFileSync('apps/mmt-desktop/src/ui_helpers.ts', 'utf8');
  const mod = await import('data:text/javascript;base64,' + Buffer.from(moduleApi.stripTypeScriptTypes(src), 'utf8').toString('base64'));
  const hint = mod.formatContextFontHint({role: 'sfx_sizzle', postscript_font: 'Pangolin-Regular', bold: true});
  assert.match(hint, /Pangolin-Regular/);
  assert.match(hint, /Đậm/);
  assert.match(hint, /SFX Bếp/);
  assert.strictEqual(mod.formatContextFontHint(null), '');
  console.log('UI_HELPERS_WAVE_B_OK');
})();
"""
        proc = subprocess.run([NODE, '-e', js_code], cwd=REPO, capture_output=True, text=True, check=True)
        self.assertIn('UI_HELPERS_WAVE_B_OK', proc.stdout)


if __name__ == '__main__':
    unittest.main()
