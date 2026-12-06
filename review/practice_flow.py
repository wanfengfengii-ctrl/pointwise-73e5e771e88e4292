"""练习台双端校对业务编排：装载件接收、离线草答存稿、状态、条件冻结、
以及从练习台发起首次确认时向教师台的幂等转发。
"""

from review.model import (
    CONFIRMED,
    LOAD_KIND,
    OPEN,
    PENDING,
    COMMITTED,
    HttpResult,
    normalize_confirm_params,
    normalize_draft_save,
)
from review.practice_store import (
    find_desk,
    get_outbox,
    get_outbox_response,
    insert_outbox,
    require_desk,
    store_load,
    update_draft,
    update_outbox,
    freeze_with_receipt,
)


def _extract_packet(load=None, package=None, ticket=None, extra=None):
    for candidate in (load, package, ticket):
        if isinstance(candidate, dict):
            return candidate
    extra = extra or {}
    if isinstance(extra, dict) and extra.get('attempt_id') and (
            'edition' in extra or extra.get('kind') == LOAD_KIND):
        return extra
    raise ValueError('review_load_required')


def _validate_packet(packet, desk_id):
    if not isinstance(packet, dict):
        raise ValueError('invalid_review_load')
    if packet.get('kind') not in (LOAD_KIND, None):
        raise ValueError('invalid_review_load_kind')
    required = ('attempt_id', 'edition_id', 'desk_id', 'edition')
    for name in required:
        if not isinstance(packet.get(name), str) or not packet[name].strip():
            if name == 'edition' and isinstance(packet.get(name), dict):
                continue
            raise ValueError(f'invalid_review_load:{name}')
    edition = packet['edition']
    if not isinstance(edition, dict):
        raise ValueError('invalid_review_load:edition')
    answers = edition.get('answers')
    if (not isinstance(answers, list) or not answers
            or any(not isinstance(a, str) or not a.strip() for a in answers)
            or len(set(answers)) != len(answers)):
        raise ValueError('invalid_review_load:answers')
    hints = edition.get('hints')
    if not isinstance(hints, dict) or not hints:
        raise ValueError('invalid_review_load:hints')
    if packet['desk_id'] != desk_id:
        # 与既有 /load 同一冲突语义：装载件属于另一台练习台。
        raise FileExistsError('review_load_for_another_desk')
    packet = dict(packet)
    packet.setdefault('review_id', f"review-{packet['attempt_id']}")
    if not isinstance(packet['review_id'], str) or not packet['review_id'].strip():
        raise ValueError('invalid_review_load:review_id')
    return packet


def load_review(db, desk_id, load=None, package=None, ticket=None, extra=None):
    packet = _validate_packet(_extract_packet(load, package, ticket, extra), desk_id)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_desk(db, packet['attempt_id'])
        if existing is None:
            store_load(db, packet)
        elif existing['load'] != packet:
            raise FileExistsError('review_load_changed')
        desk = require_desk(db, packet['attempt_id'])
    return {'status': 'loaded', 'loaded': True,
            'attempt_id': packet['attempt_id'], 'review_id': packet['review_id'],
            'desk_id': packet['desk_id'], 'edition_id': packet['edition_id'],
            'state': desk['state'], 'revision': desk['revision'],
            'answer_id': desk['answer_id'], 'editable': desk['state'] == OPEN}


def practice_review_status(db, attempt_id):
    desk = require_desk(db, attempt_id)
    return _desk_document(desk)


def _desk_document(desk):
    return {
        'status': desk['state'],
        'state': desk['state'],
        'attempt_id': desk['attempt_id'],
        'review_id': desk['review_id'],
        'desk_id': desk['desk_id'],
        'edition_id': desk['edition_id'],
        'revision': desk['revision'],
        'answer_id': desk['answer_id'],
        'practice_revision': desk['revision'],
        'practice_answer': desk['answer_id'],
        'practice': {'revision': desk['revision'], 'answer_id': desk['answer_id']},
        'request_id': desk['request_id'],
        'receipt': desk['receipt'],
        'editable': desk['state'] == OPEN,
    }


def save_practice_draft(db, raw_params):
    params = normalize_draft_save(raw_params)
    attempt_id = params['attempt_id']
    with db:
        db.execute('BEGIN IMMEDIATE')
        desk = require_desk(db, attempt_id)
        if desk['state'] == CONFIRMED:
            raise FileExistsError('review_drafts_closed')
        answers = desk['load']['edition']['answers']
        if params['answer_id'] not in answers:
            raise ValueError('answer_outside_edition')
        if params['revision'] != desk['revision']:
            raise FileExistsError('review_revision_conflict')
        new_revision = desk['revision'] + 1
        update_draft(db, attempt_id, params['answer_id'], new_revision)
    return {'status': 'saved', 'end': 'practice', 'attempt_id': attempt_id,
            'review_id': desk['review_id'], 'answer_id': params['answer_id'],
            'revision': new_revision, 'practice_revision': new_revision,
            'practice': {'revision': new_revision, 'answer_id': params['answer_id']}}


