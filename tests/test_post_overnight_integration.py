"""Exercise bridge, local transport, context and publish with synthetic inputs."""

from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import socket
from threading import Thread
import unittest
from unittest.mock import patch

from manga_ai import feedback_importer
from manga_ai.cli import dispatch
from manga_ai.io import read_json, write_json
from manga_ai.project_lock import project_lock
from manga_ai.reference_alignment import ReferenceItem, propose_alignment
from manga_ai.translation import scene_context, series_context, service
from manga_ai.translation.replay_fixture import ReplayFixtures, RequestIdentity
from manga_ai.translation.series_memory import Evidence, Fact, MemoryConflict, Position, Scope, SeriesMemory, Target
from tests import test_series_context as fixtures


@contextmanager
def offline_transport(respond, *, tcp=False):
    """Keep the HTTP client on its normal code path, without the cloud transport."""
    failures = []
    workers = []
    server = None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            try:
                assert self.path == '/v1/chat/completions'
                assert self.headers.get('Authorization') is None
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                body = json.dumps(respond(request)).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                failures.append(exc)
                self.send_error(500)

    if tcp:
        from http.server import HTTPServer
        server = HTTPServer(('127.0.0.1', 0), Handler)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        workers.append(worker)
        port = server.server_port
    else:
        port = 32123
    original = socket.create_connection

    class PairClient:
        def __init__(self, peer):
            self.peer = peer

        def __getattr__(self, name):
            return getattr(self.peer, name)

        def setsockopt(self, level, option, value):
            # The HTTP parser uses a stream. Unix socket pairs have no TCP Nagle setting.
            if (level, option) != (socket.IPPROTO_TCP, socket.TCP_NODELAY):
                self.peer.setsockopt(level, option, value)

    def connect(address, timeout, *_args, **_kwargs):
        if address != ('127.0.0.1', port):
            raise AssertionError('Unexpected network destination')
        if server is not None:
            return original(address, timeout)
        client, peer = socket.socketpair()
        client.settimeout(timeout)
        peer.settimeout(5)

        def handle():
            with peer:
                Handler(peer, ('offline', 0), None)
        worker = Thread(target=handle, daemon=True)
        workers.append(worker)
        worker.start()
        return PairClient(client)

    try:
        with patch('socket.create_connection', side_effect=connect), patch(
            'manga_ai.translation.providers.urlopen', side_effect=AssertionError('Cloud transport is forbidden')
        ):
            yield port
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        for worker in workers:
            worker.join(5)
        if failures:
            raise failures[0]


