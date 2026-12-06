from dataclasses import dataclass

from lessons.candidates import intersect_candidates


class PublicationError(ValueError):
    pass


@dataclass(frozen=True)
class PublicationProof:
    answers: list[str]
    hints: dict
    counts: dict[str, int]


def check_publication(draft):
    answers = draft.answers
    if not answers or any(not isinstance(answer, str) or not answer.strip() for answer in answers):
        raise PublicationError('invalid_answers')
    if len(set(answers)) != len(answers) or draft.correct not in answers:
        raise PublicationError('invalid_correct_or_duplicate_answer')
    if not draft.hints:
        raise PublicationError('missing_hints')
    hints = {}
    counts = {}
    for name, hint in draft.hints.items():
        if not name.strip() or not isinstance(hint, dict) or set(hint) != {'text', 'candidates'}:
            raise PublicationError(f'invalid_hint:{name}')
        text, candidates = hint['text'], hint['candidates']
        if not isinstance(text, str) or not text.strip():
            raise PublicationError(f'invalid_hint_text:{name}')
        if not isinstance(candidates, list) or not candidates:
            raise PublicationError(f'empty_candidates:{name}')
        if any(not isinstance(candidate, str) or candidate not in answers for candidate in candidates):
            raise PublicationError(f'unknown_candidate:{name}')
        if draft.correct not in candidates:
            raise PublicationError(f'missing_correct_candidate:{name}')
        result = intersect_candidates(answers, [candidates])
        hints[name] = {'text': text, 'candidates': result.candidates}
        counts[name] = result.count
    return PublicationProof(list(answers), hints, counts)
