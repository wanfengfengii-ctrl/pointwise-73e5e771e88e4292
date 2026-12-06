"""双端校对（教师台 / 练习台）共享的领域模型与参数规范化。

校对题次绑定一个已经发行的固定题版（``attempts.edition_id``），教师台与练习台
各用各的原库保存本端草答修订。确认是唯一的定卷动作：它必须带上核对过的两端
修订，选定其中一端的当前草答作为正式答卷，并按题次绑定的原题版判定对错。
"""

from dataclasses import dataclass
import json


TEACHER_END = 'teacher'
PRACTICE_END = 'practice'

# 校对会话 / 确认单状态
OPEN = 'open'
CONFIRMED = 'confirmed'

# 确认台账状态
PENDING = 'pending'
COMMITTED = 'committed'
CONFLICT = 'conflict'

LOAD_KIND = 'qingting-review-load'

# 各类别名 -> 规范端名。隐藏操作者可能从任意一端发起，字段命名也可能沿用旧词。
_END_ALIASES = {
    'teacher': TEACHER_END,
    'teachers': TEACHER_END,
    'teacher_end': TEACHER_END,
    'teacher-end': TEACHER_END,
    'teacher_desk': TEACHER_END,
    'teacher-desk': TEACHER_END,
    'desk_teacher': TEACHER_END,
    '教师': TEACHER_END,
    '教师台': TEACHER_END,
    '老师': TEACHER_END,
    't': TEACHER_END,
    'practice': PRACTICE_END,
    'practices': PRACTICE_END,
    'practice_end': PRACTICE_END,
    'practice-end': PRACTICE_END,
    'practice_desk': PRACTICE_END,
    'practice-desk': PRACTICE_END,
    'desk_practice': PRACTICE_END,
    'learner': PRACTICE_END,
    'learners': PRACTICE_END,
    'student': PRACTICE_END,
    '练习': PRACTICE_END,
    '练习台': PRACTICE_END,
    '学员': PRACTICE_END,
    'desk-a': PRACTICE_END,
    'p': PRACTICE_END,
}


@dataclass(frozen=True)
class HttpResult:
    """操作可以显式指定 HTTP 状态（结局未明时使用 202）。"""

    status: int
    document: dict


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def as_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f'invalid_{field}')
    return value


def normalize_end(value, desk_id=None):
    if value is None:
        raise ValueError('missing_selected_end')
    if isinstance(value, int):
        # 容许用 1/2 表示教师/练习端。
        if value == 1:
            return TEACHER_END
        if value == 2:
            return PRACTICE_END
        raise ValueError('invalid_selected_end')
    if not isinstance(value, str) or not value.strip():
        raise ValueError('invalid_selected_end')
    key = value.strip().lower().replace(' ', '_')
    mapped = _END_ALIASES.get(key) or _END_ALIASES.get(value.strip())
    if mapped is None and desk_id and value.strip() == desk_id:
        return PRACTICE_END
    if mapped is None:
        raise ValueError('invalid_selected_end')
    return mapped


def _first(mapping, names):
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return None


def normalize_confirm_params(params, desk_id=None):
    """把各种字段写法归一成确认参数；严格要求两端修订与所选端。"""
    if not isinstance(params, dict):
        raise ValueError('object_required')
    attempt_id = _first(params, ('attempt_id', 'attempt'))
    request_id = _first(params, ('request_id', 'confirm_id', 'confirmation_id', 'number'))
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ValueError('invalid_identifier:attempt_id')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError('invalid_identifier:request_id')

    teacher_revision = _first(params, ('teacher_revision', 'teacher_rev',
                                       'rev_teacher', 'teacher_version',
                                       'teacher_base_revision'))
    practice_revision = _first(params, ('practice_revision', 'practice_rev',
                                        'rev_practice', 'practice_version',
                                        'practice_base_revision'))
    revisions = _first(params, ('revisions', 'revs', 'revision_map'))
    if isinstance(revisions, dict):
        teacher_revision = teacher_revision if teacher_revision is not None else _first(
            revisions, ('teacher', 'teacher_end', 'teacher_desk'))
        practice_revision = practice_revision if practice_revision is not None else _first(
            revisions, ('practice', 'practice_end', 'practice_desk'))
    teacher_doc = _first(params, ('teacher', 'teacher_draft', 'teacher_side'))
    if isinstance(teacher_doc, dict) and teacher_revision is None:
        teacher_revision = _first(teacher_doc, ('revision', 'rev', 'version'))
    practice_doc = _first(params, ('practice', 'practice_draft', 'practice_side',
                                   'learner_draft'))
    if isinstance(practice_doc, dict) and practice_revision is None:
        practice_revision = _first(practice_doc, ('revision', 'rev', 'version'))

    if teacher_revision is None or practice_revision is None:
        raise ValueError('both_end_revisions_required')
    teacher_revision = as_int(teacher_revision, 'teacher_revision')
    practice_revision = as_int(practice_revision, 'practice_revision')
    if teacher_revision < 0 or practice_revision < 0:
        raise ValueError('invalid_revision')

    selected = _first(params, ('selected_end', 'selected_side', 'selected',
                               'chosen_end', 'chosen_side', 'chosen',
                               'choose_end', 'pick_end', 'select_end', 'side',
                               'source_end', 'source', 'end',
                               'selected_desk', 'chosen_desk'))
    selected_end = normalize_end(selected, desk_id or params.get('desk_id'))
    return {
        'attempt_id': attempt_id.strip(),
        'request_id': request_id.strip(),
        'teacher_revision': teacher_revision,
        'practice_revision': practice_revision,
        'selected_end': selected_end,
    }