class PostOvernightIntegrationTest(unittest.TestCase):
    def setUp(self):
        fixtures.SeriesContextTest.setUp(self)

    def bridge(self, action, **fields):
        return dispatch({'operation': 'translation_' + action, 'project': str(self.project), **fields})

    def prepare_local(self, port):
        self.bridge('profile', profile={
            'group_size': 1, 'context_segments': 0, 'dialogue_review': True,
            'provider_kind': 'local_openai_compatible', 'base_url': f'http://127.0.0.1:{port}/v1',
            'model': 'fixture', 'timeout': 5,
            'series_memory': {'binding': self.binding.name, 'database': self.database.name},
        })
        run = self.bridge('prepare')['data']
        group = next(group for group in run['groups'] if group['targets'][0]['page_id'] == 'page2')
        return run, group

    @staticmethod
    def answer(request):
        content = json.loads(request['messages'][1]['content'])
        raw = {'translations': [{'id': row['id'], 'vi': 'Xin chào.', 'flags': []}
                                for row in content['segments']]}
        return {'model': request['model'], 'choices': [{
            'message': {'content': json.dumps(raw, ensure_ascii=False)}, 'finish_reason': 'stop',
        }], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}

    def audit_wire_snapshot(self, *, tcp=False):
        requests = []
        recorder = ReplayFixtures(self.root / 'synthetic-replay.db', keep_dialogue=True)
        identities = []
        source_file = self.root / 'page2'
        source_file.write_bytes(b'audit isolation fixture')

        def respond(request):
            content = json.loads(request['messages'][1]['content'])
            requests.append(content)
            stage = 'integrated_review' if 'draft_translations' in content else 'draft'
            prompt_revision = hashlib.sha256(request['messages'][0]['content'].encode()).hexdigest()
            identity = RequestIdentity.from_request(stage, 'offline-loopback', 'fixture-r1',
                                                    prompt_revision, target['source_revision'], request)
            identities.append(identity)
            answer = self.answer(request)
            recorder.record(identity, origin='synthetic', raw=answer['choices'][0]['message']['content'],
                            target_ids=[target['id']], usage=answer['usage'])
            return answer

        with offline_transport(respond, tcp=tcp) as port:
            run, group = self.prepare_local(port)
            target = group['targets'][0]
            fields = {'page_id': target['page_id'], 'input': str(source_file), 'run_id': run['id'],
                      'render': {'formats': ['pdf'], 'version': 1}}
            self.assertEqual(self.bridge('output_inspect', **fields)['state'], 'incomplete')
            result = self.bridge('run_group', run_id=run['id'], group_id=group['id'])['data']
            self.assertEqual(result['status'], 'completed')
            self.assertEqual(service.dialogue_review_status(result), 'completed')
            ready = self.bridge('output_inspect', **fields)
            self.assertEqual(ready['state'], 'ready')
            with SeriesMemory(self.database) as store:
                memory_revision = store.revision
            page = next(page for page in service.load(self.project)['pages'] if page['page_id'] == target['page_id'])
            region = next(row['region_id'] for row in page['segments'] if row['id'] == target['id'])
            decision = dispatch({'operation': 'feedback_apply_decision', 'project': str(self.project),
                                 'decision': {'intent': 'record_only', 'reviewer': 'test-fixture',
                                              'candidate_id': 'wire-check', 'run_id': run['id'],
                                              'segment_id': target['id'], 'region_id': region}})
            self.assertTrue(decision['applied'])
            self.assertEqual(self.bridge('output_inspect', **fields)['revision'], ready['revision'])
            with SeriesMemory(self.database) as store:
                self.assertEqual(store.revision, memory_revision)
            # Completed group resumes without dispatching another provider call.
            self.bridge('run_group', run_id=run['id'], group_id=group['id'])
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]['series_memory'], requests[1]['series_memory'])
        self.assertEqual(requests[0]['series_memory']['facts'][0]['value'], 'Xin chào')
        for identity in identities:
            self.assertIsNone(recorder.replay(identity))
            self.assertIsNotNone(recorder.replay(identity, origin='synthetic'))

    def test_bridge_real_http_parser_preserves_memory_through_publish(self):
        self.audit_wire_snapshot()

    def rebind_external(self):
        origin = self.root / 'prior.json'
        write_json(origin, service.load(self.project))
        data = read_json(self.binding)
        entry = data['sources'].pop(self.reference)
        entry['project'] = origin.name
        position = Position(*entry['position'])
        reference = series_context.source_reference(origin.name, entry['page_id'], entry['segment_id'],
                                                    entry['ordinal'], position, entry['source_page'])
        data['sources'][reference] = entry
        write_json(self.binding, data)
        with SeriesMemory(self.database) as store:
            def change(operation):
                return dict(operation_id=operation, actor='isolated-fixture', expected_revision=store.revision)
            store.add_evidence(Evidence('external', 'example', 'ja', position, '001',
                                        self.source['source_revision'], 'r1', reference), **change('new-source'))
            store.propose(Fact('external-term', 'external', 'term', 'こんにちは', '', 'Xin chào',
                               position, position), **change('new-proposal'))
            store.decide('external-term', 'approved', **change('seed-fixture'))
        return origin

    def test_busy_cross_project_lock_fails_publish_without_waiting_or_duplicate(self):
        origin = self.rebind_external()
        requests = []

        def respond(request):
            requests.append(json.loads(request['messages'][1]['content']))
            return self.answer(request)

        with offline_transport(respond) as port:
            run, group = self.prepare_local(port)
            with project_lock(origin):
                with self.assertRaisesRegex(MemoryConflict, 'source project is being edited'):
                    self.bridge('run_group', run_id=run['id'], group_id=group['id'])
            saved = next(item for item in service.load(self.project)['runs'][-1]['groups']
                         if item['id'] == group['id'])
            self.assertEqual(saved['status'], 'failed')
            self.assertFalse(saved['results'])
            result = self.bridge('run_group', run_id=run['id'], group_id=group['id'])['data']
            self.assertEqual(result['status'], 'completed')
            self.assertTrue(result['attempts'][-1]['draft_reused'])
        self.assertEqual(len(requests), 3)
        self.assertTrue(all(len(request['series_memory']['facts']) == 1 for request in requests))

    def test_cross_project_ocr_edit_invalidates_snapshot_before_publish(self):
        origin = self.rebind_external()
        requests = []

        def respond(request):
            content = json.loads(request['messages'][1]['content'])
            requests.append(content)
            if 'draft_translations' in content and len(requests) == 2:
                dispatch({'operation': 'translation_source', 'project': str(origin),
                          'segment_id': self.source['id'], 'text': 'おはよう', 'verified': True})
            return self.answer(request)

        with offline_transport(respond) as port:
            run, group = self.prepare_local(port)
            with self.assertRaisesRegex(MemoryConflict, 'evidence or context changed'):
                self.bridge('run_group', run_id=run['id'], group_id=group['id'])
            result = self.bridge('run_group', run_id=run['id'], group_id=group['id'])['data']
            self.assertEqual(result['attempts'][-1]['series_memory']['fact_count'], 0)
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[0]['series_memory'], requests[1]['series_memory'])
        self.assertTrue(all('series_memory' not in payload for payload in requests[2:]))

    def test_reference_candidate_cannot_be_applied_as_p2_decision_or_p6_fact(self):
        def row(edition, identifier, page):
            return ReferenceItem(identifier, 'example', edition, 'region', 'parent-' + edition,
                                 2, page, 1, 'r1', 'こんにちは')
        result = propose_alignment([row('ja', 'one', '001')], [row('en', 'two', '002')],
                                   series='example', target_edition='ja', reference_edition='en',
                                   level='region', parent_pairs={'parent-ja': 'parent-en'})
        proposal, = result['pairs']
        before = self.project.read_bytes()
        with SeriesMemory(self.database) as store:
            revision = store.revision
        with self.assertRaisesRegex(ValueError, 'Ý định duyệt'):
            feedback_importer.apply_decision(self.project, proposal)
        self.assertEqual(self.project.read_bytes(), before)
        with SeriesMemory(self.database) as store:
            self.assertEqual(store.revision, revision)

    def test_prescan_candidate_does_not_unlock_a_directed_fact(self):
        scope = Scope('example', 'ja', 'r1')
        target_position = Position(2, 1, 2)
        candidate = scene_context.Observation(
            'p', scope, target_position, '002', 'ocr', 'speaker', 'p1', 'candidate',
            target_position, ('segment',),
        )
        result = scene_context.reconcile(scope, [candidate], {'segment': target_position}, {'002': 'ocr'})
        self.assertEqual(result['context']['roles'], {})
        with SeriesMemory(self.database) as store:
            reference = self.reference
            position = Position(2, 1, 1)
            fact = Fact('address', 'e', 'address', 'p1', 'p2', 'anh', position, position)
            store.propose(fact, operation_id='proposal', actor='fixture', expected_revision=store.revision)
            store.decide('address', 'approved', operation_id='seed-address', actor='fixture',
                         expected_revision=store.revision)
            facts = store.retrieve(scope, [Target('segment', target_position, '002', '別の会話', '', 'p2')],
                                   {reference: self.source['source_revision']})['facts']
            self.assertEqual(facts, [])
