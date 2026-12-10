"""Offline pre-scan reconciliation for candidate scene and speaker metadata."""

from dataclasses import dataclass

from ..held_out import is_held_out, protected_pages
from .series_memory import Position, Scope


@dataclass(frozen=True)
class Observation:
    id: str
    scope: Scope
    position: Position
    page_id: str
    source_revision: str
    kind: str
    value: str
    status: str
    evidence_until: Position
    subjects: tuple[str, ...] = ()
    additional_evidence: tuple[tuple[Position, str, str], ...] = ()

    def __post_init__(self):
        allowed = {'scene_start', 'character', 'speaker', 'addressee', 'scene_summary',
                   'chapter_summary', 'relationship', 'event'}
        if (self.kind not in allowed or self.status not in {'candidate', 'confirmed'}
                or self.evidence_until < self.position
                or not all(isinstance(value, str) and value.strip()
                           for value in (self.id, self.page_id, self.source_revision, self.value))):
            raise ValueError('Invalid pre-scan observation')
        for position, page_id, revision in self.additional_evidence:
            if (not isinstance(position, Position)
                    or not all(isinstance(value, str) and value.strip() for value in (page_id, revision))):
                raise ValueError('Invalid secondary pre-scan evidence')
        positions = [self.position, *(item[0] for item in self.additional_evidence)]
        if min(positions) != self.position or max(positions) != self.evidence_until:
            raise ValueError('Pre-scan evidence does not cover its declared interval')
        if self.kind in {'speaker', 'addressee'} and not self.subjects:
            raise ValueError('Speaker and addressee observations require a region ID')


def reconcile(scope, observations, targets, revisions):
    """Separate causal prior facts and local structural hints from editor-only data.

    A chapter-wide summary must identify the latest page used to derive it. A
    local attribution is eligible only when human-confirmed and sourced solely
    from the target page (not from an adjacent future page).
    """
    if not targets:
        raise ValueError('A pre-scan view requires at least one target')
    earliest = min(targets.values())
    frozen = protected_pages()
    prior = []
    new = []
    future = []
    candidates = []
    attributions = {}
    scene = {}
    seen = set()
    for observation in sorted(observations, key=lambda row: (row.position, row.id)):
        if observation.id in seen:
            raise ValueError('Duplicate pre-scan observation')
        seen.add(observation.id)
        evidence = [(observation.position, observation.page_id, observation.source_revision),
                    *observation.additional_evidence]
        if observation.scope != scope or any(
            page_id not in revisions or revisions[page_id] != revision or is_held_out(frozen, position.volume, page_id)
            for position, page_id, revision in evidence
        ):
            continue
        if observation.status == 'candidate':
            candidates.append(observation)
            continue
        if observation.evidence_until < earliest:
            prior.append(observation)
            if observation.kind == 'scene_start':
                scene[(observation.position.volume, observation.position.chapter)] = observation.id
            continue
        touches_target = observation.position in targets.values()
        if observation.evidence_until != observation.position or not touches_target:
            future.append(observation)
            continue
        new.append(observation)
        if observation.kind in {'speaker', 'addressee'}:
            for region in observation.subjects:
                if targets.get(region) == observation.position:
                    attributions.setdefault((region, observation.kind), set()).add(observation.value)
    # Return only explicit, unambiguous role observations as local context.
    roles = {}
    for (region, field), values in attributions.items():
        roles.setdefault(region, {})[field] = next(iter(values)) if len(values) == 1 else None
    chapter = (earliest.volume, earliest.chapter)
    return {'context': {'prior': prior, 'roles': roles, 'prior_scene_id': scene.get(chapter)},
            'editor_only': {'new': new, 'future': future, 'candidates': candidates}}
