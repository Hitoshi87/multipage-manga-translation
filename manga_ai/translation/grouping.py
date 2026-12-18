"""Bounded translation groups; input limits are characters, not model tokens."""
import json
import re
import unicodedata
import uuid

from .evidence import classify_ocr_diff, is_sentinel, valid_visual_ocr


def snapshot(segment, version, *, page=None):
    result={'id':segment['id'], 'jp':segment['jp'], 'source_revision':segment['source_revision'],
            'segment_version':version(segment), 'source_status':segment.get('source_status','unreviewed'),
            'source_provenance':segment.get('source_provenance'), 'ocr_evidence':segment.get('ocr_evidence'), 'page_id':segment['page_id'],
            'panel_id':segment.get('panel_id'), 'panel_status':segment.get('panel_status','unknown')}
    if segment.get('box') is not None:
        result['box'] = list(segment['box'])
    if segment.get('ruby'):result['ruby']=segment['ruby']
    visual = valid_visual_ocr(segment, page=page)
    if visual:result['visual_ocr']=visual
    raw=segment.get('raw_ocr')
    if (segment.get('source_status') not in ('verified', 'user_corrected')
            and not is_sentinel(raw) and raw.strip()!=segment['jp'].strip()):
        result['ocr_alternative']={'text':raw, 'status':'unverified',
                                   'origin':(segment.get('ocr_evidence') or {}).get('origin','unknown')}
    return result


def payload_for_group(group):
    def semantic(t):
        result={'id':t['id'], 'jp':t['jp'], 'source_status':t.get('source_status','unreviewed'),
                'page_id':t.get('page_id')}
        if t.get('panel_id') is not None or t.get('panel_status', 'unknown') != 'unknown':
            result['panel_id'] = t.get('panel_id')
            result['panel_status'] = t.get('panel_status', 'unknown')
        if t.get('ruby'):result['furigana']=t['ruby']
        visual = valid_visual_ocr(t)
        if visual and visual.get('main_text'):
            clean_visual = {'main_text': visual['main_text']}
            if visual.get('furigana'):
                clean_visual['furigana'] = visual['furigana']
            if visual.get('uncertain'):
                clean_visual['uncertain'] = True
            elif classify_ocr_diff(t.get('jp') or '', visual['main_text']) == 'substantive':
                clean_visual['ocr_hint'] = 'prefer_visual_transcription'
            result['independent_visual_transcription'] = clean_visual
        alt = t.get('ocr_alternative')
        if (isinstance(alt, dict) and not is_sentinel(alt.get('text'))
                and t.get('source_status') not in ('verified', 'user_corrected')):
            result['ocr_alternative']=alt
        return result
    result={'task':{'source_language':'ja','target_language':'vi','target_ids':[t['id'] for t in group['targets']]},
            'context_only':[semantic(t) for t in group['context']],
            'segments':[{**semantic(t),'speaker':{'status':'unknown'},'addressee':{'status':'unknown'}} for t in group['targets']]}
    if group.get('quote_links'):result['quote_links']=group['quote_links']
    return result


def reading_order(state):
    sources = {s['id']: s for page in sorted(state['pages'], key=lambda p: p['ordinal']) for s in page['segments']}
    return sources, {sid: position for position, sid in enumerate(sources)}


def completed_before(run, group, positions):
    """Exclude any batch that had access to targets or context at or beyond the cutoff."""
    targets = group.get('targets', [])
    if not targets or any(t['id'] not in positions for t in targets):
        return []
    cutoff = min(positions[t['id']] for t in targets)
    past = []
    for previous in run.get('groups', []):
        if previous.get('status') != 'completed' or previous['id'] == group['id'] or not previous.get('targets'):
            continue
        inputs = previous['targets'] + previous.get('context', [])
        if all(positions.get(t['id'], cutoff) < cutoff for t in inputs):
            past.append(previous)
    return sorted(past, key=lambda g: min(positions[t['id']] for t in g['targets']))


