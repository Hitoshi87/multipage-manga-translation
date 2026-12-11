import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from manga_ai.io import write_json
from manga_ai.translation import service

class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name); self.project=self.dir/'project.json'
        service.save_profile(self.project, {'group_size':1})
        for n in (1,2):
            page=self.dir/str(n);page.mkdir();(page/'original.png').write_bytes(b'same image'+bytes([n]))
            region={'id':'B001','box':[1,1,8,8],'safe':[1,1,8,8],'fill':[255,255,255], 'auto_clean':False,'source':'こんにちは'+str(n)}
            write_json(page/'manifest.json',{'schema':1,'width':10,'height':10,'regions':[region]})
            service.index_page(self.project,page/'manifest.json','page'+str(n),n)
    def provider(self, profile, prompt, payload):
        return json.dumps({'translations':[{'id':x['id'],'vi':'Xin chào','flags':[]} for x in payload['segments']]}), {'usage':{'total_tokens':10},'latency_ms':1,'model_returned':'mock'}

    def test_verify_page_checks_rgb_strips_and_preserves_transparency_normalization(self):
        from PIL import Image

        manifest = self.dir/'1'/'manifest.json'
        original = Image.new('RGB', (23, 513), 'white')
        original.save(manifest.with_name('original.png'))
        snapshot = self.dir/'snapshot.png'
        original.save(snapshot, compress_level=0)
        service.verify_page(manifest, snapshot)
        original.putpixel((22, 512), (254, 255, 255))
        original.save(snapshot)
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            service.verify_page(manifest, snapshot)
        Image.new('RGBA', (23, 513), (0, 0, 0, 0)).save(snapshot)
        service.verify_page(manifest, snapshot)

    def test_malformed_response_keeps_bounded_diagnostic_without_completing_group(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service, 'call_provider', return_value=('gateway failure ' * 200, {})):
            with self.assertRaisesRegex(ValueError, 'Invalid translation JSON'):
                service.run_group(self.project, run['id'], group['id'])
        saved=service.load(self.project)['runs'][-1]['groups'][0]
        self.assertEqual(saved['status'], 'failed')
        self.assertEqual(len(saved['attempts'][-1]['response_excerpt']), 1000)

    def test_malformed_excerpt_redacts_custom_provider_key_before_truncating(self):
        service.save_profile(self.project, {'group_size': 1, 'key_env': 'MMT_TEST_CUSTOM_KEY'})
        run = service.prepare(self.project)['data']
        group = run['groups'][0]
        canary = 'sandbox-key-private-2198'
        with (patch.dict('os.environ', {'MMT_TEST_CUSTOM_KEY': canary}),
              patch.object(service, 'call_provider', return_value=('x' * 980 + canary, {}))):
            with self.assertRaisesRegex(ValueError, 'Invalid translation JSON'):
                service.run_group(self.project, run['id'], group['id'])
        excerpt = service.load(self.project)['runs'][-1]['groups'][0]['attempts'][-1]['response_excerpt']
        self.assertIn('[redacted]', excerpt)
        self.assertNotIn(canary[:19], excerpt)

    def test_cancel_after_provider_reply_releases_project_without_publishing(self):
        from manga_ai.cli import dispatch
        from manga_ai.project_lock import project_lock

        run = service.prepare(self.project)['data']
        group = run['groups'][0]
        marker = self.dir/'cancel'

        def provider(*args):
            marker.touch()
            return self.provider(*args)

        request = {'operation': 'translation_run_group', 'project': str(self.project),
                   'run_id': run['id'], 'group_id': group['id'], 'cancel': str(marker),
                   'worker_scope': str(self.project)}
        with patch.object(service, 'call_provider', side_effect=provider):
            with self.assertRaisesRegex(ValueError, 'Đã hủy'):
                dispatch(request)
        saved = service.load(self.project)['runs'][-1]['groups'][0]
        self.assertNotEqual(saved['status'], 'completed')
        self.assertFalse(saved.get('results'))
        marker.unlink()
        with project_lock(str(self.project)+'.workers', timeout=0), project_lock(self.project, timeout=0):
            pass

    def test_new_run_removes_all_name_suffixes_and_keeps_provider_text(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        raw=json.dumps({'translations':[{'id':group['targets'][0]['id'],'vi':'Ajisawa-san và Yuki-kun.','flags':[]}]})
        with patch.object(service,'call_provider',return_value=(raw,{})):
            result=service.run_group(self.project,run['id'],group['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'],'Ajisawa và Yuki.')
        self.assertEqual(result['provider_translation'],'Ajisawa-san và Yuki-kun.')
        self.assertEqual(result['text_adjustments'][0]['count'],2)

    def test_old_frozen_run_is_not_silently_postprocessed(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        state=service.load(self.project);state['runs'][-1].pop('translation_quality_version');state['runs'][-1]['compiled_system']='Legacy frozen prompt'
        service.save(self.project,state)
        raw=json.dumps({'translations':[{'id':group['targets'][0]['id'],'vi':'Ken-san.','flags':[]}]})
        with patch.object(service,'call_provider',return_value=(raw,{})):
            result=service.run_group(self.project,run['id'],group['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'],'Ken-san.')
        self.assertNotIn('honorific_left', result.get('qa_warnings', []))

    def test_explicit_keep_suffix_policy(self):
        service.save_profile(self.project,{'group_size':1,'strip_honorifics':False})
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        raw=json.dumps({'translations':[{'id':group['targets'][0]['id'],'vi':'Ken-san.','flags':[]}]})
        with patch.object(service,'call_provider',return_value=(raw,{})):
            result=service.run_group(self.project,run['id'],group['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'],'Ken-san.')
        self.assertNotIn('honorific_left', result.get('qa_warnings', []))

    def test_terms_follow_profile_glossary_and_record_exact_replacements(self):
        service.save_profile(self.project, {
            'group_size': 1, 'forbidden_terms': [' Ajisawa ', 'Ajizawa', 'Ajisawa', 'Unmapped'],
            'glossary': 'Ajisawa / Ajizawa → Shinjuku\nUnmapped → Destination chỉ khi nói về nhân vật chính',
        })
        profile = service.load(self.project)['profiles'][-1]['values']
        self.assertEqual(profile['forbidden_terms'], ['Ajisawa', 'Ajizawa', 'Unmapped'])
        with self.assertRaisesRegex(ValueError, 'Latin'):
            service.save_profile(self.project, {'forbidden_terms': ['新宿']})
        source = service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project, source['id'], 'こんにちは', verified=True)
        run = service.prepare(self.project)['data']
        group = run['groups'][0]
        original = 'Anh Ajisawa-san, Ajizawa, Unmapped.'
        raw = json.dumps({'translations': [{'id': group['targets'][0]['id'], 'vi': original, 'flags': []}]})
        with patch.object(service, 'call_provider', return_value=(raw, {})):
            row = service.run_group(self.project, run['id'], group['id'])['data']['results'][0]
        self.assertEqual(row['semantic_translation'], 'Anh Shinjuku, Shinjuku, Unmapped.')
        self.assertEqual(row['provider_translation'], original)
        self.assertEqual(row['text_adjustments'], [
            {'kind': 'glossary_replaced', 'from': 'Ajisawa', 'to': 'Shinjuku'},
            {'kind': 'glossary_replaced', 'from': 'Ajizawa', 'to': 'Shinjuku'},
            {'kind': 'honorific_removed', 'count': 1},
        ])
        self.assertIn('glossary_leftover', row['qa_warnings'])
        self.assertEqual(row['flags'], [])

    def test_repeated_particle_across_groups_requires_confirmed_speaker(self):
        state = service.load(self.project)
        for page in state['pages']:
            segment = page['segments'][0]
            segment['speaker'] = {'status': 'confirmed', 'candidate': 'A'}
            segment['source_status'] = 'verified'
        service.save(self.project, state)
        run = service.prepare(self.project)['data']

        def provider(profile, prompt, payload):
            return json.dumps({'translations': [{'id': target['id'], 'vi': 'Đúng nhỉ!', 'flags': []}
                                                for target in payload['segments']]}), {}

        with patch.object(service, 'call_provider', side_effect=provider):
            first, second = [service.run_group(self.project, run['id'], group['id'])['data']['results'][0]
                             for group in run['groups']]
        self.assertNotIn('repeated_particle', first.get('qa_warnings', []))
        self.assertIn('repeated_particle', second['qa_warnings'])
        self.assertEqual(second['flags'], [])

    def test_style_examples_fit_draft_and_review_without_adding_requests(self):
        examples = 'x' * 1500
        saved = service.save_profile(self.project, {'style_examples': examples})['data']['values']
        self.assertEqual(saved['group_size'], 1)
        profile = {**saved, 'dialogue_review': True}
        limit = len(service.compose(profile)) + 4000
        service.save_profile(self.project, {**profile, 'max_input_chars': limit})
        run = service.prepare(self.project)['data']

        def provider(values, prompt, payload):
            self.assertEqual(prompt.count('STYLE_EXAMPLES:'), 1)
            self.assertIn(examples, prompt)
            self.assertLessEqual(len(prompt) + len(json.dumps(payload, ensure_ascii=False)), limit)
            return self.provider(values, prompt, payload)

        with patch.object(service, 'call_provider', side_effect=provider) as call:
            result = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result['attempts'][-1]['dialogue_review']['status'], 'completed')

    def test_bilingual_context_uses_completed_previous_group_without_extra_calls(self):
        run=service.prepare(self.project)['data'];first,second=run['groups'];payloads=[]
        def provider(profile,prompt,payload):
            payloads.append(payload)
            return json.dumps({'translations':[{'id':t['id'],'vi':'Tôi chào cậu.','flags':[]} for t in payload['segments']]}),{}
        with patch.object(service,'call_provider',side_effect=provider) as call:
            service.run_group(self.project,run['id'],first['id'])
            result=service.run_group(self.project,run['id'],second['id'])['data']
        self.assertEqual(call.call_count,2)
        self.assertNotIn('prior_translations',payloads[0])
        self.assertEqual(payloads[1]['prior_translations'][0]['vi'],'Tôi chào cậu.')
        self.assertEqual(payloads[1]['prior_translations'][0]['speaker']['status'],'unknown')
        self.assertEqual(result['attempts'][-1]['context_translation_ids'],[first['targets'][0]['id']])

    def test_bilingual_context_cannot_exceed_input_limit(self):
        profile = service.load(self.project)['profiles'][-1]['values']
        limit = len(service.compose(profile)) + 2000
        service.save_profile(self.project, {'group_size': 1, 'max_input_chars': limit})
        run=service.prepare(self.project)['data'];first,second=run['groups'];payloads=[]
        def provider(profile,prompt,payload):
            self.assertLessEqual(len(prompt) + len(json.dumps(payload, ensure_ascii=False)), limit)
            payloads.append(payload)
            return json.dumps({'translations':[{'id':t['id'],'vi':'a'*6000,'flags':[]} for t in payload['segments']]}),{}
        with patch.object(service,'call_provider',side_effect=provider):
            service.run_group(self.project,run['id'],first['id']);service.run_group(self.project,run['id'],second['id'])
        self.assertNotIn('prior_translations',payloads[1])

    def test_legacy_profile_roundtrip_keeps_revision(self):
        state=service.load(self.project);values=state['profiles'][-1]['values'];values.pop('strip_honorifics');values['context_segments']=2
        state['profiles'][-1]['revision']=service.digest(values);service.save(self.project,state)
        result=service.save_profile(self.project,values)['data']
        self.assertEqual(result['revision'],state['profiles'][-1]['revision'])
        self.assertEqual(len(service.load(self.project)['profiles']),1)

    def test_unverified_numerals_are_queued_for_review(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            row=service.run_group(self.project,run['id'],group['id'])['data']['results'][0]
        self.assertIn('numeric_source_unverified',row['qa_warnings'])
        self.assertIn('needs_review',row['flags'])

    def test_human_corrected_numerals_do_not_get_unverified_warning(self):
        seg=service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project,seg['id'],'１００円')
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            row=service.run_group(self.project,run['id'],group['id'])['data']['results'][0]
        self.assertNotIn('numeric_source_unverified',row.get('qa_warnings',[]))
    def test_resume_approval_and_invalidation(self):
        run=service.prepare(self.project)['data']; g1,g2=run['groups']
        with patch.object(service,'call_provider',side_effect=self.provider) as provider:
            service.run_group(self.project,run['id'],g1['id'])
            service.run_group(self.project,run['id'],g1['id'])
            self.assertEqual(provider.call_count,1)
            service.run_group(self.project,run['id'],g2['id'])
        data=service.load(self.project); rows=data['runs'][0]['groups'][0]['results']
        service.accept(self.project,run['id'],[{'id':rows[0]['id'],'text':'Xin chào'}])
        self.assertEqual(len(service.export_mapping(self.project,run['id'])['data']['pages'][0]['mapping']),1)
        service.edit_source(self.project,rows[0]['id'],'さようなら')
        self.assertEqual(service.export_mapping(self.project,run['id'])['data']['pages'][0]['mapping'],[])
    def test_invalid_json_does_not_save_results(self):
        run=service.prepare(self.project)['data']; group=run['groups'][0]
        with patch.object(service,'call_provider',return_value=('{',{'finish_reason':'stop','usage':{'total_tokens':17}})):
            with self.assertRaises(ValueError): service.run_group(self.project,run['id'],group['id'])
        actual=service.load(self.project)['runs'][0]['groups'][0]
        self.assertEqual(actual['status'],'failed');self.assertEqual(actual['results'],[])
        self.assertEqual(actual['attempts'][-1]['usage']['total_tokens'],17)
    def test_reindex_preserves_only_matching_source_page_geometry(self):
        before=service.load(self.project)['pages'][0]['segments'][0]['id']
        service.index_page(self.project,self.dir/'1/manifest.json','page1',1)
        self.assertEqual(before,service.load(self.project)['pages'][0]['segments'][0]['id'])
        (self.dir/'1/original.png').write_bytes(b'different')
        service.index_page(self.project,self.dir/'1/manifest.json','page1',1)
        self.assertNotEqual(before,service.load(self.project)['pages'][0]['segments'][0]['id'])

    def test_changed_context_invalidates_prepared_group(self):
        run=service.prepare(self.project)['data']; second=run['groups'][1]
        service.edit_source(self.project, run['groups'][0]['targets'][0]['id'], 'さようなら')
        with patch.object(service,'call_provider') as provider:
            with self.assertRaises(ValueError): service.run_group(self.project,run['id'],second['id'])
            provider.assert_not_called()

    def test_invalid_placeholder_edit_cannot_be_approved(self):
        state=service.load(self.project); segment=state['pages'][0]['segments'][0]
        service.edit_source(self.project,segment['id'],'こんにちは {name}')
        run=service.prepare(self.project)['data']; group=run['groups'][0]
        def translated(profile,prompt,payload):
            return json.dumps({'translations':[{'id':segment['id'],'vi':'Chào {name}','flags':[]}]}), {}
        with patch.object(service,'call_provider',side_effect=translated):
            service.run_group(self.project,run['id'],group['id'])
        with self.assertRaises(ValueError): service.accept(self.project,run['id'],[{'id':segment['id'],'text':'Chào'}])

    def test_unverified_ocr_cannot_auto_accept(self):
        service.save_profile(self.project, {'group_size':1,'auto_accept':True})
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            result=service.run_group(self.project,run['id'],group['id'])['data']
        self.assertEqual(result['results'][0]['status'],'needs_review')
        segment=service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project,segment['id'],segment['jp'],verified=True)
        self.assertEqual(service.export_mapping(self.project,run['id'])['data']['pages'][0]['mapping'],[])
        fresh=service.prepare(self.project)['data'];group=fresh['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            result=service.run_group(self.project,fresh['id'],group['id'])['data']
        self.assertEqual(result['results'][0]['status'],'auto_accepted')

    def test_excluded_region_is_not_required_for_mapping(self):
        segment=service.load(self.project)['pages'][0]['segments'][0]
        service.exclude_source(self.project,segment['id'])
        run=service.prepare(self.project)['data']
        self.assertNotIn(segment['id'],[t['id'] for g in run['groups'] for t in g['targets']])
        page=service.export_mapping(self.project,run['id'])['data']['pages'][0]
        self.assertEqual(page['required_count'],0)
        self.assertEqual(page['excluded_regions'],['B001'])

    def test_provider_failure_metadata_is_preserved(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=service.ProviderResponseError('truncated',{'finish_reason':'length','usage':{'total_tokens':19}})):
            with self.assertRaises(ValueError):service.run_group(self.project,run['id'],group['id'])
        attempt=service.load(self.project)['runs'][0]['groups'][0]['attempts'][-1]
        self.assertEqual(attempt['finish_reason'],'length')
        self.assertEqual(attempt['usage']['total_tokens'],19)

    def test_advisory_review_does_not_overwrite_translation(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            result=service.run_group(self.project,run['id'],group['id'])['data']
        row=result['results'][0]
        review={'issues':[{'segment_id':row['id'],'category':'meaning','severity':'major','explanation':'thiếu ý','proposed_fix':'Chào bạn'}]}
        with patch.object(service,'call_provider',return_value=(json.dumps(review),{'usage':{}})):
            self.assertEqual(service.review_group(self.project,run['id'],group['id'])['data']['issues'][0]['severity'],'major')
        current=service.load(self.project)['runs'][0]['groups'][0]
        self.assertEqual(current['results'][0]['semantic_translation'],'Xin chào')
        self.assertEqual(current['results'][0]['status'],'needs_review')

    def test_failed_advisory_review_records_usage_without_changing_translation(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):
            service.run_group(self.project,run['id'],group['id'])
        with patch.object(service,'call_provider',return_value=('',{'usage':{'total_tokens':23},'finish_reason':'stop'})):
            with self.assertRaises(ValueError):service.review_group(self.project,run['id'],group['id'])
        saved=service.load(self.project)['runs'][0]['groups'][0]
        self.assertEqual(saved['review_attempts'][0]['metadata']['usage']['total_tokens'],23)
        self.assertEqual(saved['results'][0]['semantic_translation'],'Xin chào')

    def test_crop_and_baberu_suggestion_do_not_change_source(self):
        from PIL import Image
        path=self.dir/'1/original.png';Image.new('RGB',(10,10),'white').save(path)
        page=service.index_page(self.project,self.dir/'1/manifest.json','page1',1)['data']
        segment=page['segments'][0]
        with patch('manga_ai.baberu_ocr.read',return_value='おはよう'):
            result=service.ocr_crop(self.project,segment['id'],candidate=True)['data']
        self.assertTrue(Path(result['crop']).is_file())
        self.assertEqual(result['candidate'],'おはよう')
        self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['jp'],segment['jp'])

    def test_printed_ocr_reading_remains_unreviewed_and_cannot_drive_clean(self):
        import numpy as np
        from PIL import Image
        from manga_ai.engine import clean_block_reason
        from manga_ai.printed_ocr import recover

        source = '九月の運動会'
        rgb = np.full((180, 300, 3), 255, dtype=np.uint8)
        with (patch('manga_ai.model_preview.ctd_mask'),
              patch('manga_ai.printed_ocr._groups', return_value=[([2, 2, 200, 40], .8, 320)]),
              patch('manga_ai.baberu_ocr.read', return_value=source),
              patch('manga_ai.engine.ocr_words', return_value=[{'text':source, 'confidence':88}])):
            region, = recover(rgb, ['jpn'])
        self.assertFalse(region.pop('_mask').any())
        region['id'] = 'B001'
        manifest = {'schema':1, 'lang':'jpn', 'width':300, 'height':180, 'regions':[region]}
        self.assertFalse(region['auto_clean'])
        self.assertTrue(clean_block_reason(manifest, region))
        path = self.dir/'1/manifest.json'
        Image.fromarray(rgb).save(path.parent/'original.png')
        write_json(path, manifest)
        service.index_page(self.project, path, 'page1', 1)
        with patch('manga_ai.baberu_ocr.read') as read:
            service.auto_ocr_page(self.project, 'page1')
            read.assert_not_called()
        segment = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(segment['jp'], source)
        self.assertEqual(segment['source_status'], 'unreviewed')
        self.assertEqual(segment['ocr_evidence']['origin'], 'baberu_printed_consensus')
        self.assertIsNone(segment['ocr_evidence']['confidence'])

    def test_batch_suggestions_are_bounded_and_do_not_change_sources(self):
        ids=[p['segments'][0]['id'] for p in service.load(self.project)['pages']]
        with patch.object(service,'ocr_crop',side_effect=lambda path, sid, **kw: {'data':{'segment_id':sid,'candidate':'候補'}}) as crop:
            result=service.ocr_suggest_batch(self.project,ids)['data']['items']
        self.assertEqual([x['segment_id'] for x in result],ids)
        self.assertEqual(crop.call_count,2)
        with self.assertRaises(ValueError):service.ocr_suggest_batch(self.project,ids*5)
        self.assertTrue(all(p['segments'][0]['source_status']=='unreviewed' for p in service.load(self.project)['pages']))

    def test_legacy_segment_hash_and_provenance_invalidation(self):
        segment=service.load(self.project)['pages'][0]['segments'][0]
        keys=('id','page_id','page_ordinal','region_id','order','panel_id','panel_status','source_revision','source_status')
        old={'source_revision':segment['source_revision'],'source_status':segment['source_status'],
             'segment_version':service.digest({key:segment.get(key) for key in keys})}
        self.assertTrue(service.same_source(old,segment))
        service.edit_source(self.project,segment['id'],segment['jp'],based_on='baberu')
        updated=service.load(self.project)['pages'][0]['segments'][0]
        self.assertFalse(service.same_source(old,updated))
        self.assertEqual(updated['source_provenance']['based_on'],'baberu')

    def test_preview_matches_sent_system_and_user_payload(self):
        from manga_ai.cli import dispatch
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        preview=dispatch({'operation':'translation_preview_group','project':str(self.project),
                          'run_id':run['id'],'group_id':group['id']})
        with patch.object(service,'call_provider',side_effect=self.provider) as provider:
            service.run_group(self.project,run['id'],group['id'])
        self.assertEqual(provider.call_args.args[1],preview['system'])
        self.assertEqual(provider.call_args.args[2],preview['payload'])

    def test_draft_mapping_is_visible_without_approval_and_does_not_approve(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        with patch.object(service,'call_provider',side_effect=self.provider):service.run_group(self.project,run['id'],group['id'])
        self.assertEqual(service.export_mapping(self.project,run['id'])['data']['pages'][0]['mapping'],[])
        draft=service.export_mapping(self.project,run['id'],draft=True)
        self.assertEqual(len(draft['data']['pages'][0]['mapping']),1)
        self.assertEqual(draft['data']['pages'][0]['review'][0]['source_status'],'unreviewed')
        self.assertEqual(service.load(self.project)['runs'][0]['groups'][0]['results'][0]['status'],'needs_review')

    def test_ruby_is_proposed_and_changes_invalidate_run(self):
        segment=service.load(self.project)['pages'][0]['segments'][0];service.edit_source(self.project,segment['id'],'日本')
        run=service.prepare(self.project)['data'];self.assertEqual(service.resume_or_prepare(self.project)['data']['id'],run['id'])
        service.edit_ruby(self.project,segment['id'],[{'base':'日本','reading':'にほん'}])
        newer=service.resume_or_prepare(self.project)['data'];self.assertNotEqual(newer['id'],run['id'])
        from manga_ai.translation.grouping import payload_for_group
        self.assertEqual(payload_for_group(newer['groups'][0])['segments'][0]['furigana'][0]['status'],'proposed')
        with self.assertRaises(ValueError):service.edit_ruby(self.project,segment['id'],[{'base':'不存在','reading':'x'}])
        service.edit_source(self.project,segment['id'],'東京')
        self.assertNotIn('ruby',service.load(self.project)['pages'][0]['segments'][0])

    def test_vision_sends_image_and_keeps_disagreement_unverified(self):
        from PIL import Image
        for n in (1,2):
            Image.new('RGB',(10,10),'white').save(self.dir/str(n)/'original.png')
            service.index_page(self.project,self.dir/str(n)/'manifest.json','page'+str(n),n)
        service.save_profile(self.project,{'group_size':1,'vision_mode':'target_crop','auto_accept':True})
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        def provider(profile,system,payload):
            self.assertEqual(len(profile['_vision_images']),1)
            self.assertEqual(payload['image_context'][0]['target_ids'],[group['targets'][0]['id']])
            return json.dumps({'translations':[{'id':group['targets'][0]['id'],'vi':'Chào','flags':[],
                'source_evidence':{'main_text':'別の文字','furigana':[{'base':'文字','reading':'もじ'}]}}]}),{}
        with patch.object(service,'call_provider',side_effect=provider):result=service.run_group(self.project,run['id'],group['id'])['data']
        row=result['results'][0];self.assertIn('ocr_suspect',row['flags']);self.assertEqual(row['status'],'needs_review')
        self.assertEqual(row['source_evidence']['status'],'proposed')
        self.assertNotIn('data:image',self.project.read_text())

    def test_invalid_optional_vision_evidence_keeps_translation_and_flags(self):
        from manga_ai.translation.qa import validate_response
        raw=json.dumps({'translations':[{'id':'x','vi':'Chào','flags':[],
            'source_evidence':{'main_text':'日本','furigana':[{'base':'東京','reading':'とうきょう'}]}}]})
        row=validate_response(raw,[{'id':'x','jp':'日本'}])[0]
        self.assertNotIn('source_evidence',row);self.assertIn('needs_review',row['flags'])
        self.assertEqual(row['_source_evidence_error'],'invalid_visual_evidence')
        raw=json.dumps({'translations':[{'id':'x','vi':'Chào','flags':[], 'source_evidence':{'main_text':'日本'}}]})
        self.assertEqual(validate_response(raw,[{'id':'x','jp':'日本'}])[0]['source_evidence']['furigana'],[])

    def test_gendered_quote_retries_from_source_without_auto_approval(self):
        s=service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project,s['id'],'「愛してる」と言ってくれ')
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        def initial(profile,system,payload):
            return json.dumps({'translations':[{'id':s['id'],'vi':'Nói “Em yêu anh”.','flags':[]}]}),{}
        with patch.object(service,'call_provider',side_effect=initial):
            result=service.run_group(self.project,run['id'],group['id'])['data']
        self.assertIn('ambiguous_reference',result['results'][0]['flags'])
        def retried(profile,system,payload):
            self.assertNotIn('Em yêu anh',json.dumps(payload,ensure_ascii=False))
            return json.dumps({'translations':[{'id':s['id'],'vi':'Nói “Tớ yêu cậu”.','flags':[]}]}),{'usage':{'total_tokens':12}}
        with patch.object(service,'call_provider',side_effect=retried):
            repaired=service.repair_quote_group(self.project,run['id'],group['id'])['data']
        self.assertEqual(repaired['changed'],[s['id']])
        row=service.load(self.project)['runs'][-1]['groups'][0]['results'][0]
        self.assertEqual(row['semantic_translation'],'Nói “Tớ yêu cậu”.')
        self.assertEqual(row['status'],'needs_review');self.assertIn('needs_review',row['flags'])
        self.assertEqual(row['history'][-1]['text'],'Nói “Em yêu anh”.')

    def test_gendered_quote_retry_does_not_accept_partial_pronoun(self):
        s=service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project,s['id'],'「愛してる」と言ってくれ')
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        def fake(text):return json.dumps({'translations':[{'id':s['id'],'vi':text,'flags':[]}]}),{}
        with patch.object(service,'call_provider',return_value=fake('Nói “Em yêu anh”.')):
            service.run_group(self.project,run['id'],group['id'])
        with patch.object(service,'call_provider',return_value=fake('Nói “Yêu anh”.')):
            result=service.repair_quote_group(self.project,run['id'],group['id'])['data']
        self.assertEqual(result['changed'],[])
        row=service.load(self.project)['runs'][-1]['groups'][0]['results'][0]
        self.assertEqual(row['semantic_translation'],'Nói “Em yêu anh”.')

    def test_page_auto_ocr_preserves_manual_source(self):
        from PIL import Image
        path=self.dir/'1/original.png';Image.new('RGB',(10,10),'white').save(path)
        page=service.index_page(self.project,self.dir/'1/manifest.json','page1',1)['data'];sid=page['segments'][0]['id']
        with patch('manga_ai.baberu_ocr.read',return_value='日本'):
            service.auto_ocr_page(self.project,'page1')
        item=service.load(self.project)['pages'][0]['segments'][0];self.assertEqual(item['jp'],'日本');self.assertEqual(item['source_status'],'unreviewed')
        service.edit_source(self.project,sid,'東京',verified=True)
        with patch('manga_ai.baberu_ocr.read') as read:
            service.auto_ocr_page(self.project,'page1');read.assert_not_called()
        self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['jp'],'東京')

    def test_weak_japanese_ocr_without_text_evidence_requires_review(self):
        import numpy as np
        from PIL import Image
        from manga_ai.io import read_json

        manifest_path = self.dir/'1/manifest.json'
        manifest = read_json(manifest_path)
        manifest['lang'] = 'jpn_vert'
        manifest['regions'][0].update(ocr_status='unconfirmed', confidence=0,
                                      outline=[[1, 1], [8, 1], [8, 8], [1, 8]])
        write_json(manifest_path, manifest)
        Image.new('RGB', (10, 10), 'white').save(manifest_path.with_name('original.png'))
        segment = service.index_page(self.project, manifest_path, 'page1', 1)['data']['segments'][0]
        evidence = (np.zeros((10, 10), dtype=np.uint8), [])
        with (patch('manga_ai.baberu_ocr.read', return_value='いや．．．'),
              patch('manga_ai.ocr_refinement.page_evidence', return_value=evidence)):
            receipt = service.auto_ocr_page(self.project, 'page1')['data']
        self.assertEqual(receipt['blocked_for_review'], 1)
        updated = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(updated['raw_ocr'], segment['raw_ocr'])
        self.assertIsNone(updated['jp'])
        self.assertEqual(updated['source_status'], 'blocked_source')
        crop_review = service.ocr_crop(self.project, segment['id'])['data']['ocr_review']
        self.assertEqual(crop_review, {'reason': 'no_text_evidence', 'candidate': 'いや．．．'})
        service.edit_source(self.project, segment['id'], '東京', verified=True)
        updated = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(updated['jp'], '東京')
        self.assertNotIn('ocr_review', updated)

    def test_kana_disagreement_requires_tight_crop_to_agree_with_tesseract(self):
        import numpy as np
        from manga_ai.ocr_refinement import refine

        region = {'box': [0, 0, 100, 100], 'source': 'ピーマンのソテー',
                  'ocr_evidence': {'source': 'tesseract'}}
        crop = np.full((100, 100, 3), 255, dtype=np.uint8)
        mask = np.zeros((100, 100), dtype=np.uint8)
        mask[20:80, 40:50] = 1
        crop[mask > 0] = 0
        evidence = (mask, [{'box': [40, 20, 10, 60]}])
        self.assertEqual(refine('ビーマンのソテー。', region, crop, evidence,
                                lambda _: 'ピーマンのソテー'), ('ピーマンのソテー。', None))
        self.assertEqual(refine('ビーマンのソテー。', region, crop, evidence,
                                lambda _: 'ヒーマンのソテー'), ('ビーマンのソテー。', None))

    def test_tight_crop_merges_corroborated_kanji_and_drops_invented_prefix(self):
        from manga_ai.ocr_refinement import _merge_second_reading

        self.assertEqual(_merge_second_reading('会社名義の貧産だし……', '会社名義の資産だし',
                                               '社名義の資産だし'), '会社名義の資産だし……')
        self.assertEqual(_merge_second_reading('会社名義の資産だし……', '会社名義の貧産だし',
                                               '社名義の資産だし'), '会社名義の資産だし……')
        self.assertEqual(_merge_second_reading('ここにここそれに兄さんは勘当したんだろう！？',
                                               'それに兄さんは勘当したんだろう', 'それに兄さんはしたんだろう'),
                         'それに兄さんは勘当したんだろう！？')

    def test_ambiguous_kanji_requires_specific_context(self):
        from manga_ai.ocr_refinement import resolve_common_glyphs

        self.assertEqual(resolve_common_glyphs('一ロフライとコンブの価煮'), '一口フライとコンブの佃煮')
        self.assertEqual(resolve_common_glyphs('一ロット目、ロンドンの入口'), '一ロット目、ロンドンの入口')

    def test_ocr_restores_omitted_words_only_with_matching_context(self):
        from manga_ai.ocr_refinement import _merge_second_reading

        primary = '問題は体内で分泌されます。'
        alternate = '問題は母親の体内で分泌されます'
        self.assertEqual(_merge_second_reading(primary, alternate, alternate), alternate+'。')
        self.assertEqual(_merge_second_reading(primary, alternate, primary), primary)
        self.assertEqual(_merge_second_reading('かれは８００円を払った。', 'かれは代金を払った', '払った'),
                         'かれは８００円を払った。')

    def test_ocr_keeps_faint_even_ellipsis_but_rejects_art_marks(self):
        import cv2
        import numpy as np
        from manga_ai.ocr_refinement import _faint_ellipsis

        crop = np.full((170, 100, 3), 250, dtype=np.uint8)
        outline = np.full(crop.shape[:2], 255, dtype=np.uint8)
        for y in range(26, 137, 18):
            cv2.circle(crop, (37 + y // 16, y), 2, (175,) * 3, -1)
        self.assertTrue(_faint_ellipsis(crop, outline, '．．．．．．'))
        self.assertFalse(_faint_ellipsis(crop, outline, 'い．．．'))
        cv2.rectangle(crop, (54, 40), (60, 120), (30,) * 3, -1)
        self.assertFalse(_faint_ellipsis(crop, outline, '．．．．．．'))

    def test_wide_line_uses_a_blank_gap_and_rejects_unrelated_second_reading(self):
        import numpy as np
        from manga_ai.ocr_refinement import _read_wide_line

        crop = np.full((28, 140, 3), 255, dtype=np.uint8)
        crop[4:24, 5:65] = 0
        crop[4:24, 75:135] = 0
        ink = crop[:, :, 0] < 180
        original = '２世はの廃棄物処理問題を考える会'
        with patch('manga_ai.baberu_ocr.read', side_effect=['２１世紀の廃棄物処', '理問題を考える会']) as read:
            self.assertEqual(_read_wide_line(original, crop, ink, read), '２１世紀の廃棄物処理問題を考える会')
            self.assertEqual([args[0].shape[1] for args, _ in read.call_args_list], [70, 70])
        with patch('manga_ai.baberu_ocr.read', side_effect=['読めない', '別の文字']) as read:
            self.assertEqual(_read_wide_line(original, crop, ink, read), original)

    def test_dense_vertical_columns_are_read_right_to_left_with_local_corroboration(self):
        import numpy as np
        from manga_ai.ocr_refinement import _read_vertical_columns

        crop = np.full((120, 100, 3), 255, dtype=np.uint8)
        crop[10:100, 15:30] = 5
        crop[15:105, 65:80] = 10
        ink = crop[:, :, 0] < 180
        original = 'これから会社名義の貧産について皆さんにもお知らせします。'
        reference = 'これから会社名義の資産について皆さんにもお知らせします'

        def read(part):
            if part.min() == 10:
                return 'これから会社名義の資産について'
            return '皆さんにもお知らせします'

        self.assertEqual(_read_vertical_columns(original, crop, ink, ink, reference, read), reference+'。')
        self.assertEqual(_read_vertical_columns(original, crop, ink, ink, original, read), original)

    def test_changed_reading_order_invalidates_prepared_group(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0]
        state=service.load(self.project);state['pages'][0]['segments'][0]['order']=9;service.save(self.project,state)
        with patch.object(service,'call_provider') as provider:
            with self.assertRaises(ValueError):service.run_group(self.project,run['id'],group['id'])
            provider.assert_not_called()

    def test_prepared_run_uses_frozen_composed_prompt(self):
        run=service.prepare(self.project)['data'];group=run['groups'][0];seen=[]
        def provider(profile,prompt,payload):
            seen.append(prompt)
            return self.provider(profile,prompt,payload)
        with patch.object(service,'compose',return_value='changed after preparation'), patch.object(service,'call_provider',side_effect=provider):
            service.run_group(self.project,run['id'],group['id'])
        self.assertEqual(seen,[run['compiled_system']])
        self.assertNotEqual(seen[0],'changed after preparation')

    def test_unfinished_legacy_run_without_prompt_snapshot_requires_rebuild(self):
        run=service.prepare(self.project)['data'];state=service.load(self.project)
        del state['runs'][0]['compiled_system'];service.save(self.project,state)
        with patch.object(service,'call_provider') as provider:
            with self.assertRaisesRegex(ValueError,'tạo lượt dịch mới'):
                service.run_group(self.project,run['id'],run['groups'][0]['id'])
            provider.assert_not_called()