def attest_review(db, payload):
    """教师台确认时的对端条件冻结：凭两端修订一致才成立，且按请求号幂等。"""
    if not isinstance(payload, dict):
        raise ValueError('invalid_attest')
    attempt_id = payload.get('attempt_id')
    request_id = payload.get('request_id')
    receipt = payload.get('receipt')
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ValueError('invalid_identifier:attempt_id')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError('invalid_identifier:request_id')
    if not isinstance(receipt, dict) or receipt.get('request_id') != request_id \
            or receipt.get('attempt_id') != attempt_id:
        raise ValueError('invalid_confirmation_receipt')
    practice_side = receipt.get('practice')
    if not isinstance(practice_side, dict) or not isinstance(
            practice_side.get('revision'), int):
        raise ValueError('receipt_missing_practice_revision')
    with db:
        db.execute('BEGIN IMMEDIATE')
        desk = require_desk(db, attempt_id)
        if desk['state'] == CONFIRMED:
            if desk['request_id'] == request_id and desk['receipt'] == receipt:
                return {'status': CONFIRMED, 'replayed': True, 'receipt': receipt}
            raise FileExistsError('review_already_confirmed')
        if (practice_side['revision'] != desk['revision']
                or practice_side.get('answer_id') != desk['answer_id']
                or receipt.get('edition_id') != desk['edition_id']
                or receipt.get('desk_id') != desk['desk_id']):
            raise FileExistsError('review_revision_conflict')
        freeze_with_receipt(db, attempt_id, request_id, receipt)
    return {'status': CONFIRMED, 'replayed': False, 'receipt': receipt}


def practice_confirm(db, teacher_client, payload):
    """确认从练习台发起：本机先做参数规范化与台账，再经 HTTP 转交教师台。

    教师台是定卷与正式答卷的登记处；转发结局不明时本机台账记 pending 并
    返回 202，同号同参重投继续转发（教师台侧也按号幂等）。
    """
    params = normalize_confirm_params(payload)
    attempt_id, request_id = params['attempt_id'], params['request_id']
    record = get_outbox(db, attempt_id, request_id)
    if record is None:
        with db:
            db.execute('BEGIN IMMEDIATE')
            insert_outbox(db, attempt_id, request_id, params)
        record = get_outbox(db, attempt_id, request_id)
    if record['state'] == COMMITTED and record['response'] is not None:
        return HttpResult(200, record['response'])

    if teacher_client is None:
        document = {'status': PENDING, 'request_id': request_id,
                    'reason': 'teacher_channel_unavailable'}
        with db:
            db.execute('BEGIN IMMEDIATE')
            update_outbox(db, attempt_id, request_id, PENDING, document)
        return HttpResult(202, document)

    outcome = teacher_client.confirm(payload)
    if outcome is None:
        document = {'status': PENDING, 'request_id': request_id,
                    'reason': 'teacher_unreachable'}
        with db:
            db.execute('BEGIN IMMEDIATE')
            update_outbox(db, attempt_id, request_id, PENDING, document)
        return HttpResult(202, document)

    http_status, document = outcome
    if http_status == 200 and isinstance(document, dict) \
            and document.get('status') == CONFIRMED:
        with db:
            db.execute('BEGIN IMMEDIATE')
            update_outbox(db, attempt_id, request_id, COMMITTED, document)
        return HttpResult(200, document)
    if http_status == 202:
        with db:
            db.execute('BEGIN IMMEDIATE')
            update_outbox(db, attempt_id, request_id, PENDING, document)
        return HttpResult(202, document)
    # 409/422/404 等明确终局：原样回传，台账保留最近应答供查询。
    with db:
        db.execute('BEGIN IMMEDIATE')
        update_outbox(db, attempt_id, request_id, 'conflict', document)
    return HttpResult(http_status if isinstance(http_status, int) else 502,
                      document if isinstance(document, dict) else
                      {'status': 'error', 'error': 'bad_teacher_response'})


def practice_confirmation_lookup(db, attempt_id, request_id):
    response = get_outbox_response(db, attempt_id, request_id)
    if response is None:
        raise KeyError('confirmation_not_found')
    return response
