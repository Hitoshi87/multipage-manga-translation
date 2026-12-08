import json
import unittest
from pathlib import Path
from unittest.mock import patch
from tests import test_translation_continuity as fixtures
from manga_ai.translation import service
from manga_ai.io import read_json


class IntegratedReviewTests(unittest.TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)

    def test_two_calls_archive_both_versions_and_resume_is_free(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        def answer(profile, system, payload):
            is_review='draft_translations' in payload
            if is_review:self.assertIn('INTEGRATED JAPANESE–VIETNAMESE EDIT',system)
            return fixtures.ContinuityTests.answer(payload,'Tớ chào cậu.' if is_review else 'Tôi chào cậu.')
        with patch.object(service,'call_provider',side_effect=answer) as call:
            result=service.run_group(self.project,run['id'],group['id'])['data']
            service.run_group(self.project,run['id'],group['id'])
        self.assertEqual(call.call_count,2)
        backup=Path(result['bilingual_backup']);rows=read_json(backup)['rows']
        self.assertEqual(rows[0]['vi_draft'],'Tôi chào cậu.')
        self.assertEqual(rows[0]['vi_edited'],'Tớ chào cậu.')
        self.assertEqual(rows[0]['jp_used'],group['targets'][0]['jp'])
        self.assertTrue(rows[0]['original_image'].endswith('original.png'))
        self.assertTrue(backup.with_suffix('.html').exists())
        self.assertGreaterEqual(result['attempts'][-1]['review_seconds'],0)
        from manga_ai.cli import dispatch
        index=dispatch({'operation':'translation_bilingual_overview','project':str(self.project)})
        self.assertEqual(index['groups'],1);self.assertEqual(index['segments'],1)
        self.assertTrue(Path(index['path']).exists())
        # Recover a missing HTML view from the immutable JSON without another API request.
        original=backup.read_bytes();backup.with_suffix('.html').unlink()
        dispatch({'operation':'translation_bilingual_overview','project':str(self.project)})
        self.assertTrue(backup.with_suffix('.html').exists());self.assertEqual(backup.read_bytes(),original)

    def test_failed_editor_keeps_draft_and_archives_warning(self):
        run=service.prepare(self.project)['data']
        def answer(profile,system,payload):
            if 'draft_translations' in payload:raise ValueError('Gateway unavailable')
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service,'call_provider',side_effect=answer):
            result=service.run_group(self.project,run['id'],run['groups'][0]['id'])['data']
        self.assertEqual(result['results'][0]['draft_translation'],result['results'][0]['semantic_translation'])
        self.assertIn('dialogue_review_failed',read_json(result['bilingual_backup'])['rows'][0]['qa_warnings'])

    def test_frozen_v3_uses_previous_review_scope(self):
        run=service.prepare(self.project)['data'];state=service.load(self.project)
        state['runs'][-1]['translation_quality_version']=3;service.save(self.project,state)
        def answer(profile,system,payload):
            self.assertNotIn('INTEGRATED JAPANESE–VIETNAMESE EDIT',system)
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service,'call_provider',side_effect=answer):
            result=service.run_group(self.project,run['id'],run['groups'][0]['id'])['data']
        self.assertNotIn('bilingual_backup',result)

    def test_archive_failure_does_not_discard_paid_result(self):
        run=service.prepare(self.project)['data']
        with patch.object(service,'call_provider',side_effect=lambda p,s,v:fixtures.ContinuityTests.answer(v)),patch('manga_ai.translation.bilingual.archive',side_effect=OSError('disk full')):
            result=service.run_group(self.project,run['id'],run['groups'][0]['id'])['data']
        self.assertEqual(result['status'],'completed');self.assertEqual(result['bilingual_backup_error'],'disk full')

    def test_crash_during_review_reuses_paid_draft(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        def interrupted(profile,system,payload):
            if 'draft_translations' in payload:raise KeyboardInterrupt()
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service,'call_provider',side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):service.run_group(self.project,run['id'],group['id'])
        def resumed(profile,system,payload):
            self.assertIn('draft_translations',payload)
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service,'call_provider',side_effect=resumed) as call:
            result=service.run_group(self.project,run['id'],group['id'])['data']
        self.assertEqual(call.call_count,1)
        self.assertTrue(result['attempts'][-1]['draft_reused'])
