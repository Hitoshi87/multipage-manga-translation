import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from manga_ai.io import read_json, write_json
from manga_ai.translation import providers, service
from tools.eval_gold import ROOT, evaluate, render_markdown, score


class GoldBenchmarkTest(unittest.TestCase):
    def test_fixed_sample_has_15_distinct_pages_across_all_six_scenes(self):
        pages = read_json(ROOT / "tools/eval_pages.json")
        windows = {31: [(50, 67)], 32: [(33, 33), (141, 155)],
                   33: [(8, 22), (77, 90), (115, 125)]}
        sample = {(int(vol), int(page)) for vol, names in pages.items() for page in names}
        self.assertEqual(sum(map(len, pages.values())), 15)
        self.assertEqual(len(sample), 15)
        for vol, ranges in windows.items():
            for first, last in ranges:
                self.assertTrue(any(volume == vol and first <= page <= last for volume, page in sample))
        self.assertIn("033", pages["32"])
        self.assertTrue({"151", "152"} <= set(pages["32"]))

    def test_scores_improvements_regressions_and_empty_outputs_separately(self):
        gold = {
            (31, "050", "B001"): {"old": "Chào", "good": "Chào em"},
            (31, "050", "B002"): {"old": "Đi thôi.", "good": "Đi thôi!"},
            (31, "050", "B003"): {"old": "Và,", "good": ""},
            (31, "050", "B004"): {"old": "Anh", "good": "Em"},
        }
        rows = {
            key: {"vi": text, "flags": [], "qa_warnings": []}
            for key, text in zip(gold, ("Chào em", "Bánh mì", "", None))
        }
        rows[(31, "050", "B002")].update(
            flags=["needs_review"], qa_warnings=["dialogue_review_failed"],
            output_qa_warnings=["glossary_leftover", "honorific_left", "ai_appositive", "choppy_commas"],
        )
        summary, comparisons = score(gold, rows, [])
        self.assertEqual(summary["closer_to_gold"], 2)
        self.assertEqual(summary["further_from_gold"], 1)
        self.assertEqual(summary["exact_gold"], 2)
        self.assertEqual(summary["gold_missing_output"], 1)
        self.assertEqual(summary["known_nonmatching_or_missing_per_100_sampled"], 50)
        self.assertEqual(summary["needs_review"], 1)
        self.assertEqual(summary["dialogue_review_failed_bubbles"], 1)
        self.assertIsNone(comparisons[-1]["new_similarity"])
        for metric in ("forbidden_terms", "honorific_left", "ai_appositive", "choppy_commas"):
            self.assertEqual(summary[metric], 1)

    def test_markdown_distinguishes_blank_from_missing_output(self):
        markdown = render_markdown({
            "variant": "demo", "mode": "archived", "summary": {"ai_appositive": 2},
            "comparisons": [
                {"vol": 31, "page": "050", "id": "B001", "old": "A|B\nC", "vi": "", "good": ""},
                {"vol": 31, "page": "050", "id": "B002", "old": "Cũ", "vi": None, "good": "Đúng"},
            ],
        })
        self.assertIn("| OLD | NEW | GOLD |", markdown)
        self.assertIn(r"| A\|B<br>C | *(trống)* | *(trống)* |", markdown)
        self.assertIn("| Cũ | Chưa có bản dịch | Đúng |", markdown)

    def test_live_uses_saved_images_and_profile_on_a_copy_and_archived_uses_no_api(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            project = repo / "The Chef" / "test第31巻" / "Vol 31" / "project_f0ff74fc1153db8a.json"
            service.save_profile(project, {"model": "benchmark-test", "vision_mode": "page",
                                           "dialogue_review": True, "max_input_chars": 32000,
                                           "forbidden_terms": ["Other"]})
            manifest = project.with_name("manifest.json")
            Image.new("RGB", (100, 100), "white").save(manifest.with_name("original.png"))
            write_json(manifest, {"schema": 1, "width": 100, "height": 100, "regions": [
                {"id": "B001", "box": [25, 25, 25, 25], "safe": [25, 25, 25, 25],
                 "fill": [255, 255, 255], "auto_clean": False, "source": "こんにちは"},
            ]})
            service.index_page(project, manifest, "050.jpg", 50)
            write_json(repo / "tools/eval_pages.json", {"31": ["050"]})
            write_json(repo / "tools/verified_names.json", {"verified_names": [
                {"jp": "京", "furigana": "みやこ", "name": "Miyako", "vol": 31, "page": "005", "id": "B002"}
            ]})
            write_json(repo / "tools/out/style_bank.json", {"choppy": [
                {"old": "Tôi, cũng, không biết.", "new": "Tôi cũng không biết."}
            ]})
            for vol in (31, 32, 33):
                edits = [{"page": "050", "manifest": str(manifest), "edits": [
                    {"id": "B001", "old": "Chào.", "after": "Xin chào!", "reason": "Lời chào"},
                ]}] if vol == 31 else []
                write_json(repo / f"work/chef{vol}_image_compare_20261209/job-edit.json", edits)

            write_json(repo / "work/chef31_dialogue_polish_20261209/job-edit.json", [
                {"page":"005", "edits":[{"id":"B001","old":"Tôi, cũng, không biết.",
                                         "after":"Tôi cũng không biết.","reason":"phẩy vụn"}]}])
            path = repo / "work/chef31_image_compare_20261209/job-edit.json"
            write_json(path, read_json(path) + [{"page":"005", "manifest":"unused", "edits":[
                {"id":"B002","old":"X","after":"Miyako","reason":"tên riêng"}]}])
            payloads = []

            def respond(request, timeout):
                body = json.loads(request.data)
                self.assertEqual(body["model"], "benchmark-test")
                content = body["messages"][-1]["content"]
                self.assertEqual(content[1]["type"], "image_url")
                payload = json.loads(content[0]["text"])
                payloads.append(payload)
                prompt = body["messages"][0]["content"]
                live = "STYLE_EXAMPLES:" in prompt
                if live:
                    self.assertIn("Tôi, cũng, không biết. → Tôi cũng không biết.", prompt)
                    self.assertIn("京（みやこ） → Miyako", prompt)
                    self.assertIn("味沢 → Ajisawa", prompt)
                    self.assertNotIn("Ajisawa / Ajizawa → Shinjuku", prompt)
                translation = {"id": payload["segments"][0]["id"],
                               "vi": "Anh Ajisawa và Other!" if live else "Xin chào!", "flags": []}
                return io.BytesIO(json.dumps({
                    "model": "benchmark-test", "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                    "choices": [{"finish_reason": "stop", "message": {
                        "content": json.dumps({"translations": [translation]}),
                    }}],
                }).encode())

            run = service.prepare(project)["data"]
            with patch.object(providers, "find_key", return_value=("fake-key", "test")), \
                    patch.object(providers, "urlopen", side_effect=respond) as urlopen:
                service.run_group(project, run["id"], run["groups"][0]["id"])
                urlopen.reset_mock()
                original = project.read_bytes()
                archived = evaluate("baseline", repo / "The Chef", repo=repo)
                urlopen.assert_not_called()
                live = evaluate("baseline_live", repo / "The Chef", repo=repo, live=True)
                self.assertEqual(urlopen.call_count, 2)

            self.assertEqual(project.read_bytes(), original)
            self.assertNotEqual(live["projects"][0]["run_id"], archived["projects"][0]["run_id"])
            self.assertEqual(live["projects"][0]["sample_source_digest"],
                             archived["projects"][0]["sample_source_digest"])
            self.assertIn("draft_translations", payloads[-1])
            self.assertEqual(live["translations"][0]["vi"], "Anh Ajisawa và Other!")
            self.assertEqual(live["summary"]["forbidden_terms"], 1)
            self.assertEqual(live["summary"]["api_tokens_recorded"], 30)
            self.assertEqual(live["summary"]["groups_with_incomplete_token_data"], 0)
