"""Comprehensive offline tests for SFX engine, advanced hard-region redraw, and header/menu assist."""
from __future__ import annotations

import copy
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from PIL import Image

from manga_ai.advanced_redraw import redraw_hard_region
from manga_ai.cover_redraw import redraw_cover, redraw_cover_hard
from manga_ai.engine import Cancelled
from manga_ai.header_menu_assist import (
    detect_header_menu_regions,
    is_episode_badge_text,
    upsert_header_regions,
)
from manga_ai.io import validate_manifest
from manga_ai.sfx_engine import (
    JP_VI_SFX_LEXICON,
    plan_sfx_placement,
    scan_page_sfx,
    translate_sfx_jp,
    upsert_sfx_region,
)
from manga_ai.title_redraw import (
    redraw_title_region,
    title_contours,
    title_contours_advanced,
)


def _make_screentone(height: int, width: int, pitch: int = 6, dot: int = 2, bg: int = 248, ink: int = 50) -> np.ndarray:
    """Create a crisp periodic halftone dot pattern."""
    canvas = np.full((height, width, 3), bg, np.uint8)
    for y in range(0, height, pitch):
        for x in range(0, width, pitch):
            canvas[y:min(height, y + dot), x:min(width, x + dot)] = ink
    return canvas


def _draw_rotated_text(
    canvas: np.ndarray,
    text: str,
    center: tuple[int, int],
    angle_deg: float,
    *,
    font_scale: float = 1.6,
    thickness: int = 5,
    color=(18, 18, 18),
) -> None:
    """Draw rotated text onto canvas; positive angle_deg tilts downward to the right (image coords)."""
    (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
    pad = max(tw, th) + 40
    tmp = np.zeros((pad * 2, pad * 2), np.uint8)
    org = (pad - tw // 2, pad + th // 2)
    cv2.putText(tmp, text, org, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 255, thickness, cv2.LINE_AA)
    # OpenCV getRotationMatrix2D uses counter-clockwise positive angles -> negate for image-space clockwise angle
    mat = cv2.getRotationMatrix2D((pad, pad), -angle_deg, 1.0)
    rot = cv2.warpAffine(tmp, mat, (pad * 2, pad * 2), flags=cv2.INTER_LINEAR)
    cx, cy = center
    h, w = canvas.shape[:2]
    y0, y1 = max(0, cy - pad), min(h, cy + pad)
    x0, x1 = max(0, cx - pad), min(w, cx + pad)
    sub = rot[y0 - (cy - pad):y1 - (cy - pad), x0 - (cx - pad):x1 - (cx - pad)]
    mask = sub > 110
    canvas[y0:y1, x0:x1][mask] = color


class SfxLexiconTests(unittest.TestCase):
    def test_lexicon_size_and_required_fields(self):
        self.assertGreaterEqual(len(JP_VI_SFX_LEXICON), 130)
        required_keys = {
            "matched",
            "canonical_jp",
            "vi_sfx",
            "vi_gloss",
            "category",
            "recommended_mode",
            "recommended_font_role",
            "stroke_color",
            "fill_color",
        }
        res = translate_sfx_jp("ジュワァ")
        self.assertEqual(set(res.keys()), required_keys)
        self.assertTrue(res["matched"])
        self.assertEqual(res["vi_sfx"], "Xèo xèo")

    def test_culinary_and_manga_variants_normalize_cleanly(self):
        cases = [
            # Culinary & kitchen variants (elongations, hiragana, halfwidth, punctuation, spaces)
            ("ジュワァァ〜ッ", "Xèo xèo"),
            ("ジュワー！！", "Xèo xèo"),
            ("じゅわ〜", "Xèo xèo"),
            ("ｼﾞｭﾜｧ", "Xèo xèo"),
            ("ジ ュ ワ ァ", "Xèo xèo"),
            ("グツグツグツ…", "Sùng sục"),
            ("ぐつぐつ〜", "Sùng sục"),
            ("コトッ", "Cạch"),
            ("コトンッ", "Cạch"),
            ("サクッ", "Rộp"),
            ("パリィッ", "Giòn tan"),
            ("ゴクッ", "Ực"),
            ("ゴクリッ", "Ực"),
            ("モグモグモグ", "Nhoàm nhoàm"),
            ("カチャッ", "Lách cách"),
            ("シュゥゥッ", "Soạt"),
            ("フワァァ〜", "Thoang thoảng"),
            # Dramatic / atmosphere
            ("ゴゴゴゴ…", "Ầm ầm"),
            ("ごごごごご！！", "Ầm ầm"),
            ("シーーン…", "Im phăng phắc"),
            ("ザワザワザワ", "Xôn xao"),
            ("ピリピリッ", "Căng thẳng"),
            ("ズゥゥゥーン", "Nặng trĩu"),
            # Action / impact / motion
            ("ドーーーーン！！", "ĐÙNG!"),
            ("ﾄﾞｰﾝ", "ĐÙNG!"),
            ("ドンッ", "ĐÙNG!"),
            ("バァァンッ！", "RẦM!"),
            ("バタンッ", "RẦM!"),
            ("サァッ", "Vụt"),
            ("バッ！", "Phắt"),
            ("ギュッ", "Siết chặt"),
            # Emotion / heartbeat / facial (keep 1x vs 2x distinct!)
            ("ドキッ", "Thịch"),
            ("ドキドキッ", "Thình thịch"),
            ("ニコッ", "Tủm tỉm"),
            ("ニヤッ", "Nhếch mép"),
            ("ゾクッ", "Rùng mình"),
            ("ビクッ", "Giật thót"),
            ("ハッ！", "Chợt!"),
            ("チラッ", "Liếc"),
            ("ため息…", "Thở dài"),
            ("ハァァ〜", "Haizz"),
        ]
        for raw, expected_vi in cases:
            with self.subTest(raw=raw):
                out = translate_sfx_jp(raw)
                self.assertTrue(out["matched"], f"Failed to match {raw!r}")
                self.assertEqual(out["vi_sfx"], expected_vi)
                self.assertTrue(out["vi_gloss"])

    def test_context_hint_disambiguation_and_hard_bg_mode(self):
        chop = translate_sfx_jp("トントントン", context_hint="dao băm trên thớt bếp")
        knock = translate_sfx_jp("トントン", context_hint="gõ cửa phòng")
        self.assertEqual(chop["vi_sfx"], "Băm đều")
        self.assertEqual(knock["vi_sfx"], "Cộc cộc")

        fire = translate_sfx_jp("パチパチパチ", context_hint="lửa dầu chiên")
        clap = translate_sfx_jp("パチパチ", context_hint="vỗ tay khen")
        self.assertEqual(fire["vi_sfx"], "Lách tách")
        self.assertEqual(clap["vi_sfx"], "Bốp bốp")

        hard = translate_sfx_jp("ジュワァ", context_hint="complex_art hard")
        self.assertEqual(hard["recommended_mode"], "gloss_beside")

        unmatched = translate_sfx_jp("謎不明音")
        self.assertFalse(unmatched["matched"])
        self.assertEqual(unmatched["recommended_mode"], "gloss_beside")

    def test_every_lexicon_entry_roundtrips_and_handles_empty_inputs(self):
        for canonical in JP_VI_SFX_LEXICON:
            res = translate_sfx_jp(canonical)
            self.assertTrue(res["matched"], f"Entry {canonical!r} failed round-trip")
            self.assertEqual(res["canonical_jp"], canonical)
            self.assertTrue(res["vi_sfx"])
            self.assertEqual(len(res["stroke_color"]), 3)
            self.assertEqual(len(res["fill_color"]), 3)
        for empty in ("", "   ", "！？…", None):
            res = translate_sfx_jp(empty)
            self.assertFalse(res["matched"])
            self.assertEqual(res["vi_sfx"], "")


class SfxScannerAndManifestTests(unittest.TestCase):
    def test_scan_page_sfx_detects_orientations_and_rejects_panels_bubbles_halftone(self):
        h, w = 900, 720
        page = np.full((h, w, 3), 252, np.uint8)

        # 1) Straight horizontal & vertical panel borders (must NOT be detected as SFX)
        cv2.rectangle(page, (30, 30), (690, 870), (15, 15, 15), 4)
        cv2.line(page, (30, 440), (690, 440), (15, 15, 15), 4)
        cv2.line(page, (360, 30), (360, 440), (15, 15, 15), 4)

        # 2) Screentone halftone patch in top-right panel (tiny dots must NOT be detected as SFX)
        tone = _make_screentone(170, 260, pitch=6, dot=2, bg=252, ink=45)
        page[60:230, 390:650] = tone

        # 3) Speech bubble with bold text inside (must be excluded via bubble_boxes)
        bubble_box = [420, 250, 220, 150]
        cv2.ellipse(page, (530, 325), (105, 70), 0, 0, 360, (252, 252, 252), -1)
        cv2.ellipse(page, (530, 325), (105, 70), 0, 0, 360, (15, 15, 15), 3)
        cv2.putText(page, "TALK", (455, 340), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 15, 15), 4)

        # 4) Standalone horizontal heavy SFX in top-left panel
        cv2.putText(page, "BOOM", (75, 200), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (12, 12, 12), 9, cv2.LINE_AA)

        # 5) Standalone slanted SFX (~28 degrees) in bottom-left region
        _draw_rotated_text(page, "SIZZLE", (215, 650), angle_deg=28.0, font_scale=1.5, thickness=6)

        # 6) Standalone vertical SFX stacked top-to-bottom on bottom-right
        for idx, ch in enumerate("BAM!"):
            cv2.putText(page, ch, (540, 520 + idx * 54), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (14, 14, 14), 6, cv2.LINE_AA)

        results = scan_page_sfx(
            page,
            bubble_boxes=[bubble_box],
            ocr_fn=lambda crop, box: "ジュワァ" if box[1] > 450 and box[0] < 400 else "ドーン",
        )

        self.assertEqual(len(results), 3, f"Expected exactly 3 SFX clusters, got {results}")
        ids = [r["id"] for r in results]
        self.assertEqual(ids, ["SFX001", "SFX002", "SFX003"])

        # Ensure none overlap the speech bubble or span panel border height/width
        for item in results:
            bx, by, bw, bh = item["box"]
            self.assertLess(bw, 500)
            self.assertLess(bh, 500)
            self.assertGreaterEqual(item["angle_deg"], -60.0)
            self.assertLessEqual(item["angle_deg"], 60.0)
            self.assertIn(item["orientation"], ("horizontal", "vertical", "slanted"))
            self.assertIn(
                item["visual_style"],
                ("impact_heavy", "speed_slash", "tremble_horror", "soft_ambient", "culinary_sizzle", "handwritten_note"),
            )
            self.assertIn(item["bg_complexity"], ("flat_paper", "screentone", "complex_art"))
            self.assertIn(item["redraw_difficulty"], ("easy", "medium", "hard"))
            # Verify bubble exclusion
            ox = max(0, min(bx + bw, bubble_box[0] + bubble_box[2]) - max(bx, bubble_box[0]))
            oy = max(0, min(by + bh, bubble_box[1] + bubble_box[3]) - max(by, bubble_box[1]))
            self.assertEqual(ox * oy, 0)

        orientations = {r["orientation"] for r in results}
        self.assertEqual(orientations, {"horizontal", "vertical", "slanted"})

        slanted = next(r for r in results if r["orientation"] == "slanted")
        self.assertGreaterEqual(abs(slanted["angle_deg"]), 16.0)
        self.assertLessEqual(abs(slanted["angle_deg"]), 42.0)
        self.assertEqual(slanted["raw_ocr"], "ジュワァ")
        self.assertEqual(slanted["translation"]["vi_sfx"], "Xèo xèo")

    def test_scan_page_sfx_with_explicit_text_mask_and_screentone_bg(self):
        page = _make_screentone(360, 420, pitch=6, dot=2, bg=248, ink=55)
        mask = np.zeros((360, 420), np.uint8)
        cv2.putText(page, "ZAP", (130, 190), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (10, 10, 10), 8)
        cv2.putText(mask, "ZAP", (130, 190), cv2.FONT_HERSHEY_SIMPLEX, 2.0, 255, 8)
        found = scan_page_sfx(page, bubble_boxes=[], text_mask=mask)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["bg_complexity"], "screentone")
        self.assertEqual(found[0]["redraw_difficulty"], "medium")

    def test_upsert_sfx_region_is_non_destructive_and_plans_both_modes(self):
        manifest = {
            "schema": 1,
            "width": 600,
            "height": 800,
            "regions": [
                {
                    "id": "B001",
                    "box": [40, 40, 160, 120],
                    "safe": [55, 55, 130, 90],
                    "fill": [255, 255, 255],
                    "auto_clean": True,
                }
            ],
        }
        regions_snapshot = copy.deepcopy(manifest["regions"])

        added = upsert_sfx_region(
            manifest,
            {
                "box": [260, 300, 150, 70],
                "angle_deg": 24.5,
                "redraw_difficulty": "easy",
                "raw_ocr": "ジュワァ",
                "vi_sfx": "Xèo xèo",
            },
        )
        self.assertEqual(added["id"], "SFX001")
        self.assertEqual(added["mode"], "replace")
        # Update existing SFX001
        upsert_sfx_region(
            manifest,
            {
                "id": "SFX001",
                "box": [260, 300, 150, 70],
                "angle_deg": -22.0,
                "redraw_difficulty": "hard",
                "vi_sfx": "Xèo xèo",
            },
        )
        self.assertEqual(len(manifest["sfx_regions"]), 1)
        self.assertEqual(manifest["sfx_regions"][0]["mode"], "gloss_beside")
        # Output Integrity Gate: manifest['regions'] untouched & manifest passes validate_manifest!
        self.assertEqual(manifest["regions"], regions_snapshot)
        validate_manifest(manifest)

        # Build test image: noisy art on right of SFX, quiet white paper on left
        img = np.full((800, 600, 3), 250, np.uint8)
        rng = np.random.default_rng(7)
        img[260:420, 415:595] = rng.integers(10, 240, size=(160, 180, 3), dtype=np.uint8)

        replace_plan = plan_sfx_placement(manifest["sfx_regions"][0], img, mode="replace")
        self.assertEqual(replace_plan["mode"], "replace")
        self.assertEqual(replace_plan["angle_deg"], -22.0)
        self.assertTrue(replace_plan["clean_required"])
        self.assertTrue(replace_plan["stroke"]["enabled"])
        self.assertEqual(replace_plan["anchor"], [260 + 75, 300 + 35])

        gloss_plan = plan_sfx_placement(
            manifest["sfx_regions"][0],
            img,
            bubble_boxes=[[40, 40, 160, 120]],
        )
        self.assertEqual(gloss_plan["mode"], "gloss_beside")
        self.assertEqual(gloss_plan["text"], "*xèo xèo*")
        self.assertFalse(gloss_plan["clean_required"])
        # Must prefer quiet left/top/bottom margin over noisy right margin and avoid SFX overlap
        self.assertNotEqual(gloss_plan["margin_side"], "right")
        gx, gy, gw, gh = gloss_plan["placement_box"]
        sx, sy, sw, sh = manifest["sfx_regions"][0]["box"]
        overlap = max(0, min(gx + gw, sx + sw) - max(gx, sx)) * max(0, min(gy + gh, sy + sh) - max(gy, sy))
        self.assertEqual(overlap, 0)

        # Validation guards on upsert_sfx_region
        with self.assertRaises(ValueError):
            upsert_sfx_region(manifest, {"id": "B001", "box": [10, 10, 40, 40]})
        with self.assertRaises(ValueError):
            upsert_sfx_region(manifest, {"id": "SFX002", "box": [550, 10, 100, 40]})
        with self.assertRaises(ValueError):
            upsert_sfx_region(manifest, {"id": "SFX002", "box": [10, 10, 40, 40], "mode": "bad_mode"})

    def test_scan_page_sfx_negative_slant_white_on_dark_and_clean_page_rejection(self):
        # 1) Pure panel grid + halftone dots without SFX -> returns []
        blank = np.full((600, 500, 3), 252, np.uint8)
        cv2.rectangle(blank, (20, 20), (480, 580), (15, 15, 15), 4)
        cv2.line(blank, (20, 300), (480, 300), (15, 15, 15), 4)
        blank[60:240, 60:440] = _make_screentone(180, 380, pitch=6, dot=2, bg=252, ink=45)
        self.assertEqual(scan_page_sfx(blank), [])

        # 2) Negative slant (-30 deg) + white-on-dark panel SFX
        page = np.full((600, 600, 3), 250, np.uint8)
        _draw_rotated_text(page, "SLASH!", (180, 160), angle_deg=-30.0, font_scale=1.4, thickness=5)
        cv2.rectangle(page, (60, 320), (540, 540), (20, 20, 24), -1)
        cv2.putText(page, "WHAM", (140, 460), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (248, 248, 248), 9, cv2.LINE_AA)

        found = scan_page_sfx(page)
        self.assertEqual(len(found), 2, f"Expected negative-slant + white-on-dark SFX, got {found}")
        slanted = next(r for r in found if r["orientation"] == "slanted")
        self.assertLessEqual(slanted["angle_deg"], -16.0)
        self.assertGreaterEqual(slanted["angle_deg"], -45.0)


class AdvancedRedrawTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_screentone_periodic_halftone_reconstruction_without_blur(self):
        clean_tone = _make_screentone(260, 320, pitch=6, dot=2, bg=248, ink=48)
        damaged = clean_tone.copy()
        cv2.putText(damaged, "DON", (95, 160), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (12, 12, 12), 8, cv2.LINE_AA)
        src_path = self.root / "tone.png"
        Image.fromarray(damaged).save(src_path)

        bounds = [75, 90, 255, 185]
        result = redraw_hard_region(src_path, bounds, self.root / "out_tone", allow_ai_lama=False)

        self.assertEqual(result["bg_type"], "screentone")
        self.assertIn(result["method_used"], ("screentone_lattice", "screentone_patch_tile"))
        self.assertGreater(result["changed_pixels"], 400)
        self.assertGreaterEqual(result["quality_score"], 0.80)
        self.assertTrue(Path(result["overlay"]).is_file())
        self.assertTrue(Path(result["preview"]).is_file())

        with Image.open(result["overlay"]) as ov_img:
            overlay = np.asarray(ov_img)
        self.assertEqual(overlay.shape, (260, 320, 4))

        # Apply overlay and compare against ground-truth clean halftone!
        composited = damaged.copy()
        alpha = overlay[:, :, 3] == 255
        composited[alpha] = overlay[alpha, :3]

        # Outside bounds must be strictly untouched
        outside = np.ones((260, 320), bool)
        outside[90:185, 75:255] = False
        self.assertFalse(np.any(overlay[outside, 3]))

        # Inside the erased region, MAE against clean ground-truth halftone must be tiny (crisp dots, not blur!)
        mae = float(np.abs(composited[90:185, 75:255].astype(np.float32) - clean_tone[90:185, 75:255].astype(np.float32)).mean())
        self.assertLess(mae, 5.0, f"Screentone restoration MAE too high: {mae}")

    def test_structural_line_art_guard_preserves_continuous_lines_behind_sfx(self):
        # White paper with a continuous 2px horizontal line crossing the ENTIRE marquee right behind bold SFX
        img = np.full((240, 340, 3), 252, np.uint8)
        cv2.line(img, (10, 120), (330, 120), (20, 20, 20), 2)
        # Also a second independent diagonal line crossing top->right away from the SFX
        cv2.line(img, (240, 20), (320, 220), (20, 20, 20), 2)
        # Bold SFX drawn directly across the horizontal line
        cv2.putText(img, "BAM", (95, 145), cv2.FONT_HERSHEY_SIMPLEX, 1.9, (18, 18, 18), 11)

        src_path = self.root / "line_art.png"
        Image.fromarray(img).save(src_path)
        bounds = [40, 50, 300, 195]

        result = redraw_hard_region(
            src_path,
            bounds,
            self.root / "out_line",
            protect_line_art=True,
            allow_ai_lama=False,
        )
        self.assertGreater(result["changed_pixels"], 400)

        with Image.open(result["overlay"]) as ov_img:
            overlay = np.asarray(ov_img)

        # 1) The untouched portion of the horizontal line left of "BAM" (x=45..88, y=120) must have alpha == 0!
        self.assertFalse(np.any(overlay[119:122, 45:88, 3] > 0), "Protected horizontal line was erased!")
        # 2) The independent diagonal line entering top & exiting bottom/right must have alpha == 0!
        diag_mask = np.zeros((240, 340), bool)
        for y in range(55, 190):
            x = int(round(240 + (y - 20) * (80 / 200)))
            if 240 <= x < 296:
                diag_mask[y, x] = True
        self.assertFalse(np.any(overlay[diag_mask, 3] > 0), "Protected diagonal line was erased!")
        # 3) Bold SFX pixels well off the horizontal line (e.g. y=95..112 in the text core) MUST be erased!
        sfx_core = (img[95:112, 95:230, 0] < 40)
        self.assertTrue(np.any(sfx_core))
        self.assertGreater(float(np.mean(overlay[95:112, 95:230, 3][sfx_core] == 255)), 0.90)
        # 4) Collinear bridge reconnects the interrupted horizontal line smoothly across the erased SFX!
        comp = img.copy()
        alpha = overlay[:, :, 3] == 255
        comp[alpha] = overlay[alpha, :3]
        self.assertGreater(int((comp[120, 95:225, 0] < 100).sum()), 115)
        self.assertEqual(int((comp[105, 95:225, 0] < 100).sum()), 0)

    def test_noisy_tilted_screentone_affine_gradient_and_white_on_dark_flat(self):
        # 1) Tilted diamond halftone with mild noise -> screentone_patch_tile
        h, w = 240, 280
        yy, xx = np.indices((h, w))
        diamond = (((xx + yy) % 8 < 2) & ((xx - yy) % 8 < 2))
        clean = np.full((h, w, 3), 246, np.uint8)
        clean[diamond] = 48
        rng = np.random.default_rng(12)
        noisy_clean = np.clip(clean.astype(int) + rng.integers(-4, 5, size=clean.shape), 0, 255).astype(np.uint8)
        damaged = noisy_clean.copy()
        cv2.putText(damaged, "POW", (70, 145), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (10, 10, 10), 8, cv2.LINE_AA)
        p_tone = self.root / "diamond_tone.png"
        Image.fromarray(damaged).save(p_tone)

        res_tone = redraw_hard_region(p_tone, [50, 75, 230, 175], self.root / "out_diamond", allow_ai_lama=False)
        self.assertEqual(res_tone["bg_type"], "screentone")
        self.assertIn(res_tone["method_used"], ("screentone_lattice", "screentone_patch_tile"))
        with Image.open(res_tone["overlay"]) as ov_img:
            ov = np.asarray(ov_img)
        comp = damaged.copy()
        comp[ov[:, :, 3] == 255] = ov[ov[:, :, 3] == 255, :3]
        mae = float(np.abs(comp[75:175, 50:230].astype(np.float32) - noisy_clean[75:175, 50:230].astype(np.float32)).mean())
        self.assertLess(mae, 10.0)

        # 2) Smooth linear affine gradient -> affine_gradient
        grad = np.zeros((200, 260, 3), np.uint8)
        for x in range(260):
            v = int(80 + x * 0.55)
            grad[:, x] = (v, min(255, v + 10), max(0, v - 10))
        grad_dmg = grad.copy()
        cv2.putText(grad_dmg, "HI", (90, 125), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (15, 15, 15), 7, cv2.LINE_AA)
        p_grad = self.root / "grad.png"
        Image.fromarray(grad_dmg).save(p_grad)
        res_grad = redraw_hard_region(p_grad, [65, 55, 200, 155], self.root / "out_grad", allow_ai_lama=False)
        self.assertEqual(res_grad["bg_type"], "gradient_or_art")
        self.assertEqual(res_grad["method_used"], "affine_gradient")
        self.assertGreaterEqual(res_grad["quality_score"], 0.90)

        # 3) White text on flat dark panel + noop on clean region
        dark = np.full((180, 220, 3), (24, 24, 28), np.uint8)
        p_noop = self.root / "dark_noop.png"
        Image.fromarray(dark).save(p_noop)
        res_noop = redraw_hard_region(p_noop, [30, 30, 190, 150], self.root / "out_noop", allow_ai_lama=False)
        self.assertEqual(res_noop["changed_pixels"], 0)
        self.assertIsNone(res_noop["overlay"])

        dark_txt = dark.copy()
        cv2.putText(dark_txt, "GO!", (55, 115), cv2.FONT_HERSHEY_SIMPLEX, 1.7, (250, 250, 250), 6, cv2.LINE_AA)
        p_dark = self.root / "dark_txt.png"
        Image.fromarray(dark_txt).save(p_dark)
        res_dark = redraw_hard_region(p_dark, [35, 45, 185, 145], self.root / "out_dark", allow_ai_lama=False)
        self.assertEqual(res_dark["bg_type"], "flat")
        self.assertEqual(res_dark["method_used"], "flat_paper")
        self.assertGreater(res_dark["changed_pixels"], 300)

    def test_outlined_glyphs_and_white_on_dark_and_offline_fallback(self):
        # 1) White-on-dark with subtle gradient -> offline NS + directional patch / gradient
        yy, xx = np.mgrid[0:220, 0:280]
        bg = np.stack([
            np.clip(35 + xx * 0.15, 0, 255),
            np.clip(40 + yy * 0.12, 0, 255),
            np.clip(55 + xx * 0.10, 0, 255),
        ], axis=2).astype(np.uint8)
        # Add directional stripes so it's complex art rather than pure affine gradient
        striped = bg.copy()
        striped[::12, :] = np.clip(striped[::12, :].astype(int) + 30, 0, 255).astype(np.uint8)
        img = striped.copy()
        # Outlined dark letter with thick white halo on dark striped background
        cv2.putText(img, "KO", (80, 140), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (250, 250, 250), 14, cv2.LINE_AA)
        cv2.putText(img, "KO", (80, 140), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (15, 15, 15), 6, cv2.LINE_AA)
        src_path = self.root / "outlined_dark.png"
        Image.fromarray(img).save(src_path)

        res_offline = redraw_hard_region(src_path, [50, 60, 230, 175], self.root / "out_off", allow_ai_lama=False)
        self.assertEqual(res_offline["method_used"], "ns_directional_patch")
        self.assertGreater(res_offline["changed_pixels"], 500)

        with Image.open(res_offline["overlay"]) as ov_img:
            overlay = np.asarray(ov_img)
        # Both white halo pixels AND dark core pixels inside "KO" must be erased
        white_halo = (img[75:150, 75:210, 0] > 230)
        dark_core = (img[75:150, 75:210, 0] < 25)
        self.assertGreater(float(np.mean(overlay[75:150, 75:210, 3][white_halo] == 255)), 0.85)
        self.assertGreater(float(np.mean(overlay[75:150, 75:210, 3][dark_core] == 255)), 0.85)

        # 2) Mocked LaMa ONNX path works when allow_ai_lama=True, and falls back when model unavailable
        with mock.patch("manga_ai.advanced_redraw._try_lama_inpaint", return_value=striped[:220, :280]) as mock_lama:
            res_lama = redraw_hard_region(src_path, [50, 60, 230, 175], self.root / "out_lama", allow_ai_lama=True)
            self.assertEqual(res_lama["method_used"], "lama_onnx")
            self.assertTrue(mock_lama.called)

        with mock.patch("manga_ai.advanced_redraw._try_lama_inpaint", return_value=None):
            res_fb = redraw_hard_region(src_path, [50, 60, 230, 175], self.root / "out_fb", allow_ai_lama=True)
            self.assertEqual(res_fb["method_used"], "ns_directional_patch")

    def test_validation_and_cancellation(self):
        img = np.full((120, 160, 3), 250, np.uint8)
        src = self.root / "small.png"
        Image.fromarray(img).save(src)
        with self.assertRaises(ValueError):
            redraw_hard_region(src, [-1, 10, 80, 80], self.root / "bad")
        with self.assertRaises(ValueError):
            redraw_hard_region(src, [10, 10, 80, 80], self.root / "bad", mode="unknown_mode")
        marker = self.root / "cancel"
        marker.touch()
        with self.assertRaises(Cancelled):
            redraw_hard_region(src, [10, 10, 80, 80], self.root / "cancel_out", cancel=str(marker))


