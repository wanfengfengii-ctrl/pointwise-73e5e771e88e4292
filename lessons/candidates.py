from dataclasses import dataclass


@dataclass(frozen=True)
class CandidateResult:
    candidates: list[str]
    count: int


def ordered_candidates(order, candidates):
    retained = set(candidates)
    return [answer for answer in dict.fromkeys(order) if answer in retained]


def intersect_candidates(order, groups=()):
    remaining = set(order)
    for group in groups:
        remaining.intersection_update(group)
    candidates = ordered_candidates(order, remaining)
    return CandidateResult(candidates, len(candidates))
