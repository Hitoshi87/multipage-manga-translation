"""Offline RC review packs. Writes only into an explicitly selected development pack."""

import argparse
from base64 import b64encode
import csv
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import os
import re
import sqlite3
import uuid

from manga_ai.held_out import is_held_out, page_key, protected_pages
from manga_ai.reference_alignment import ReferenceItem, propose_alignment
from manga_ai.translation.evidence import revision
from manga_ai.translation.series_context import source_reference
from manga_ai.translation.series_memory import Evidence, Fact, Position, Scope, SeriesMemory, Target


def write_file(path, content):
    with path.open('x', encoding='utf-8') as stream:
        stream.write(content)


def write_json(path, data):
    write_file(path, json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def below(root, name):
    root = root.resolve()
    path = Path(name)
    if (path.is_absolute() or '..' in path.parts or any(part.casefold() == 'key.json' for part in path.parts)
            or '\\' in name or ':' in name):
        raise ValueError('Only safe pack-relative paths are accepted')
    path = (root / path).resolve()
    if not path.is_relative_to(root) or any(part.casefold() == 'key.json' for part in path.parts):
        raise ValueError('Path leaves the development pack')
    return path


def manifest(root):
    with below(root, 'development.json').open(encoding='utf-8') as stream:
        pack = json.load(stream)
    if pack.get('schema') != 1 or pack.get('split') != 'development' or not pack.get('permission'):
        raise ValueError('An explicit development pack and rights record are required')
    policy = protected_pages()
    for source in pack['sources'].values():
        position = Position(*source['position'])
        if is_held_out(policy, position.volume, source['source_page']):
            raise ValueError('Held-out page in development pack')
        if not source['source_page'] or Path(source['source_page']).name != source['source_page']:
            raise ValueError('Invalid source page name')
        if revision(source['text']) != source['revision']:
            raise ValueError('OCR revision does not match the registered source')
        source['locator'] = source_reference(source['project'], source['page_id'], source['segment_id'],
                                             source['ordinal'], position, source['source_page'])
        image = below(root, source['image'])
        if (image.suffix.lower() not in {'.png', '.jpg', '.jpeg'} or image.stat().st_size > 20_000_000
                or sha256(image.read_bytes()).hexdigest() != source['image_sha256']):
            raise ValueError('Image checksum does not match the development source')
    ids = [case['id'] for case in pack['cases']]
    if len(set(ids)) != len(ids) or any(pack['sources'][case['source']]['edition'] != pack['edition']
                                       for case in pack['cases']):
        raise ValueError('Duplicate or wrong-edition development target')
    return pack


def initialize(root, pack):
    final = below(root, 'memory.db')
    # Build out of sight, exposing the new store only once every proposal validates.
    temporary = root / f'.memory-{uuid.uuid4().hex}.sqlite3'
    try:
        with SeriesMemory(temporary, create=True) as memory:
            def change(operation):
                return {'operation_id': operation, 'actor': 'manifest-import', 'expected_revision': memory.revision}
            for ident, source in pack['sources'].items():
                if source['edition'] != pack['edition']:
                    continue
                evidence = Evidence(ident, pack['series'], source['edition'], Position(*source['position']),
                                    source['source_page'], source['revision'], pack['order_revision'],
                                    source['locator'])
                memory.add_evidence(evidence, **change('source-' + ident))
            for row in pack['proposals']:
                fact = Fact(row['id'], row['evidence'], row['kind'], row['subject'], row.get('object', ''),
                            row['value'], Position(*row['known_at']), Position(*row['valid_from']),
                            Position(*row['valid_until']) if row.get('valid_until') else None)
                memory.propose(fact, **change('proposal-' + fact.id))
        os.link(temporary, final)
    finally:
        temporary.unlink(missing_ok=True)


def memory_view(memory, pack):
    with memory.transaction():
        revision_id = memory.revision
        rows = list(memory.db.execute("""SELECT f.*, e.source_ref, e.source_revision, e.page_id,
                e.position, e.active, e.series, e.edition, e.order_revision
            FROM facts f JOIN evidence e ON f.evidence_id=e.id ORDER BY f.known_from, f.id"""))
    for row in rows:
        source = pack['sources'].get(row['evidence_id'])
        if (not source or source['locator'] != row['source_ref'] or source['revision'] != row['source_revision']
                or row['position'] != Position(*source['position']).key() or row['page_id'] != source['source_page']
                or row['series'] != pack['series'] or row['edition'] != pack['edition']
                or row['order_revision'] != pack['order_revision']):
            raise ValueError('Memory evidence no longer matches the review pack')
    return revision_id, rows


def safe_html(title, body):
    return (f'<!doctype html><html lang="vi"><meta charset=utf-8><meta name=viewport content="width=device-width">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'">'
            '<style>body{font:17px system-ui;max-width:900px;margin:2rem auto;padding:0 1rem;color:#242528}'
            'section{border-top:1px solid #cbcdd1;padding:1rem 0}img{max-width:100%;max-height:26rem}'
            'code{overflow-wrap:anywhere}.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:1rem}</style>'
            f'<title>{escape(title)}</title><h1>{escape(title)}</h1>{body}</html>')


def picture(root, source):
    image = below(root, source['image'])
    content = image.read_bytes()
    if sha256(content).hexdigest() != source['image_sha256']:
        raise ValueError('Development image changed during review preparation')
    mime = 'png' if image.suffix.lower() == '.png' else 'jpeg'
    data = b64encode(content).decode('ascii')
    return (f'<img src="data:image/{mime};base64,{data}" alt="Trang nguồn">'
            f'<p>{escape(source["text"])} · {escape(source["region_id"])} · '
            f'{escape(source["edition"])} · {escape(source["source_page"])}</p>'
            f'<code>OCR {escape(source["revision"])}</code>')


def render_memory(root, pack, output):
    with SeriesMemory(below(root, 'memory.db')) as memory:
        rev, rows = memory_view(memory, pack)
    cards = [f'<p>Revision <code>{escape(rev)}</code></p>']
    for row in rows:
        source = pack['sources'][row['evidence_id']]
        role = f"{row['subject']} → {row['object']}" if row['object'] else row['subject']
        cards.append(f"<section><h2>{escape(row['id'])} · {escape(row['status'])}</h2>"
                     f"<p>{escape(row['kind'])} · {escape(role)} · <strong>{escape(row['value'])}</strong></p>"
                     f"<p>Biết từ <code>{escape(row['known_from'])}</code>. Hiệu lực "
                     f"<code>{escape(row['valid_from'])} → {escape(row['valid_until'] or 'chưa chốt')}</code></p>"
                     f"<p>Source ref <code>{escape(row['source_ref'])}</code></p>{picture(root, source)}</section>")
    write_file(output, safe_html('Duyệt Series Memory', ''.join(cards)))


def act(root, pack, args):
    with SeriesMemory(below(root, 'memory.db')) as memory:
        _, rows = memory_view(memory, pack)
        row = next((row for row in rows if row['id'] == args.fact), None)
        if row is None:
            raise ValueError('Unknown fact ID')
        payload = (args.action, args.fact, args.editor, args.revision, args.value,
                   args.known_at, args.valid_from, args.valid_until)
        op_id = sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
        operation = {'operation_id': op_id, 'actor': args.editor, 'expected_revision': args.revision}
        if args.action == 'edit':
            def position(value):
                return Position(*(int(part) for part in value.split(':')))
            until = row['valid_until'] if args.valid_until is None else args.valid_until
            return memory.revise_proposal(args.fact, row['value'] if args.value is None else args.value,
                                          position(args.known_at or row['known_from']),
                                          position(args.valid_from or row['valid_from']),
                                          position(until) if until and until != 'none' else None, **operation)
        if any(item is not None for item in (args.value, args.known_at, args.valid_from, args.valid_until)):
            raise ValueError('Edit fields require an explicit edit action')
        statuses = {'accept': 'approved', 'reject': 'rejected', 'revoke': 'revoked'}
        return memory.decide(args.fact, statuses[args.action], **operation)


def benchmark(root, pack, output):
    references = {source['locator']: {'revision': source['revision'],
                  'position': Position(*source['position']).key(), 'page_id': page_key(source['source_page'])}
                  for source in pack['sources'].values() if source['edition'] == pack['edition']}
    scope = Scope(pack['series'], pack['edition'], pack['order_revision'])
    rows = []
    with SeriesMemory(below(root, 'memory.db')) as memory:
        rev, _ = memory_view(memory, pack)
        for case in pack['cases']:
            source = pack['sources'][case['source']]
            params = (case['id'], Position(*source['position']), source['source_page'], source['text'])
            lexical = memory.retrieve(scope, [Target(*params)], references)
            causal = memory.retrieve(scope, [Target(*params, case.get('speaker') or '',
                                                            case.get('addressee') or '')], references)
            if lexical['revision'] != rev or causal['revision'] != rev:
                raise ValueError('Memory changed during benchmark preparation')
            rows.append({'id': case['id'], 'stratum': case['stratum'],
                         'source_revision': source['revision'], 'memory_revision': rev,
                         'contexts': {'A': [], 'B': lexical['facts'], 'C': causal['facts'], 'D': None}})
    write_json(output, {'status': 'AWAITING_ELIGIBLE_RESPONSES_AND_EDITOR', 'cases': rows,
                        'D': 'MODEL_REQUIRED', 'token_measurement': 'provider tokenizer or actual prompt_tokens required'})
    with output.with_suffix('.csv').open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('case_id', 'arm', 'source_revision', 'response_sha256', 'editor',
                         'name_errors', 'term_errors', 'address_errors', 'omissions', 'hallucinations',
                         'semantic_1_to_5', 'naturalness_1_to_5', 'future_leakage', 'prompt_tokens',
                         'context_tokens', 'active_correction_seconds'))
        for row in rows:
            for arm in row['contexts']:
                writer.writerow((row['id'], arm, row['source_revision'], *([''] * 13)))