class HeaderMenuAssistTests(unittest.TestCase):
    def test_chapter_banner_distinguishes_menu_badge_vs_subtitle(self):
        h, w = 1200, 860
        page = np.full((h, w, 3), 252, np.uint8)

        # Panel frame starting below top 22% (at y=310)
        cv2.rectangle(page, (40, 310), (820, 1140), (15, 15, 15), 4)

        # Dark badge box [MENU.115] in top-left of top 22%
        cv2.rectangle(page, (60, 38), (255, 86), (18, 18, 18), -1)
        cv2.putText(page, "MENU.115", (74, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.95, (250, 250, 250), 2, cv2.LINE_AA)

        # Larger chapter subtitle below the badge
        cv2.putText(page, "GOLDEN CURRY", (64, 175), cv2.FONT_HERSHEY_SIMPLEX, 2.1, (18, 18, 18), 7, cv2.LINE_AA)

        res = detect_header_menu_regions(
            page,
            ocr_fn=lambda crop, b: "MENU.115" if b[1] < 100 else "黄金のカレー",
        )
        headers = res["header_regions"]
        banners = [r for r in headers if r["kind"] == "chapter_banner"]
        self.assertEqual(len(banners), 1, f"Expected 1 chapter_banner, got {headers}")
        b = banners[0]
        self.assertEqual(b["recommended_font_role"], "title_menu")
        self.assertEqual(b["suggested_alignment"], "center")
        self.assertIsNotNone(b["keep_badge_bounds"])
        # Badge zone covers MENU.115 (y ~ 38..86), subtitle clean_bounds covers GOLDEN CURRY (y ~ 125..185)
        kx0, ky0, kx1, ky1 = b["keep_badge_bounds"]
        cx0, cy0, cx1, cy1 = b["clean_bounds"]
        self.assertLessEqual(ky1, cy0, "keep_badge_bounds and clean_bounds must not overlap")
        self.assertLess(ky0, 50)
        self.assertGreater(cy1, 160)
        self.assertTrue(is_episode_badge_text("MENU.115"))
        self.assertTrue(is_episode_badge_text("第12話"))

    def test_plain_stacked_menu_header_and_running_header_without_ocr(self):
        h, w = 1100, 820
        page = np.full((h, w, 3), 251, np.uint8)
        # Running header at extreme top-right margin
        cv2.putText(page, "WEEKLY GOURMET", (590, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (30, 30, 30), 2, cv2.LINE_AA)
        # Stacked plain text MENU 6 + larger TITLE on left (similar to test_title_redraw)
        cv2.putText(page, "MENU 6", (45, 92), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 3, cv2.LINE_AA)
        cv2.putText(page, "SPECIAL", (45, 190), cv2.FONT_HERSHEY_SIMPLEX, 2.3, (20, 20, 20), 9, cv2.LINE_AA)

        res = detect_header_menu_regions(page)
        kinds = {r["kind"] for r in res["header_regions"]}
        self.assertIn("chapter_banner", kinds)
        self.assertIn("running_header", kinds)
        banner = next(r for r in res["header_regions"] if r["kind"] == "chapter_banner")
        self.assertIsNotNone(banner["keep_badge_bounds"])
        self.assertEqual(banner["recommended_font_role"], "title_menu")
        running = next(r for r in res["header_regions"] if r["kind"] == "running_header")
        self.assertEqual(running["suggested_alignment"], "right")

    def test_multi_column_vertical_menu_board_and_non_destructive_manifest(self):
        h, w = 1000, 800
        page = np.full((h, w, 3), 250, np.uint8)

        # Framed vertical restaurant menu board with 4 columns and top divider header
        cv2.rectangle(page, (180, 320), (540, 780), (15, 15, 15), 5)
        # Top header bar inside frame
        cv2.putText(page, "MENU", (315, 378), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (15, 15, 15), 3)
        cv2.line(page, (185, 398), (535, 398), (15, 15, 15), 3)
        # 4 vertical columns of dish names/prices separated by clean vertical gutters
        col_xs = [215, 295, 375, 455]
        for cx in col_xs:
            for row_i in range(6):
                cy = 445 + row_i * 52
                cv2.putText(page, "A", (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 4)

        # Speech bubble that must NOT be detected as a menu board
        bubble_box = [40, 40, 140, 110]
        cv2.rectangle(page, (40, 40), (180, 150), (15, 15, 15), 3)
        cv2.putText(page, "HI", (75, 110), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (15, 15, 15), 3)

        res = detect_header_menu_regions(page, bubble_boxes=[bubble_box])
        boards = [r for r in res["header_regions"] if r["kind"] == "menu_board"]
        self.assertEqual(len(boards), 1, f"Expected 1 menu_board, got {res['header_regions']}")
        board = boards[0]
        self.assertEqual(board["suggested_alignment"], "vertical_columns")
        self.assertEqual(board["recommended_font_role"], "title_menu")
        self.assertEqual(len(board["columns"]), 4)
        # Columns must be ordered right-to-left for Japanese vertical menus
        xs_order = [col[0] for col in board["columns"]]
        self.assertEqual(xs_order, sorted(xs_order, reverse=True))
        # Keep top header badge intact, clean_bounds strictly inside outer frame
        self.assertIsNotNone(board["keep_badge_bounds"])
        cx0, cy0, cx1, cy1 = board["clean_bounds"]
        self.assertGreater(cx0, 180)
        self.assertLess(cx1, 540)
        self.assertGreaterEqual(cy0, 398)
        self.assertLess(cy1, 780)

        # Non-destructive manifest attachment
        manifest = {"schema": 1, "width": w, "height": h, "regions": []}
        upsert_header_regions(manifest, res)
        self.assertEqual(len(manifest["header_regions"]), len(res["header_regions"]))
        self.assertEqual(manifest["regions"], [])
        validate_manifest(manifest)

    def test_dark_chalkboard_menu_board_inline_banner_and_redraw_handoff(self):
        h, w = 1100, 860
        page = np.full((h, w, 3), 251, np.uint8)

        # 1) Inline horizontal [MENU.42] dark badge + subtitle beside it in top 22%
        cv2.rectangle(page, (50, 48), (220, 96), (18, 18, 18), -1)
        cv2.putText(page, "MENU.42", (62, 82), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (250, 250, 250), 2, cv2.LINE_AA)
        cv2.putText(page, "RAMEN NIGHT", (255, 88), cv2.FONT_HERSHEY_SIMPLEX, 1.45, (18, 18, 18), 5, cv2.LINE_AA)

        # 2) Dark chalkboard 3-column vertical menu board in lower half
        cv2.rectangle(page, (160, 420), (490, 860), (30, 32, 36), -1)
        for cx in (205, 305, 405):
            for row_i in range(5):
                cv2.putText(page, "B", (cx, 485 + row_i * 68), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (245, 245, 245), 4)

        # 3) Normal artwork panel with solid character silhouette (must NOT become a menu_board)
        cv2.rectangle(page, (530, 420), (820, 860), (15, 15, 15), 4)
        cv2.circle(page, (675, 640), 95, (25, 25, 25), -1)

        res = detect_header_menu_regions(
            page,
            ocr_fn=lambda crop, b: "MENU.42" if b[0] < 230 and b[1] < 120 else "",
        )
        banners = [r for r in res["header_regions"] if r["kind"] == "chapter_banner"]
        boards = [r for r in res["header_regions"] if r["kind"] == "menu_board"]
        self.assertEqual(len(banners), 1, f"Expected 1 inline chapter_banner, got {res['header_regions']}")
        self.assertEqual(len(boards), 1, f"Expected 1 dark chalkboard menu_board, got {res['header_regions']}")
        self.assertEqual(len(boards[0]["columns"]), 3)
        self.assertEqual(boards[0]["suggested_alignment"], "vertical_columns")

        # End-to-end handoff: redraw ONLY banner['clean_bounds'] and verify keep_badge_bounds is untouched!
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "page.png"
            Image.fromarray(page).save(p)
            clean_res = redraw_hard_region(p, banners[0]["clean_bounds"], Path(td) / "out", allow_ai_lama=False)
            self.assertGreater(clean_res["changed_pixels"], 300)
            with Image.open(clean_res["overlay"]) as ov_img:
                ov = np.asarray(ov_img)
            kx0, ky0, kx1, ky1 = banners[0]["keep_badge_bounds"]
            self.assertFalse(np.any(ov[ky0:ky1, kx0:kx1, 3] > 0), "keep_badge_bounds must remain 100% untouched!")


class CoverTitleBackwardCompatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_cover_redraw_legacy_and_hard_mode(self):
        tone = _make_screentone(220, 280, pitch=6, dot=2, bg=248, ink=50)
        cv2.putText(tone, "SFX", (75, 135), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (15, 15, 15), 7, cv2.LINE_AA)
        src = self.root / "cover_tone.png"
        Image.fromarray(tone).save(src)

        hard_res = redraw_cover(src, [55, 70, 225, 165], self.root / "out_hard", mode="auto", allow_ai_lama=False)
        self.assertGreater(hard_res["changed_pixels"], 200)
        self.assertEqual(hard_res["bg_type"], "screentone")
        self.assertTrue(Path(hard_res["overlay"]).name == "cover_overlay.png")
        self.assertTrue(Path(hard_res["preview"]).name == "cover_preview.png")

        hard_direct = redraw_cover_hard(src, [55, 70, 225, 165], self.root / "out_hard2", allow_ai_lama=False)
        self.assertEqual(hard_direct["changed_pixels"], hard_res["changed_pixels"])

    def test_title_redraw_preserves_legacy_contract_and_adds_advanced_helpers(self):
        # 1) Checkerboard screentone: legacy title_contours MUST still decline with exact dict
        tone = _make_screentone(200, 300, pitch=6, dot=2, bg=248, ink=45)
        cv2.putText(tone, "CHAP", (60, 125), cv2.FONT_HERSHEY_SIMPLEX, 1.7, (12, 12, 12), 7, cv2.LINE_AA)
        src = self.root / "title_tone.png"
        Image.fromarray(tone).save(src)

        legacy = title_contours(src, [35, 55, 255, 155])
        self.assertEqual(legacy, {"contours": [], "reason": "uncertain_background"})

        # 2) Advanced helper succeeds on the same textured chapter title!
        adv = title_contours_advanced(src, [35, 55, 255, 155])
        self.assertGreater(len(adv["contours"]), 0)
        self.assertEqual(adv["mode"], "screentone")

        redrawn = redraw_title_region(src, [35, 55, 255, 155], self.root / "title_out", allow_ai_lama=False)
        self.assertEqual(redrawn["bg_type"], "screentone")
        self.assertGreater(redrawn["changed_pixels"], 300)


class HighRes3000x4320PrecisionAndLatencyTests(unittest.TestCase):
    """Wave-C 3000x4320 (13 MP) real-scan calibration, false-positive rejection, and latency tests."""

    def test_3000x4320_dense_illustration_spine_gutter_banner_and_two_sfx_precision_and_latency(self):
        h, w = 4320, 3000
        page = np.full((h, w, 3), 251, np.uint8)

        # 1) Dense cross-hatched illustration panel in top 22% (x=1508..2960, y=20..950)
        cv2.rectangle(page, (1508, 20), (2960, 950), (15, 15, 15), 8)
        for offset in range(-1000, 1600, 22):
            cv2.line(
                page,
                (1516 + max(0, offset), 28 + max(0, -offset)),
                (min(2952, 1516 + offset + 920), min(942, 28 - offset + 920)),
                (30, 30, 30),
                3,
            )
            cv2.line(
                page,
                (1516 + max(0, offset), 942 - max(0, -offset)),
                (min(2952, 1516 + offset + 920), max(28, 942 + offset - 920)),
                (35, 35, 35),
                3,
            )
        cv2.ellipse(page, (2200, 420), (260, 180), 15, 0, 360, (18, 18, 18), -1)
        cv2.circle(page, (1820, 300), 130, (25, 25, 25), 5)
        for x in range(1560, 1920, 16):
            cv2.line(page, (x, 60), (x + 25, 320), (20, 20, 20), 3)

        # 2) Spine gutter shadow touching y=0 (11x268 at x=1317) + left/right outer-edge slivers
        page[0:268, 1317:1328] = (28, 28, 28)
        page[1500:2400, 0:16] = (24, 24, 24)
        page[2600:3400, w - 14:w] = (22, 22, 22)

        # 3) Giant 2400x2100 half-page character drawing (x=300..2700, y=1100..3200)
        cv2.ellipse(page, (1500, 1700), (550, 500), 0, 0, 360, (16, 16, 16), 8)
        cv2.ellipse(page, (1500, 1450), (520, 240), 0, 180, 360, (16, 16, 16), -1)
        cv2.circle(page, (1300, 1680), 55, (18, 18, 18), 6)
        cv2.circle(page, (1700, 1680), 55, (18, 18, 18), 6)
        cv2.line(page, (1500, 1740), (1490, 1860), (18, 18, 18), 5)
        cv2.ellipse(page, (1500, 1960), (110, 40), 0, 0, 180, (18, 18, 18), 6)
        pts = np.array(
            [[300, 3200], [520, 2250], [1100, 2100], [1900, 2100], [2480, 2250], [2700, 3200]],
            np.int32,
        )
        cv2.polylines(page, [pts], True, (15, 15, 15), 10)
        cv2.fillPoly(page, [np.array([[320, 3180], [540, 2320], [1080, 2200], [1020, 3180]], np.int32)], (22, 22, 22))
        for y in range(2250, 3150, 28):
            cv2.line(page, (1150, y), (2400, y + 35), (28, 28, 28), 3)

        # 4) ONE real MENU.115 banner in quiet top-left margin
        cv2.rectangle(page, (140, 110), (740, 260), (18, 18, 18), -1)
        cv2.putText(page, "MENU.115", (178, 215), cv2.FONT_HERSHEY_SIMPLEX, 2.8, (250, 250, 250), 7, cv2.LINE_AA)
        cv2.putText(page, "GOLDEN CURRY", (145, 480), cv2.FONT_HERSHEY_SIMPLEX, 4.4, (16, 16, 16), 16, cv2.LINE_AA)

        # 5) TWO real SFX clusters (horizontal BOOM! + slanted SIZZLE)
        cv2.putText(page, "BOOM!", (240, 3850), cv2.FONT_HERSHEY_SIMPLEX, 6.2, (12, 12, 12), 26, cv2.LINE_AA)
        _draw_rotated_text(page, "SIZZLE", (2150, 3800), angle_deg=26.0, font_scale=5.2, thickness=20)

        # Verify header/banner detection precision and < 500ms latency (target < 250ms)
        t0 = time.perf_counter()
        hdr = detect_header_menu_regions(
            page,
            ocr_fn=lambda crop, b: "MENU.115" if b[1] < 300 else "黄金のカレー",
        )
        hdr_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(hdr_ms, 500.0, f"detect_header_menu_regions too slow on 3000x4320: {hdr_ms:.1f} ms")
        self.assertEqual(hdr["width"], w)
        self.assertEqual(hdr["height"], h)
        self.assertEqual(len(hdr["header_regions"]), 1, f"Expected exactly 1 MENU.115 banner, got {hdr['header_regions']}")
        banner = hdr["header_regions"][0]
        self.assertEqual(banner["kind"], "chapter_banner")
        self.assertIsNotNone(banner["keep_badge_bounds"])
        kb, cb = banner["keep_badge_bounds"], banner["clean_bounds"]
        self.assertLessEqual(kb[3], cb[1], "Native-scaled keep_badge_bounds and clean_bounds must not overlap")
        self.assertLess(kb[0], 170)
        self.assertGreater(cb[3], 470)

        # Verify SFX detection precision (2 real SFX, 0 false illustration/gutter) and < 500ms latency
        t0 = time.perf_counter()
        sfx = scan_page_sfx(page, bubble_boxes=[banner["box"]])
        sfx_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(sfx_ms, 500.0, f"scan_page_sfx too slow on 3000x4320: {sfx_ms:.1f} ms")
        self.assertEqual(len(sfx), 2, f"Expected exactly 2 real SFX clusters, got {sfx}")
        orientations = {r["orientation"] for r in sfx}
        self.assertEqual(orientations, {"horizontal", "slanted"})
        for r in sfx:
            bx, by, bw, bh = r["box"]
            self.assertGreater(by, 3300, f"Unexpected false detection in illustration/gutter zone: {r}")
            self.assertLessEqual(bw * bh, int(0.12 * w * h))

    def test_3000x4320_pure_interior_story_page_rejects_top_22_panels_hair_blocks_and_gutter(self):
        h, w = 4320, 3000
        page = np.full((h, w, 3), 250, np.uint8)

        # Full-bleed cross-hatched panel touching y=0 (x=0..1440, y=0..980)
        for offset in range(-1000, 1600, 18):
            cv2.line(page, (max(0, offset), max(0, -offset)), (min(1440, offset + 980), min(980, -offset + 980)), (28, 28, 28), 3)
            cv2.line(page, (max(0, offset), 980 - max(0, -offset)), (min(1440, offset + 980), max(0, 980 + offset - 980)), (32, 32, 32), 3)

        # Framed top-right interior panel filled with chaotic pen art
        cv2.rectangle(page, (1500, 20), (2960, 1020), (16, 16, 16), 8)
        rng = np.random.default_rng(42)
        for _ in range(180):
            x1 = int(rng.integers(1520, 2900))
            y1 = int(rng.integers(40, 980))
            dx = int(rng.integers(-180, 180))
            dy = int(rng.integers(-120, 120))
            cv2.line(page, (x1, y1), (max(1510, min(2950, x1 + dx)), max(30, min(1010, y1 + dy))), (22, 22, 22), int(rng.integers(2, 6)))

        # Spine gutter shadow touching y=0
        page[0:268, 1317:1328] = (20, 20, 20)

        # Giant 2490x2155 character art panel + solid black hair/coat polygon + 180 cross-hatch specks
        cv2.rectangle(page, (268, 1100), (2758, 3255), (15, 15, 15), 8)
        for _ in range(250):
            x1 = int(rng.integers(290, 2730))
            y1 = int(rng.integers(1120, 3230))
            cv2.ellipse(
                page,
                (x1, y1),
                (int(rng.integers(30, 220)), int(rng.integers(20, 140))),
                int(rng.integers(0, 180)),
                0,
                220,
                (22, 22, 22),
                int(rng.integers(2, 7)),
            )
        cv2.rectangle(page, (220, 3420), (820, 3920), (16, 16, 16), -1)
        hair_pts = np.array([[2150, 3420], [2680, 3500], [2780, 3920], [2420, 4080], [2120, 3820]], np.int32)
        cv2.fillPoly(page, [hair_pts], (18, 18, 18))
        for _ in range(180):
            x = int(rng.integers(1080, 1880))
            y = int(rng.integers(3450, 4020))
            cv2.line(page, (x, y), (x + int(rng.integers(12, 36)), y + int(rng.integers(-24, 24))), (20, 20, 20), 4)

        t0 = time.perf_counter()
        hdr = detect_header_menu_regions(page)
        hdr_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(hdr_ms, 500.0)
        self.assertEqual(hdr["header_regions"], [], f"Expected 0 headers on pure interior page, got {hdr['header_regions']}")

        t0 = time.perf_counter()
        sfx = scan_page_sfx(page)
        sfx_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(sfx_ms, 500.0)
        self.assertEqual(sfx, [], f"Expected 0 false SFX on pure interior page, got {sfx}")

    def test_3000x4320_caps_running_header_screentone_and_fast_overlay_save(self):
        h, w = 4320, 3000
        # 1) Running header strictly above uppermost panel border (y_bottom <= 0.08*H) + 16 SFX cap + fast 13MP overlay save
        page = np.full((h, w, 3), 251, np.uint8)
        cv2.putText(page, "WEEKLY CHEF", (2050, 135), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (25, 25, 25), 6, cv2.LINE_AA)
        cv2.line(page, (120, 240), (2880, 240), (15, 15, 15), 8)
        # Text line below panel border inside panel must NOT become running_header or chapter_banner
        cv2.putText(page, "INSIDE ART", (200, 330), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (25, 25, 25), 6, cv2.LINE_AA)

        # Native pitch=6 screentone patch with bold SFX (must remain classified as screentone!)
        tone = _make_screentone(640, 960, pitch=6, dot=2, bg=248, ink=45)
        page[500:1140, 180:1140] = tone
        cv2.putText(page, "ZAP!", (340, 880), cv2.FONT_HERSHEY_SIMPLEX, 5.4, (10, 10, 10), 22, cv2.LINE_AA)

        # 15 additional SFX clusters across the lower page -> total 16 candidates must cap to <= 12
        for row in range(3):
            for col in range(5):
                cv2.putText(page, "POW", (150 + col * 560, 1750 + row * 820), cv2.FONT_HERSHEY_SIMPLEX, 3.6, (15, 15, 15), 14, cv2.LINE_AA)

        hdr = detect_header_menu_regions(page)
        self.assertEqual(len(hdr["header_regions"]), 1, f"Expected only 1 running_header, got {hdr['header_regions']}")
        self.assertEqual(hdr["header_regions"][0]["kind"], "running_header")
        self.assertEqual(hdr["header_regions"][0]["suggested_alignment"], "right")
        self.assertLessEqual(hdr["header_regions"][0]["box"][1] + hdr["header_regions"][0]["box"][3], int(0.08 * h))

        sfx = scan_page_sfx(page, bubble_boxes=[hdr["header_regions"][0]["box"]])
        self.assertEqual(len(sfx), 12, "Output SFX list must be capped at 12 top regions per page")
        zap = next((r for r in sfx if r["box"][1] < 1200 and r["box"][0] < 1200), None)
        self.assertIsNotNone(zap, "Screentone SFX must be detected at 3000x4320")
        self.assertEqual(zap["bg_complexity"], "screentone")
        self.assertEqual(zap["redraw_difficulty"], "medium")

        # 2) Verify header top-band cap <= 2 and menu_board cap <= 4 on 3000x4320
        p_cap = np.full((h, w, 3), 252, np.uint8)
        for idx in range(4):
            cv2.putText(p_cap, f"TITLE BANNER {idx}", (220 + (idx % 2) * 1350, 180 + (idx // 2) * 320), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (18, 18, 18), 10, cv2.LINE_AA)
        for idx in range(6):
            r, c = divmod(idx, 3)
            bx0, by0 = 150 + c * 920, 1200 + r * 1400
            cv2.rectangle(p_cap, (bx0, by0), (bx0 + 780, by0 + 1150), (15, 15, 15), 14)
            for col_i in range(3):
                for ch_i in range(5):
                    cv2.putText(p_cap, "A", (bx0 + 120 + col_i * 220, by0 + 220 + ch_i * 190), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (20, 20, 20), 10)
        h_cap = detect_header_menu_regions(p_cap)["header_regions"]
        self.assertLessEqual(sum(1 for r in h_cap if r["kind"] in ("chapter_banner", "running_header")), 2)
        self.assertLessEqual(sum(1 for r in h_cap if r["kind"] == "menu_board"), 4)

        # 3) Fast 13MP transparent RGBA overlay PNG save in redraw_hard_region (< 500ms total)
        with tempfile.TemporaryDirectory() as td:
            t0 = time.perf_counter()
            rd = redraw_hard_region(page, [100, 1550, 620, 1820], Path(td) / "out_13mp", allow_ai_lama=False)
            rd_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(rd_ms, 500.0, f"13MP redraw_hard_region too slow: {rd_ms:.1f} ms")
            self.assertGreater(rd["changed_pixels"], 2000)
            with Image.open(rd["overlay"]) as ov_img:
                ov = np.asarray(ov_img)
            self.assertEqual(ov.shape, (h, w, 4))
            self.assertFalse(np.any(ov[:1500, :, 3] > 0))


if __name__ == "__main__":
    unittest.main()
