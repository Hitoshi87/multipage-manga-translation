import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai.io import write_json
from manga_ai.translation import service, shorten

LONG = 'Tôi thật sự rất muốn nói với các bạn rằng chuyện này không hề đơn giản như mọi người vẫn nghĩ đâu'
SHORT = 'Chuyện này không đơn giản đâu'


class ShortenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.project = self.dir / 'project.json'
        service.save_profile(self.project, {'group_size': 20})
        page = self.dir / 'p'
        page.mkdir()
        (page / 'original.png').write_bytes(b'img')
        def region(rid, box, src):
            return {'id': rid, 'box': box, 'safe': box, 'fill': [255, 255, 255], 'auto_clean': False, 'source': src}
        regions = [region('B001', [100, 100, 130, 110], 'とても長い文章です'),            # small balloon, long text
                   region('B002', [400, 100, 360, 300], 'はい'),
                   region('B003', [100, 600, 360, 300], 'そうですね'),
                   region('B004', [500, 600, 360, 300], 'わかった')]
        write_json(page / 'manifest.json', {'schema': 1, 'width': 1008, 'height': 1440, 'regions': regions})
        service.index_page(self.project, page / 'manifest.json', 'page1', 1)
        run = service.prepare(self.project)['data']
        texts = {'B001': LONG, 'B002': 'Ừ', 'B003': 'Đúng vậy', 'B004': 'Hiểu rồi'}
        seg = {s['region_id']: s['id'] for s in service.load(self.project)['pages'][0]['segments']}
        self.ids = {v: k for k, v in seg.items()}
        def provider(profile, prompt, payload):
            rows = [{'id': x['id'], 'vi': texts[self.ids[x['id']]], 'flags': []} for x in payload['segments']]
            return json.dumps({'translations': rows}), {}
        with patch.object(service, 'call_provider', side_effect=provider):
            for g in run['groups']:
                service.run_group(self.project, run['id'], g['id'])
        self.run_id = run['id']
        self.seg = seg

    def row(self):
        run = service.load(self.project)['runs'][0]
        return next(v for g in run['groups'] for v in g['results'] if v['id'] == self.seg['B001'])

    def test_only_the_cramped_long_line_is_a_candidate(self):
        info = shorten.assess(self.project)
        self.assertEqual([c['region_id'] for c in info['candidates']], ['B001'])
        self.assertLess(info['candidates'][0]['budget'], len(LONG))

    def test_slice_only_counts_pages_actually_attempted(self):
        rows=[{'segment_id':self.seg['B001'],'page_id':'p1','jp':'とても長い文章です','vi':LONG,'budget':45},
              {'segment_id':self.seg['B003'],'page_id':'p2','jp':'そうですね','vi':'Đúng vậy','budget':20}]
        answer=lambda profile,prompt,payload:(json.dumps({'items':[{'id':x['id'],'vi':SHORT} for x in payload['items']]}),{})
        with patch.object(shorten,'assess',return_value={'candidates':rows}),patch.object(service,'call_provider',side_effect=answer):
            report=shorten.auto_shorten(self.project,rounds=1,max_pages_per_call=1)
        self.assertFalse(report['done'])
        state=service.load(self.project);saved={r['id']:r for g in state['runs'][-1]['groups'] for r in g['results']}
        self.assertEqual(saved[self.seg['B001']]['auto_shorten_attempts'],1)
        self.assertNotIn('auto_shorten_attempts',saved[self.seg['B003']])

    def test_payment_failure_stops_and_preserves_completed_pages(self):
        rows = [{'segment_id': self.seg[region], 'page_id': page, 'jp': 'そうですね', 'vi': LONG, 'budget': 45}
                for region, page in [('B001', 'p1'), ('B003', 'p2'), ('B004', 'p3')]]
        first = (json.dumps({'items': [{'id': self.seg['B001'], 'vi': SHORT}]}), {})
        with patch.object(shorten, 'assess', return_value={'candidates': rows}), \
             patch.object(service, 'call_provider', side_effect=[first, ValueError('API HTTP 402')]) as provider:
            report = shorten.auto_shorten(self.project, rounds=1)
        self.assertEqual(provider.call_count, 2)
        self.assertEqual(report['abort_reason'], 'API HTTP 402')
        self.assertFalse(report['done'])
        self.assertEqual(set(report['timings']), {'p1', 'p2'})
        self.assertEqual(self.row()['lettering_translation'], SHORT)
        run = service.load(self.project)['runs'][-1]
        saved = {r['id']:r for g in run['groups'] for r in g['results']}
        self.assertNotIn('auto_shorten_attempts', saved[self.seg['B003']])
        self.assertNotIn('auto_shorten_attempts', saved[self.seg['B004']])

    def test_a_shorter_rewrite_is_a_proposal_until_manually_approved(self):
        def provider(profile, prompt, payload):
            self.assertEqual(profile['thinking'], 'disabled')
            return json.dumps({'items': [{'id': payload['items'][0]['id'], 'vi': SHORT}]}), {}
        with patch.object(service, 'call_provider', side_effect=provider):
            report = shorten.auto_shorten(self.project)
        self.assertEqual(len(report['shortened']), 1)
        self.assertGreater(report['timings']['page1'], 0)
        row = self.row()
        self.assertEqual(row['semantic_translation'], LONG)
        self.assertEqual(row['lettering_translation'], SHORT)
        self.assertEqual(row['lettering_status'], 'proposed')
        self.assertIn('lettering_needs_review',row['qa_warnings'])
        before=service.export_mapping(self.project,self.run_id,draft=True)['data']['pages'][0]['mapping'][0]
        self.assertEqual(before['translation'],LONG)
        service.approve_lettering(self.project,self.run_id,self.seg['B001'],SHORT)
        after=service.export_mapping(self.project,self.run_id,draft=True)['data']['pages'][0]['mapping'][0]
        self.assertEqual(after['translation'],SHORT)
        self.assertEqual(self.row()['semantic_translation'],LONG)

    def test_bad_rewrites_are_rejected(self):
        for bad in (LONG + ' nữa', '短くする', 'Chuyện **này** không đơn giản đâu', ''):
            def provider(profile, prompt, payload, bad=bad):
                return json.dumps({'items': [{'id': payload['items'][0]['id'], 'vi': bad}]}), {}
            with patch.object(service, 'call_provider', side_effect=provider):
                report = shorten.auto_shorten(self.project, rounds=1)
            self.assertEqual(report['shortened'], [], bad)
            self.assertEqual(self.row()['semantic_translation'], LONG)
            # attempts are capped, so reset for the next case
            state = service.load(self.project)
            for g in state['runs'][0]['groups']:
                for r in g['results']:
                    r.pop('auto_shorten_attempts', None)
            service.save(self.project, state)

    def test_human_approved_text_and_exhausted_attempts_are_left_alone(self):
        service.accept(self.project, self.run_id, [{'id': self.seg['B001'], 'text': LONG}])
        self.assertEqual(shorten.assess(self.project)['candidates'], [])
        state = service.load(self.project)
        row = next(v for g in state['runs'][0]['groups'] for v in g['results'] if v['id'] == self.seg['B001'])
        row['status'] = 'validated'
        row['auto_shorten_attempts'] = 2
        service.save(self.project, state)
        self.assertEqual(shorten.assess(self.project)['candidates'], [])

    def test_provider_failure_is_reported_not_raised(self):
        with patch.object(service, 'call_provider', side_effect=ValueError('API tạm thời lỗi HTTP 503')):
            report = shorten.auto_shorten(self.project)
        self.assertEqual(report['shortened'], [])
        self.assertEqual(len(report['errors']), 1)


if __name__ == '__main__':
    unittest.main()
