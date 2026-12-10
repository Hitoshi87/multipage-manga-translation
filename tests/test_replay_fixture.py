from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from manga_ai.translation.replay_fixture import ReplayFixtures, RequestIdentity


class ReplayFixtureTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'capture.db'
        self.request = self.identity()
        self.response = '{"translations":[{"id":"r1","vi":"Xin chào.","flags":[]}]}'

    def identity(self, source='src-v1', stage='draft'):
        return RequestIdentity.from_request(stage, 'offline', 'fixture-v1', 'prompt-v1', source,
                                            {'segments': [{'id': 'r1', 'jp': 'こんにちは'}]})

    def test_synthetic_is_not_visible_as_provider_capture(self):
        fixtures = ReplayFixtures(self.path, keep_dialogue=True)
        fixtures.record(self.request, origin='synthetic', raw=self.response, target_ids=('r1',),
                        usage={'prompt_tokens': 15, 'private_field': 'secret'})
        self.assertIsNone(fixtures.replay(self.request))
        self.assertIsNone(fixtures.replay(self.identity('src-v2'), origin='synthetic'))
        replay = fixtures.replay(self.request, origin='synthetic')
        self.assertEqual(replay['raw'], self.response)
        self.assertEqual(replay['usage'], {'prompt_tokens': 15})
        self.assertNotIn('こんにちは'.encode(), self.path.read_bytes())

    def test_default_omits_dialogue_and_explicit_capture_rejects_credentials(self):
        fixtures = ReplayFixtures(self.path)
        fixtures.record(self.request, origin='synthetic', raw=self.response, target_ids=('r1',))
        self.assertIsNone(fixtures.replay(self.request, origin='synthetic'))
        fixtures = ReplayFixtures(self.path, keep_dialogue=True)
        private = self.response.replace('Xin chào.', 'temporary-fixture-secret')
        identity = self.identity('src-v2')
        fixtures.record(identity, origin='synthetic', raw=private, target_ids=('r1',),
                        credentials=('temporary-fixture-secret',))
        self.assertIsNone(fixtures.replay(identity, origin='synthetic'))
        self.assertNotIn(b'temporary-fixture-secret', self.path.read_bytes())

    def test_expiry_concurrency_identity_and_budget(self):
        recorder = ReplayFixtures(self.path, keep_dialogue=True, retention_days=1, byte_budget=4096)
        with patch('manga_ai.translation.replay_fixture.time.time', return_value=10):
            first = recorder.record(self.request, origin='synthetic', error='http_402')
            self.assertEqual(recorder.record(self.request, origin='synthetic', error='http_402'), first)
            with self.assertRaisesRegex(ValueError, 'Conflicting'):
                recorder.record(self.request, origin='synthetic', error='timeout')
            self.assertEqual(recorder.replay(self.request, origin='synthetic')['error'], 'http_402')
            with self.assertRaisesRegex(ValueError, 'budget'):
                recorder.record(self.identity('src-v2'), origin='synthetic', target_ids=('r1',),
                                raw=self.response.replace('Xin chào.', 'x' * 4096))
        with patch('manga_ai.translation.replay_fixture.time.time', return_value=10 + 86_400):
            self.assertIsNone(recorder.replay(self.request, origin='synthetic'))


    def test_duplicate_response_keys_and_secrets_in_identity_are_not_recorded(self):
        marker = 'fixture-private-tag'
        escaped = ''.join('\\u%04x' % ord(character) for character in marker)
        raw = ('{"translations":[{"id":"r1","vi":"' + escaped +
               '","vi":"Visible.","flags":[]}]}')
        recorder = ReplayFixtures(self.path, keep_dialogue=True)
        recorder.record(self.request, origin='synthetic', raw=raw,
                        target_ids=('r1',), credentials=(marker,))
        self.assertIsNone(recorder.replay(self.request, origin='synthetic'))
        self.assertNotIn(escaped.encode(), self.path.read_bytes())
        identity = RequestIdentity.from_request('draft', 'offline', marker, 'p1', 's1', {})
        with self.assertRaisesRegex(ValueError, 'Credential detected'):
            ReplayFixtures(self.path).record(identity, origin='synthetic', credentials=(marker,))
        self.assertNotIn(marker.encode(), self.path.read_bytes())