def reference(root, pack, output):
    sources = pack['sources']
    left = []
    right = []
    edition = pack['reference_edition']
    parents = pack['reference_parent_pairs']
    for ident, row in sources.items():
        if not row.get('reference_parent'):
            continue
        item = ReferenceItem(ident, pack['series'], row['edition'], 'region', row['reference_parent'],
                             row['position'][0], row['source_page'], row['ordinal'], row['revision'], row['text'])
        if row['edition'] == pack['edition']:
            left.append(item)
        elif row['edition'] == edition:
            right.append(item)
    if max(len(left), len(right)) > 250:
        raise ValueError('Use a smaller chapter-level review pack')
    result = propose_alignment(left, right, series=pack['series'], target_edition=pack['edition'],
                               reference_edition=edition, level='region', parent_pairs=parents)
    cards = []
    for pair in result['pairs']:
        conflict = pair['target_id'] in result['needs_split_merge_review']
        summary = f"{pair['target_id']} ↔ {pair['reference_id']} · {pair['score']:.3f}"
        left_source, right_source = sources[pair['target_id']], sources[pair['reference_id']]
        cards.append(f'<section><h2>{escape(summary)}</h2><p>Ứng viên'
                     + (' · đối soát split/merge' if conflict else '') + '</p>'
                     + f'<div class="pair">{picture(root, left_source)}{picture(root, right_source)}</div></section>')
    for category, title in (('unmatched_targets', 'Trang nguồn chưa ghép'),
                            ('unmatched_references', 'Trang tham chiếu chưa ghép')):
        for ident in result[category]:
            cards.append(f'<section><h2>{title} · {escape(ident)}</h2>{picture(root, sources[ident])}</section>')
    write_json(output.with_suffix('.json'), result)
    write_file(output, safe_html('Hàng chờ đối chiếu P8', ''.join(cards)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pack', type=Path)
    subparsers = parser.add_subparsers(dest='command', required=True)
    subparsers.add_parser('init')
    for name in ('memory', 'reference', 'benchmark'):
        subparsers.add_parser(name).add_argument('output', help='New basename inside the pack')
    action = subparsers.add_parser('decide')
    action.add_argument('action', choices=('accept', 'edit', 'reject', 'revoke'))
    action.add_argument('fact')
    action.add_argument('--editor', required=True)
    action.add_argument('--revision', required=True, help='Revision displayed in the review page')
    action.add_argument('--value')
    action.add_argument('--known-at', help='volume:chapter:page')
    action.add_argument('--valid-from', help='volume:chapter:page')
    action.add_argument('--valid-until', help='volume:chapter:page or none')
    args = parser.parse_args(argv)
    try:
        root = args.pack.resolve(strict=True)
        pack = manifest(root)
        if args.command == 'init':
            initialize(root, pack)
        elif args.command == 'decide':
            print(act(root, pack, args))
        else:
            suffix = 'json' if args.command == 'benchmark' else 'html'
            if not re.fullmatch(r'[A-Za-z0-9_-]+\.' + suffix, args.output):
                raise ValueError('Use a new output basename with .' + suffix)
            output = below(root, args.output)
            runners = {'memory': render_memory, 'benchmark': benchmark, 'reference': reference}
            runners[args.command](root, pack, output)
    except (OSError, KeyError, TypeError, ValueError, sqlite3.Error) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