def prior_readings(state, run, group):
    """Collect furigana readings from earlier groups in reading order that match kanji in this group."""
    if not run or not group:
        return []
    group_text = '\n'.join(
        str(t.get('jp') or '') + '\n' + str((t.get('visual_ocr') or {}).get('main_text') or '')
        for t in group.get('targets', []) + group.get('context', [])
    )
    if not group_text.strip():
        return []
    seen = {}
    from .service import same_source
    sources, positions = reading_order(state)
    for prev in completed_before(run, group, positions):
        snapshots = {t['id']: t for t in prev['targets']}
        for t in prev.get('targets', []):
            ruby = t.get('ruby') or []
            visual = (t.get('visual_ocr') or {}).get('furigana') or []
            if not ruby and not visual:
                continue
            if not same_source(t, sources.get(t['id'])):
                continue
            for entry in ruby:
                base, reading = entry.get('base'), entry.get('reading')
                if base and reading and base in group_text:
                    seen[(base, reading)] = {'base': base, 'reading': reading, 'status': entry.get('status', 'proposed'), 'source_id': t.get('id')}
            for entry in visual:
                base, reading = entry.get('base'), entry.get('reading')
                if base and reading and base in group_text and (base, reading) not in seen:
                    seen[(base, reading)] = {'base': base, 'reading': reading, 'status': 'proposed', 'source_id': t.get('id')}
        for r in (prev.get('results') or []):
            readings = (r.get('source_evidence') or {}).get('furigana') or []
            if not readings or r['id'] not in snapshots:
                continue
            source = sources.get(r['id'])
            if not same_source(snapshots[r['id']], source) or not same_source(r, source):
                continue
            for entry in readings:
                base, reading = entry.get('base'), entry.get('reading')
                if base and reading and base in group_text and (base, reading) not in seen:
                    seen[(base, reading)] = {'base': base, 'reading': reading, 'status': 'proposed', 'source_id': r.get('id')}
    return list(seen.values())[:24]


def input_chars(system, group):
    return len(system)+len(json.dumps(payload_for_group(group),ensure_ascii=False))


def _quote_links(ready):
    """Suggest local source-quote dependencies; never treat them as canon."""
    def clean(s):return ''.join(c for c in unicodedata.normalize('NFKC',s) if c.isalnum())
    normalized=[clean(s['jp']) for s in ready];links=[]
    for end,item in enumerate(ready):
        for raw in re.findall(r'「([^」]{1,40})」',item['jp']):
            quote=clean(raw)
            if not 3<=len(quote)<=16:continue
            for start in range(end-1,max(-1,end-17),-1):
                prev=ready[start];a=prev.get('page_ordinal');b=item.get('page_ordinal')
                near=(a is not None and b is not None and 0<=b-a<=1) or prev['page_id']==item['page_id']
                if near and quote in normalized[start]:
                    links.append((start,end,quote));break
    return links


_TIME_CUT = re.compile(r'^(?:翌朝|翌日|その翌日|数日後|一週間後|そのころ|その頃|一方)(?:[、。….\s]|$)')
_OPEN_END = re.compile(r'(?:けれど|けど|ので|から|のに|って|それで|そして|つまり|[、…]|\.{2,})$')


def scene_window(group, current, positions, approved=()):
    """Rank only frozen source snapshots. Panels are local to a page, never identities."""
    first = group['targets'][0]
    cutoff = min(positions[t['id']] for t in group['targets'])
    context = sorted((t for t in group['context'] if positions.get(t['id'], cutoff) < cutoff),
                     key=lambda t: positions[t['id']])
    quoted = {link['source_id'] for link in group.get('unresolved_quote_links', [])
              if any(t['id'] == link['quote_id'] for t in group['targets'])}
    def panel(t):
        if t.get('panel_id') and t.get('panel_status') in ('confirmed', 'verified', 'predicted'):
            return t['page_id'], t['panel_id']

    def page(t):
        return current[t['id']].get('page_ordinal')

    decisions = []
    following = first
    stopped = False
    for distance, t in enumerate(reversed(context), 1):
        jp = unicodedata.normalize('NFKC', t['jp']).strip()
        adjacent = positions[t['id']] + 1 == positions[following['id']]
        if (page(t) is not None and page(following) is not None and page(following) - page(t) > 1
                or following.get('source_status') == 'verified' and _TIME_CUT.match(following['jp'].strip())):
            stopped = True
        if t['id'] in quoted:
            rank, reason = 6, 'quote'
        elif stopped:
            rank, reason = 0, 'scene_break'
        elif adjacent and '?' in jp and (following is first or decisions[-1]['rank']):
            rank, reason = 5, 'question'
            if following is not first and decisions[-1]['rank'] < 5:
                decisions[-1].update(rank=5, reason='reply')
        elif distance == 1 and adjacent:
            rank, reason = 5, 'continuation' if _OPEN_END.search(jp) else 'adjacent'
        elif t['id'] in approved:
            rank, reason = 4, 'approved'
        elif panel(t) and panel(t) == panel(first):
            rank, reason = 4, 'same_panel'
        elif distance <= 3 and adjacent and _OPEN_END.search(jp):
            rank, reason = 4, 'continuation'
        elif distance <= 3 or t['page_id'] == first['page_id'] and not (panel(t) and panel(first)):
            rank, reason = 2, 'recent'
        else:
            rank, reason = 0, 'older'
        decisions.append(dict(id=t['id'], page=t.get('page_id'), region=current[t['id']].get('region_id'),
                              rank=rank, reason=reason))
        following = t
    decisions.reverse()
    return [t for t, row in zip(context, decisions) if row['rank']], decisions


