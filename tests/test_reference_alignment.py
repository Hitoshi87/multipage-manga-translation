import unittest

from manga_ai.held_out import protected_pages
from manga_ai.reference_alignment import ReferenceItem, propose_alignment


def item(identifier, edition, text='', *, parent=None, ordinal=1, page='001', volume=1):
    return ReferenceItem(identifier, 'fixture', edition, 'region', parent or f'{edition}-page',
                         volume, page, ordinal, f'rev-{identifier}', text)


class ReferenceAlignmentTest(unittest.TestCase):
    def propose(self, targets, references, **options):
        return propose_alignment(targets, references, series='fixture', target_edition='ja',
                                 reference_edition='licensed-fixture', level='region',
                                 parent_pairs={'ja-page': 'licensed-fixture-page'}, **options)

    def test_global_assignment_leaves_unmatched_and_records_both_revisions(self):
        targets = [item('A', 'ja'), item('B', 'ja'), item('C', 'ja')]
        references = [item('X', 'licensed-fixture'), item('Y', 'licensed-fixture'),
                      item('Z', 'licensed-fixture', parent='unmatched-page')]
        result = self.propose(targets, references,
                              similarity={('A', 'X'): .99, ('B', 'X'): .95, ('A', 'Y'): .94,
                                          ('C', 'Z'): 1.0})
        self.assertEqual([(row['target_id'], row['reference_id']) for row in result['pairs']],
                         [('A', 'Y'), ('B', 'X')])
        self.assertEqual(result['unmatched_targets'], ['C'])
        self.assertEqual(result['unmatched_references'], ['Z'])
        self.assertTrue(all(row['status'] == 'candidate' for row in result['pairs']))
        self.assertEqual(result['pairs'][0]['reference_revision'], 'rev-Y')

    def test_repeated_ocr_flags_review_and_same_id_is_not_enough(self):
        targets = [item('A', 'ja', '地図を見よう'), item('B', 'ja', '料理')]
        references = [item('X', 'licensed-fixture', '地図を見よう'),
                      item('Y', 'licensed-fixture', '地図を見よう'),
                      item('B', 'licensed-fixture', '危険')]
        result = self.propose(targets, references)
        self.assertEqual(result['unmatched_targets'], ['B'])
        self.assertEqual(result['needs_split_merge_review'], ['A'])
        self.assertTrue(result['pairs'][0]['ambiguous'])

    def test_wrong_edition_duplicate_and_held_out_fail_closed(self):
        target = item('A', 'ja', '地図')
        with self.assertRaisesRegex(ValueError, 'edition mismatch'):
            self.propose([target], [item('R', 'other', '地図')])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.propose([target, target], [])
        volume, pages = next(iter(protected_pages().items()))
        with self.assertRaisesRegex(ValueError, 'Held-out'):
            self.propose([item('A', 'ja', page=sorted(pages)[0], volume=int(volume))], [])
