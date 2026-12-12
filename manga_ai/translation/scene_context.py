"""Offline pre-scan reconciliation for candidate scene and speaker metadata."""

from dataclasses import dataclass
import re

from ..held_out import is_held_out, protected_pages
from .series_memory import Position, Scope
from .story_retrieval import contains, normalized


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


_LABEL = re.compile(r'^([^:、。！？\n]{1,22}):\s*(.+)$', re.DOTALL)
_VOCATIVE = re.compile(r'^([^、。！？,:\n]{1,22})[、,]')
_HONORIFICS = ('ちゃん', 'くん', 'さま', 'さん', '先生', '君', '様')


def direct_address(text, aliases):
    """Only explicit calls, never a bare name, reported speech or topic marker."""
    line = re.sub(r'\s+', '', normalized(text))
    if any(c in line for c in '「」『』“”'):
        return None
    matches = set()
    for spelling, ids in aliases.items():
        name = normalized(spelling)
        if not name:
            continue
        for title in _HONORIFICS:
            cue = name + title
            if (re.fullmatch(r'(?:あの|おい|ねえ|すいません|すみません|いいか)?' + re.escape(cue)
                             + r'(?:[っッ、,!?.…]*|俺.*|私.*|大丈夫.*|いらっしゃい.*)', line)
                    or re.search(r'(?:だね|だよ|ですよ|ですか|ますよ|だろ|[、,!?])' + re.escape(cue)
                                 + r'[っッ!?.…]*$', line)):
                matches.update(ids)
    return next(iter(matches)) if len(matches) == 1 else None


def character_candidates(text, aliases):
    """Collect mentions and explicit labels. Names in dialogue alone do not assign roles."""
    names = {}
    for spelling, identities in aliases.items():
        names.setdefault(normalized(spelling), set()).update(identities)

    def candidate(label, reason):
        if not label:
            return None
        label = label.strip()
        identities = names.get(label)
        if identities is None:
            identities = set().union(*(names.get(label[:-len(suffix)], set()) for suffix in _HONORIFICS
                                       if label.endswith(suffix)))
        return {'label': label, 'id': next(iter(identities)) if len(identities) == 1 else None,
                'reason': reason, 'status': 'candidate' if len(identities) == 1 else 'unknown'}

    line = normalized(text)
    labelled = _LABEL.match(line)
    dialogue = labelled[2] if labelled else line
    addressed = _VOCATIVE.match(dialogue)
    label = addressed[1].strip() if addressed else ''
    vocative = label if label in names or label.endswith(_HONORIFICS) else None
    def mentioned(name):
        if len(name) == 1 and not name.isascii():
            return bool(re.search(re.escape(name) + r'(?:さん|くん|君|様|先生|の|を|が|は|、)', dialogue))
        return contains(dialogue, name)

    return {'speaker': candidate(labelled[1], 'speaker_label') if labelled else None,
            'addressee': candidate(vocative, 'leading_vocative'),
            'mentions': [{'spelling': name, 'ids': sorted(names[name])}
                         for name in sorted(names) if mentioned(name)][:8]}
