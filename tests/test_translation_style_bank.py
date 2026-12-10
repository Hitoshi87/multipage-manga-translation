from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from manga_ai.io import read_json, write_json
from tools.build_style_bank import EDIT_JOBS, append_glossary_names, checked_names, read_edits, style_bank


class TranslationStyleBankTests(unittest.TestCase):
    def test_four_jobs_rank_shorter_corrections_and_skip_benchmark_pages(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            for vol, job in EDIT_JOBS:
                write_json(repo / f"work/chef{vol}_{job}_20261209/job-edit.json", [
                    {"page": "005", "edits": [
                        {"id": "B001", "old": "Tôi, đây, cũng, không, biết.", "after": "Tôi cũng không biết."}
                    ]}
                ])
            edits = list(read_edits(repo))
        self.assertEqual(len(edits), 4)
        edits += [
            {"vol": 31, "page": "006", "old": "Tôi, thì, không, rõ.", "after": "Tôi chẳng rõ.", "reason": "bỏ phẩy vụn"},
            {"vol": 31, "page": "007", "old": "Tôi, thì, không, rõ.", "after": "Tôi thật lòng chẳng rõ là chuyện đã xảy ra thế nào.", "reason": "bỏ phẩy vụn"},
        ]
        bank = style_bank(edits, {"31": ["006"]})
        self.assertEqual(bank["choppy"][0], {"old": "Tôi, đây, cũng, không, biết.", "new": "Tôi cũng không biết."})
        self.assertNotIn("Tôi chẳng rõ.", [pair["new"] for pair in bank["choppy"]])
        self.assertTrue(all(len(pairs) <= 3 for pairs in bank.values()))

    def test_frozen_pages_never_enter_style_examples_or_name_catalog(self):
        held = {"vol":33, "page":"8.jpg", "id":"B001", "job":"image_compare",
                "old":"A", "after":"Demo", "reason":"tên riêng"}
        name = {"vol":33, "page":"008", "id":"B001", "name":"Demo"}
        self.assertEqual(checked_names([held], {"verified_names":[name]}), [])
        self.assertTrue(all(not examples for examples in style_bank([held], {}).values()))

    def test_names_append_only_to_the_selected_profile_and_are_idempotent(self):
        name = {"name": "Demo", "jp": "出茂", "furigana": "でも", "vol": 32, "page": "007", "id": "B001"}
        catalog = {"verified_names": [name], "series": "Test Chef"}
        edits = [{"vol": 32, "page": "007", "id": "B001", "after": "Tôi là Demo.", "job": "image_compare"}]
        self.assertEqual(checked_names(edits, catalog), [name])
        with self.assertRaisesRegex(ValueError, "không khớp"):
            checked_names([], catalog)

        with TemporaryDirectory() as directory:
            library = Path(directory) / "dialogue_profiles.json"
            other = {"name": "Other", "glossary": "Gốc"}
            write_json(library, {"schema": 1, "profiles": [
                other, {"name": "Test Chef", "glossary": "Quy tắc sẵn có.", "style_examples": "A → B"}
            ]})
            self.assertEqual(append_glossary_names(library, catalog["series"], [name]), 1)
            original = library.read_bytes()
            self.assertEqual(append_glossary_names(library, catalog["series"], [name]), 0)
            self.assertEqual(library.read_bytes(), original)
            self.assertEqual(read_json(library)["profiles"], [
                other, {"name": "Test Chef", "glossary": "Quy tắc sẵn có.\n\nTên và thuật ngữ đã đối chiếu\n出茂（でも） → Demo",
                        "style_examples": "A → B"}
            ])
