"""P8 offline proposals. No Project JSON or Series Memory changes."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import math
import unicodedata

from .held_out import is_held_out, protected_pages


LEVELS = ('volume', 'chapter', 'page', 'region', 'dialogue')


@dataclass(frozen=True)
class ReferenceItem:
    id: str
    series: str
    edition: str
    level: str
    parent_id: str
    volume: int
    page: str
    ordinal: int
    revision: str
    source_text: str = ''
    image_fingerprint: str = ''

    def __post_init__(self):
        if (self.level not in LEVELS or any(not isinstance(value, str) or not value.strip()
                                           for value in (self.id, self.series, self.edition, self.revision))
                or type(self.ordinal) is not int or self.ordinal < 0
                or type(self.volume) is not int or self.volume < 0):
            raise ValueError('Invalid reference alignment item')
        if self.level in ('page', 'region', 'dialogue') and not self.page:
            raise ValueError('Page identity is required for reference alignment')
        if self.level != 'volume' and not self.parent_id:
            raise ValueError('Parent identity is required for reference alignment')


def _normalize(text):
    return ''.join(character for character in unicodedata.normalize('NFKC', text).casefold()
                   if character.isalnum())


def _index(items, series, edition, level):
    result = {}
    for item in items:
        if (item.series, item.edition, item.level) != (series, edition, level):
            raise ValueError('Reference scope or edition mismatch')
        if item.id in result:
            raise ValueError('Duplicate reference item identity')
        result[item.id] = item
    return result


def _score(target, reference, similarity):
    exact_id = target.id == reference.id
    image = bool(target.image_fingerprint and target.image_fingerprint == reference.image_fingerprint)
    left, right = _normalize(target.source_text), _normalize(reference.source_text)
    text = SequenceMatcher(None, left, right, autojunk=False).ratio() if left and right else 0
    semantic = 0.0 if similarity is None else float(similarity.get((target.id, reference.id), 0))
    if not math.isfinite(semantic) or not -1 <= semantic <= 1:
        raise ValueError('Invalid semantic similarity')
    # Ordinal and region IDs alone do not establish identity across editions.
    if not image and text < .72 and semantic < .85:
        return None
    order = 1 / (1 + abs(target.ordinal - reference.ordinal))
    score = min(1.0, max(float(image), text, semantic) * .89 + .07 * exact_id + .04 * order)
    return score, [label for label, present in (('id', exact_id), ('fingerprint', image),
                                                ('ocr', text >= .72), ('embedding', semantic >= .85)) if present]


def propose_alignment(targets, references, *, series, target_edition, reference_edition,
                      level, parent_pairs=None, similarity=None, minimum=.68, ambiguity=.025):
    """Find one-to-one candidates within confirmed parent pairs, with a null match per row."""
    if level not in LEVELS or not 0 < minimum < 1 or not 0 <= ambiguity < 1:
        raise ValueError('Invalid reference alignment configuration')
    if level != 'volume' and not parent_pairs:
        raise ValueError('Confirmed parent pairs are required for child alignment')
    if parent_pairs and len(set(parent_pairs.values())) != len(parent_pairs):
        raise ValueError('Duplicate reference parent')
    target_index = _index(targets, series, target_edition, level)
    reference_index = _index(references, series, reference_edition, level)
    frozen = protected_pages()
    if any(row.page and is_held_out(frozen, row.volume, row.page)
           for row in (*target_index.values(), *reference_index.values())):
        raise ValueError('Held-out pages cannot enter reference alignment')

    left = sorted(target_index.values(), key=lambda row: (row.ordinal, row.id))
    right = sorted(reference_index.values(), key=lambda row: (row.ordinal, row.id))
    if not left or not right:
        return {'pairs': [], 'unmatched_targets': [row.id for row in left],
                'unmatched_references': [row.id for row in right], 'needs_split_merge_review': []}
    from scipy.optimize import linear_sum_assignment
    import numpy as np

    candidates = {}
    target_options = [[] for _ in left]
    reference_options = [[] for _ in right]
    costs = np.full((len(left), len(right) + len(left)), 1.0)
    costs[:, len(right):] = 0.0
    for row, target in enumerate(left):
        for col, reference in enumerate(right):
            if level != 'volume' and parent_pairs.get(target.parent_id) != reference.parent_id:
                continue
            evidence = _score(target, reference, similarity)
            if evidence is None or evidence[0] <= minimum:
                continue
            costs[row, col] = minimum - evidence[0]
            candidates[row, col] = evidence
            target_options[row].append((col, evidence[0]))
            reference_options[col].append((row, evidence[0]))

    rows, cols = linear_sum_assignment(costs)
    pairs = []
    unmatched_targets = []
    used = set()
    needs_review = []
    for row, col in zip(rows, cols):
        target = left[row]
        if (row, col) not in candidates:
            unmatched_targets.append(target.id)
            if target_options[row]:
                needs_review.append(target.id)
            continue
        reference = right[col]
        score, evidence = candidates[row, col]
        ambiguous = (any(other != col and abs(score - option) <= ambiguity for other, option in target_options[row])
                     or any(other != row and abs(score - option) <= ambiguity for other, option in reference_options[col]))
        if ambiguous:
            needs_review.append(target.id)
        used.add(reference.id)
        pairs.append({'target_id': target.id, 'target_revision': target.revision,
                      'reference_id': reference.id, 'reference_revision': reference.revision,
                      'score': round(score, 6), 'evidence': evidence,
                      'status': 'candidate', 'ambiguous': ambiguous})
    return {'pairs': pairs, 'unmatched_targets': unmatched_targets,
            'unmatched_references': [row.id for row in right if row.id not in used],
            'needs_split_merge_review': needs_review}
