from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from manga_ai import feedback_importer, held_out


class ReleaseSplitTests(unittest.TestCase):
    def test_missing_corrupt_invalid_and_empty_policy_are_distinct(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'extra.json'
            with self.assertRaises(FileNotFoundError):
                held_out.protected_pages(path=path)
            path.write_text('{', encoding='utf-8')
            with self.assertRaises(json.JSONDecodeError):
                held_out.protected_pages(path=path)
            for raw in ['[]', '{"31": "050"}', '{"31": [50]}', '{"31": [], "31": []}']:
                path.write_text(raw, encoding='utf-8')
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    held_out.protected_pages(path=path)
            path.write_text('{}', encoding='utf-8')
            self.assertEqual(held_out.load_held_out_pages(path), {})
            self.assertTrue(held_out.is_held_out(held_out.protected_pages(path=path), '031', '50.jpg'))
            with patch.object(held_out, 'DEFAULT_EVAL_PAGES_PATH', path):
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    feedback_importer.select_pilot_batch({'candidates': []})

    def test_missing_required_split_stops_discovery_and_pending_receipt(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(held_out, 'DEFAULT_EVAL_PAGES_PATH', root / 'missing.json'):
                with self.assertRaises(FileNotFoundError):
                    feedback_importer.discover_job_candidates([], {}, held_out_pages={})
                with self.assertRaises(FileNotFoundError):
                    feedback_importer.apply_decision_with_receipt(root / 'project.json', {}, root / 'receipt.json')
            self.assertEqual(list(root.iterdir()), [])

    def test_cached_candidate_is_checked_against_authoritative_split(self):
        policy = held_out.protected_pages({})
        row = dict(project='project_f0ff74fc1153db8a.json', volume=35, page='050.jpg',
                   held_out=False, corpus_eligible=True)
        checked = feedback_importer.classify_cached_item(row, policy)
        self.assertTrue(checked['held_out'])
        self.assertFalse(checked['corpus_eligible'])
        batch = feedback_importer.select_pilot_batch({'candidates':[row]})
        self.assertEqual(batch['candidates'], [])
        unknown = feedback_importer.classify_cached_item(dict(row, project='project.json'), policy)
        self.assertFalse(unknown['corpus_eligible'])