def build_groups(ready, *, version, system, group_size, context_segments, max_input_chars, max_pages=None, prior_context=(), pages_by_id=None):
    def snap(item):
        page = pages_by_id.get(item.get('page_id')) if pages_by_id else None
        return snapshot(item, version, page=page)
    links=_quote_links(ready)
    cross_links=[]
    if prior_context:
        combined=list(prior_context)+ready
        for a,b,_ in _quote_links(combined):
            if a<len(prior_context)<=b:
                cross_links.append((combined[a]['id'],combined[b]['id']))
    groups=[];offset=0
    while offset < len(ready):
        before=(list(prior_context)+ready[max(0,offset-context_segments):offset])[-context_segments:] if context_segments else []
        context=[snap(s) for s in before]
        targets=[];chosen=None
        end=min(len(ready),offset+group_size)
        # Keep a local quoted phrase and its source together if the bounded
        # window allows; long links remain unresolved rather than unbounded.
        for start,finish,_ in links:
            if offset<=start<end<=finish and finish-offset<group_size+12:end=finish+1
        # Avoid splitting mid-panel or mid-sentence when a small lookahead fits.
        if group_size >= 4:
            max_end = min(len(ready), offset + group_size + 3)
            while offset < end < max_end:
                prev_item, next_item = ready[end - 1], ready[end]
                same_panel = (prev_item.get('panel_id') and prev_item.get('panel_id') == next_item.get('panel_id')
                              and prev_item.get('page_id') == next_item.get('page_id')
                              and prev_item.get('panel_status') in ('confirmed', 'verified', 'predicted'))
                open_end = bool(_OPEN_END.search(unicodedata.normalize('NFKC', prev_item.get('jp') or '').strip()))
                if same_panel or open_end:
                    end += 1
                else:
                    break
        for item in ready[offset:end]:
            if max_pages and len({s['page_id'] for s in targets}|{item['page_id']})>max_pages:break
            trial=targets+[snap(item)];remaining=context[:]
            while remaining and input_chars(system,{'targets':trial,'context':remaining})>max_input_chars:
                remaining.pop(0)
            length=input_chars(system,{'targets':trial,'context':remaining})
            if length>max_input_chars:
                if not targets:raise ValueError('Một segment hoặc prompt vượt giới hạn đầu vào; tăng giới hạn hoặc sửa nguồn')
                break
            targets=trial
            chosen={'id':'group_'+uuid.uuid4().hex,'status':'pending','targets':targets[:],
                    'context':remaining,'omitted_context_count':len(before)-len(remaining),
                    'input_chars':length,'results':[],'attempts':[]}
        target_end=offset+len(targets)
        selected=[{'source_id':ready[a]['id'],'quote_id':ready[b]['id'],'source_quote':text,'status':'inferred'}
                  for a,b,text in links if offset<=a<b<target_end]
        unresolved=[{'source_id':ready[a]['id'],'quote_id':ready[b]['id']}
                    for a,b,_ in links if (offset<=a<target_end)!=(offset<=b<target_end)]
        new_ids={item['id'] for item in ready[offset:target_end]}
        unresolved.extend({'source_id':a,'quote_id':b} for a,b in cross_links if b in new_ids)
        for source_id,quote_id in cross_links:
            if quote_id not in new_ids or any(t['id']==source_id for t in chosen['context']):
                continue
            original=next((s for s in prior_context if s['id']==source_id),None)
            if original is None:
                continue
            candidate=[snap(original)]+chosen['context']
            trial={**chosen,'context':candidate}
            if input_chars(system,trial)<=max_input_chars:
                chosen['context']=candidate
                chosen['input_chars']=input_chars(system,trial)
        if selected:
            trial={**chosen,'quote_links':selected}
            if input_chars(system,trial)<=max_input_chars:chosen['quote_links']=selected;chosen['input_chars']=input_chars(system,trial)
            else:unresolved.extend({'source_id':x['source_id'],'quote_id':x['quote_id']} for x in selected)
        if unresolved:chosen['unresolved_quote_links']=unresolved
        groups.append(chosen);offset+=len(targets)
    return groups
