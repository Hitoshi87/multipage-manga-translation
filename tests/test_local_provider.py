import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from manga_ai.translation import providers, service
from manga_ai.translation.local_provider import LocalUnavailable, available_models, inspect
from tests import test_translation_continuity as fixtures


class LocalProviderTest(unittest.TestCase):
    profile = {'base_url': 'http://127.0.0.1:11808/v1', 'model': 'fixture-ja-vi',
               'provider_kind': 'local_openai_compatible', 'timeout': 10, 'max_tokens': 100}
    hybrid = {**profile, 'base_url': 'https://example.invalid/v1', 'model': 'cloud-fixture',
              'provider_kind': 'hybrid_openai_compatible', 'local_base_url': profile['base_url'],
              'local_model': profile['model']}

    def test_hybrid_requires_boolean_consent_and_routes_before_sending_dialogue(self):
        with patch('manga_ai.translation.local_provider.available_models', return_value=[]) as models, \
                patch.dict(providers.PROVIDERS, {'openai_compatible': MagicMock(return_value=('cloud', {}))}):
            cloud = providers.PROVIDERS['openai_compatible']
            for consent in (None, False, 'true'):
                with self.assertRaisesRegex(LocalUnavailable, 'MODEL_REQUIRED'):
                    providers.call({**self.hybrid, 'allow_cloud_fallback': consent}, 'system', {'segments': []})
            cloud.assert_not_called()
            self.assertEqual(providers.call({**self.hybrid, 'allow_cloud_fallback': True}, 'system', {}), ('cloud', {}))
            self.assertEqual(cloud.call_count, 1)
            self.assertEqual(models.call_args.args[0]['base_url'], self.profile['base_url'])
            self.assertEqual(models.call_args.args[0]['timeout'], 8)
            models.side_effect = providers.ProviderJSONError('Bad listing')
            with self.assertRaises(providers.ProviderJSONError):
                providers.call({**self.hybrid, 'allow_cloud_fallback': True}, 'system', {})
            self.assertEqual(cloud.call_count, 1)

    def test_hybrid_does_not_retry_dialogue_on_cloud_after_local_error(self):
        with patch('manga_ai.translation.local_provider.available_models', return_value=[self.profile['model']]), \
                patch('manga_ai.translation.local_provider.complete', side_effect=LocalUnavailable('lost')), \
                patch.object(providers, 'urlopen') as cloud:
            with self.assertRaisesRegex(LocalUnavailable, 'lost'):
                providers.call({**self.hybrid, 'allow_cloud_fallback': True}, 'system', {})
            cloud.assert_not_called()

    def test_hybrid_group_uses_one_local_route_and_does_not_read_cloud_key(self):
        fixtures.ContinuityTests.setUp(self)
        service.save_profile(self.project, self.hybrid)
        run = service.prepare(self.project)['data']
        with patch('manga_ai.translation.local_provider.available_models', return_value=[self.profile['model']]) as models, \
                patch('manga_ai.translation.local_provider.complete',
                      side_effect=lambda p, s, body: fixtures.ContinuityTests.answer(body)) as local, \
                patch.object(providers, 'find_key', side_effect=AssertionError('Unexpected cloud key access')):
            group = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
            self.assertEqual(group['status'], 'completed')
            self.assertEqual(group['attempts'][-1]['backend'], 'local_openai_compatible')
            self.assertEqual(models.call_count, 1)
            self.assertTrue(local.call_args_list)
            self.assertTrue(all(c.args[0]['model'] == self.profile['model'] for c in local.call_args_list))

    def test_model_context_window_is_advertised_only_when_reported(self):
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect:
            connect.return_value.getresponse.return_value = self.response(
                b'{"data":[{"id":"present","context_length":4096},{"id":"unknown"}]}')
            self.assertEqual(inspect(self.profile['base_url'], 'present'), {
                'status': 'READY', 'model_available': True, 'models': [
                    {'id': 'present', 'context_length': 4096}, {'id': 'unknown', 'context_length': None}]})

    def test_cloud_and_redirect_are_never_used(self):
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect:
            with self.assertRaisesRegex(ValueError, 'loopback'):
                providers.call({**self.profile, 'base_url': 'http://example.org:8080/v1'},
                               'system', {'segments': []})
            connect.assert_not_called()
            response = self.response(status=302)
            connect.return_value.getresponse.return_value = response
            with self.assertRaisesRegex(ValueError, 'redirect refused'):
                providers.call(self.profile, 'system', {'segments': []})
            self.assertEqual(connect.call_count, 1)

    @staticmethod
    def response(*chunks, status=200):
        response = MagicMock()
        response.status = status
        response.isclosed.return_value = False
        response.read1.side_effect = [*chunks, b'']
        return response

    def test_model_listing_token_usage_and_no_key_lookup(self):
        output = '{"translations":[{"id":"r","vi":"Chào.","flags":[]}]}'
        result = {'model': self.profile['model'], 'choices': [{'finish_reason': 'stop',
                                                              'message': {'content': output}}],
                  'usage': {'prompt_tokens': 12, 'completion_tokens': 9}}
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect, \
                patch.object(providers, 'find_key', side_effect=AssertionError('key must not be queried')):
            server = connect.return_value
            server.getresponse.side_effect = [
                self.response(json.dumps({'data': [{'id': self.profile['model']}]}).encode()),
                self.response(json.dumps(result).encode()),
            ]
            self.assertEqual(available_models(self.profile), [self.profile['model']])
            translated, metadata = providers.call(self.profile, 'system', {'segments': [{'id': 'r'}]})
            self.assertEqual(translated, output)
            self.assertEqual(metadata['usage'], result['usage'])
            self.assertEqual(server.request.call_args.args[:2], ('POST', '/v1/chat/completions'))
            self.assertEqual(server.request.call_args.kwargs['headers'], {'Content-Type': 'application/json'})

    def test_stream_must_finish_and_cancel_is_checked_before_connect(self):
        record = {'model': self.profile['model'], 'choices': [{'index': 0,
                  'delta': {'content': 'Chào.'}, 'finish_reason': 'stop'}]}
        frame = ('data: ' + json.dumps(record) + '\n\n').encode()
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect:
            server = connect.return_value
            server.getresponse.side_effect = [
                self.response(frame[:7], frame[7:], b'data: [DONE]\n\n'),
                self.response(frame),
            ]
            profile = {**self.profile, 'local_stream': True}
            data, _ = providers.call(profile, 'system', {})
            self.assertEqual(data, 'Chào.')
            with self.assertRaisesRegex(providers.ProviderJSONError, 'completion marker'):
                providers.call(profile, 'system', {})
            connect.reset_mock()
            with TemporaryDirectory() as name:
                cancel = Path(name) / 'cancel'
                cancel.touch()
                with self.assertRaisesRegex(ValueError, 'Đã hủy'):
                    providers.call({**profile, '_local_cancel': cancel}, 'system', {})
            connect.assert_not_called()

    def test_v4_profile_validation_and_runtime_dispatch(self):
        fixtures.ContinuityTests.setUp(self)
        service.save_profile(self.project, self.profile)
        run = service.prepare(self.project)['data']

        def result(method, resource, body=None, headers=None):
            content = json.loads(json.loads(body)['messages'][-1]['content'])
            output, _ = fixtures.ContinuityTests.answer(content)
            server.getresponse.return_value = self.response(json.dumps({
                'model': self.profile['model'], 'choices': [{'finish_reason': 'stop',
                                                            'message': {'content': output}}]}).encode())

        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect:
            server = connect.return_value
            server.request.side_effect = result
            group = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
            self.assertEqual(group['status'], 'completed')
            self.assertEqual(group['attempts'][-1]['backend'], 'local_openai_compatible')


    def test_timeout_and_invalid_response_do_not_use_cloud(self):
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect, \
                patch.object(providers, 'urlopen', side_effect=AssertionError('Unexpected cloud request')):
            timed_out = self.response()
            timed_out.read1.side_effect = TimeoutError
            connect.return_value.getresponse.side_effect = [timed_out, self.response(b'{"choices":')]
            with self.assertRaises(providers.ProviderTimeoutError):
                providers.call(self.profile, 'system', {'segments': []})
            with self.assertRaises(providers.ProviderJSONError):
                providers.call(self.profile, 'system', {'segments': []})
            self.assertEqual(connect.call_count, 2)

    def test_character_budget_rejects_before_opening_connection(self):
        with patch('manga_ai.translation.local_provider.HTTPConnection') as connect:
            with self.assertRaisesRegex(ValueError, 'character budget'):
                providers.call({**self.profile, 'max_input_chars': 20}, 's' * 21, {})
            connect.assert_not_called()
