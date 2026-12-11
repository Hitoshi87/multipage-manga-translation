"""Offline retrieval smoke benchmark. All facts and ground truth are synthetic."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from manga_ai.translation.series_memory import Evidence, Fact, Position, Scope, SeriesMemory, Target


FACTS = (
    ('map', 'term', '星図', '', 'tinh đồ', 'bản đồ chứa các chòm sao'),
    ('name', 'alias', 'p1', 'ラーム', 'Lam', 'nhân vật tên Lam'),
    ('address', 'address', 'p1', 'p2', 'anh', ''),
    ('reverse', 'address', 'p2', 'p1', 'em', ''),
    ('spoiler', 'term', '星図', '', 'spoiler', 'dữ kiện biết ở chương sau'),
    ('other_edition', 'term', '星図', '', 'other edition', 'ấn bản khác'),
    ('boat', 'term', '渡し舟', '', 'đò ngang', 'thuyền đưa người qua sông'),
    ('train', 'term', '電車', '', 'tàu điện', 'tàu chạy trên đường ray'),
    ('river', 'term', '急流', '', 'dòng xiết', 'dòng sông chảy rất nhanh'),
    ('market', 'term', '夜市', '', 'chợ đêm', 'chợ mở cửa vào ban đêm'),
)


def benchmark(cache):
    target_position = Position(3, 2, 1)
    past = Position(2, 1, 2)
    targets = [
        Target('t1', target_position, '001', '星図とラーム', 'p1', 'p2'),
        Target('t2', target_position, '001', 'こんにちは', 'p2', 'p1'),
        Target('t3', target_position, '001', 'こんにちは'),
    ]
    expected = {'map', 'name', 'address', 'reverse'}
    candidates = dict((row[0], row) for row in FACTS)
    with TemporaryDirectory() as scratch, SeriesMemory(Path(scratch) / 'memory.db', create=True) as memory:
        references = {}
        for fact_id, kind, subject, object_id, value, _ in FACTS:
            edition = 'alternate' if fact_id == 'other_edition' else 'ja'
            known = Position(3, 2, 2) if fact_id == 'spoiler' else past
            evidence = Evidence('e-' + fact_id, 'fixture', edition, known, '002', 'rev', 'order', fact_id)
            references[evidence.source_ref] = evidence.source_revision

            def change(operation):
                return dict(actor='synthetic-test', operation_id=operation + fact_id,
                            expected_revision=memory.revision)
            memory.add_evidence(evidence, **change('create'))
            memory.propose(Fact(fact_id, evidence.id, kind, subject, object_id, value,
                                known, past), **change('propose'))
            memory.decide(fact_id, 'approved', **change('approve'))

        def measure(ids):
            return {'expected': sorted(ids & expected), 'missed': sorted(expected - ids),
                    'unexpected': sorted(ids - expected)}

        exact_without_causality = {row['id'] for row in memory.db.execute('SELECT * FROM facts')
                                   if any(target.matches(row) for target in targets)}
        started = perf_counter()
        snapshot = memory.retrieve(Scope('fixture', 'ja', 'order'), targets, references)
        exact_ms = (perf_counter() - started) * 1000
        exact = {fact['id'] for fact in snapshot['facts']}
        results = {
            'baseline_without_series_memory': measure(set()),
            'exact_without_causality_negative_control': measure(exact_without_causality),
            'causal_exact': {**measure(exact), 'elapsed_ms': round(exact_ms, 3)},
        }
        # Use FTS5 only after checking causal/edition/revision eligibility.
        safe = [row['id'] for row in memory.candidate_terms(Scope('fixture', 'ja', 'order'),
                                                         targets[0], references)]
        results['ranker_eligible_terms'] = sorted(safe)
        descriptions = [(identifier, candidates[identifier][-1]) for identifier in safe]
        queries = ['bản đồ chứa các chòm sao', 'tàu qua sông', 'nơi mua bán về khuya']
        correct = ['map', 'boat', 'market']
        try:
            memory.db.execute("CREATE VIRTUAL TABLE benchmark_fts USING fts5(id UNINDEXED, description)")
            memory.db.executemany('INSERT INTO benchmark_fts VALUES (?,?)', descriptions)
            matches = [memory.db.execute(
                'SELECT id FROM benchmark_fts WHERE benchmark_fts MATCH ? ORDER BY rank LIMIT 1',
                ('"' + query + '"',),
            ).fetchone() for query in queries]
            results['fts_phrase_top1'] = [match[0] if match else None for match in matches]
        except sqlite3.OperationalError as exc:
            if 'no such module: fts5' not in str(exc):
                raise
            results['fts_phrase_top1'] = 'FTS5 unavailable'

        if cache:
            import onnxruntime
            from manga_ai import alignment_assist
            onnxruntime.disable_telemetry_events()
            alignment_assist.ROOT = cache.resolve()
            started = perf_counter()
            alignment_assist.runtime()
            load_ms = (perf_counter() - started) * 1000
            started = perf_counter()
            vectors = alignment_assist.encode(queries + [description for _, description in descriptions])
            scores = vectors[:len(queries)] @ vectors[len(queries):].T
            guessed = [descriptions[int(index)][0] for index in scores.argmax(axis=1)]
            results['e5_top1'] = {'result': guessed, 'reference': correct,
                                 'top1_scores': [round(float(x), 4) for x in scores.max(axis=1)],
                                 'model_load_and_checksum_ms': round(load_ms, 3),
                                 'encoding_ms': round((perf_counter() - started) * 1000, 3),
                                 'backend': alignment_assist.runtime()[1].get_providers(),
                                 'onnxruntime': onnxruntime.__version__}
        return results


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--e5-cache', type=Path, help='Use existing E5 tokenizer and ONNX weights read-only')
    args = parser.parse_args()
    print(json.dumps(benchmark(args.e5_cache), ensure_ascii=False, indent=2))