def normalize_draft_save(params):
    """归一本端草答存稿参数：答案 + 本端当前修订（CAS 基线）。"""
    if not isinstance(params, dict):
        raise ValueError('object_required')
    attempt_id = _first(params, ('attempt_id', 'attempt'))
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ValueError('invalid_identifier:attempt_id')
    answer_id = _first(params, ('answer_id', 'answer', 'draft_answer',
                                'draft', 'scratch_answer', 'work_answer',
                                'candidate', 'choice', 'value', 'ans'))
    if not isinstance(answer_id, str) or not answer_id.strip():
        raise ValueError('invalid_answer_id')
    revision = _first(params, ('revision', 'rev', 'version', 'base_revision',
                               'current_revision', 'expected_revision', 'base'))
    if revision is None:
        raise ValueError('revision_required')
    revision = as_int(revision, 'revision')
    if revision < 0:
        raise ValueError('invalid_revision')
    review_id = _first(params, ('review_id', 'check_id', 'session_id'))
    if review_id is not None and not isinstance(review_id, str):
        raise ValueError('invalid_identifier:review_id')
    return {
        'attempt_id': attempt_id.strip(),
        'answer_id': answer_id.strip(),
        'revision': revision,
        'review_id': review_id.strip() if isinstance(review_id, str) and review_id.strip() else None,
    }


def build_load_package(*, attempt, edition, review_id, desk_id):
    """构造不含判分的固定题版装载件。

    题版内容（答案序列与各提示的固定候选）完整转交，但刻意不带 ``correct``
    判定字段，练习台在确认前无从获得判分结论。
    """
    return {
        'kind': LOAD_KIND,
        'schema': 1,
        'attempt_id': attempt.attempt_id,
        'review_id': review_id,
        'learner_id': attempt.learner_id,
        'edition_id': edition.edition_id,
        'desk_id': desk_id,
        'edition': {
            'edition_id': edition.edition_id,
            'draft_id': edition.draft_id,
            'title': edition.title,
            'answers': list(edition.answers),
            'hints': {name: {'text': hint['text'], 'candidates': list(hint['candidates'])}
                      for name, hint in edition.hints.items()},
        },
    }


def build_receipt(*, session, params, edition, chosen_answer, correct):
    """首执：写明两端修订、所选端，以及按原题版判定的答案。"""
    return {
        'kind': 'qingting-review-confirmation',
        'attempt_id': session['attempt_id'],
        'review_id': session['review_id'],
        'request_id': params['request_id'],
        'edition_id': session['edition_id'],
        'desk_id': session['desk_id'],
        'selected_end': params['selected_end'],
        'teacher_revision': session['teacher_revision'],
        'practice_revision': params['practice_revision'],
        'teacher': {
            'revision': session['teacher_revision'],
            'answer_id': session['teacher_answer'],
        },
        'practice': {
            'revision': params['practice_revision'],
            'answer_id': None,  # 由调用方填入核对到的练习台当前草答
        },
        'answer_id': chosen_answer,
        'formal_answer': chosen_answer,
        'correct': bool(correct),
        'graded_by_edition': edition.edition_id,
        'status': CONFIRMED,
    }
