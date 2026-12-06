"""教师台双端校对业务编排：开办、本端存稿、状态查询、首次确认定卷。

确认是一个带请求号的幂等操作：

* 同号同参重投（失答续办 / 重开复领）返回同一份首执或继续未明流程；
* 任一端在确认前先存了新修订（哪怕答案改回同一个），携带旧修订的确认
  一律 409 ``review_revision_conflict``；
* 与练习台核对 / 条件冻结的 HTTP 结局不明时，落 pending 台账并返回 202，
  查询（/lookup、/review/status）不发起任何 HTTP、不推进状态；
* 确认提交成功的同一事务内写入正式答卷（按题次原题版判分）并把会话
  置为 confirmed，此后两端都不得再存新稿。
"""

from review.model import (
    COMMITTED,
    CONFLICT,
    CONFIRMED,
    OPEN,
    PENDING,
    TEACHER_END,
    HttpResult,
    build_load_package,
    build_receipt,
    canonical_json,
    normalize_confirm_params,
)
from review.peer import PeerHttpError
from review.teacher_store import (
    find_session,
    get_confirmation,
    get_session,
    insert_confirmation,
    insert_session,
    mark_confirmation_committed,
    mark_confirmation_conflict,
    save_confirmation_response,
    set_handoff,
    update_teacher_draft,
    mark_session_confirmed,
)
from learners.answers import get_answer
from learners.attempts import get_attempt
from lessons.catalog import get_edition
from teacher.status import reserve_number


CONFLICT_DOC = lambda error: {'status': 'conflict', 'error': error}


def _peer_conflict(exc):
    """把对端明确的错误应答映射成本端既有错误体系。"""
    document = exc.document if isinstance(exc.document, dict) else {}
    error = document.get('error') or 'peer_review_failed'
    if exc.status == 404:
        raise KeyError(error) from exc
    if exc.status == 422:
        raise ValueError(error) from exc
    raise FileExistsError(error) from exc


def _pending_result(attempt_id, request_id, reason, extra=None):
    document = {'status': PENDING, 'request_id': request_id, 'reason': reason}
    if extra:
        document.update(extra)
    return HttpResult(202, document)


def open_review(db, peer, attempt_id, desk_id, extra=None):
    extra = extra or {}
    desk_id = desk_id or extra.get('desk_id') or extra.get('desk')
    review_id = extra.get('review_id') or f'review-{attempt_id}'
    seed_answer = extra.get('teacher_answer') or extra.get('answer_id') or extra.get(
        'draft_answer')
    if not isinstance(desk_id, str) or not desk_id.strip():
        raise ValueError('desk_id_required')
    desk_id = desk_id.strip()
    if peer is None or getattr(peer, 'desk_id', None) != desk_id:
        # 与 /issue 同一登记规则：只向本教师台注册的指定练习台转交。
        raise ValueError('unregistered_desk')

    with db:
        db.execute('BEGIN IMMEDIATE')
        attempt = get_attempt(db, attempt_id)
        existing = find_session(db, attempt_id)
        if existing is not None:
            if existing['desk_id'] != desk_id:
                raise FileExistsError('review_desk_changed')
            session = existing
        else:
            if get_answer(db, attempt_id) is not None:
                raise FileExistsError('attempt_already_answered')
            edition = get_edition(db, attempt.edition_id)
            package = build_load_package(attempt=attempt, edition=edition,
                                         review_id=review_id, desk_id=desk_id)
            seed_revision = 0
            if seed_answer is not None:
                if not isinstance(seed_answer, str) or not seed_answer.strip():
                    raise ValueError('invalid_answer_id')
                if seed_answer.strip() not in edition.answers:
                    raise ValueError('answer_outside_edition')
                seed_answer = seed_answer.strip()
                seed_revision = 1
            insert_session(db, attempt_id=attempt_id, review_id=review_id,
                           desk_id=desk_id, edition_id=edition.edition_id,
                           load=package, teacher_answer=seed_answer,
                           teacher_revision=seed_revision)
            session = get_session(db, attempt_id)

    if session['state'] == CONFIRMED:
        return {'status': 'opened', 'attempt_id': attempt_id,
                'review_id': session['review_id'], 'handoff': session['handoff'],
                'state': CONFIRMED, 'review': _session_document(session)}

    package = session['load']
    try:
        loaded = peer.review_load(package)
    except PeerHttpError as exc:
        _peer_conflict(exc)
    if loaded is None:
        # 转交结局未明（断联 / 应答丢失）：会话已在原库成立，装载件可凭
        # 返回文档手工复领或同参重开续办。
        document = {'status': 'opened', 'attempt_id': attempt_id,
                    'review_id': session['review_id'], 'handoff': 'pending',
                    'reason': 'practice_load_unknown', 'load': package,
                    'ticket': package, 'package': package}
        return HttpResult(202, document)

    if not isinstance(loaded, dict) or loaded.get('status') != 'loaded':
        return HttpResult(202, {'status': 'opened', 'attempt_id': attempt_id,
                                'review_id': session['review_id'],
                                'handoff': 'pending',
                                'reason': 'practice_load_unexpected',
                                'load': package, 'ticket': package})
    with db:
        db.execute('BEGIN IMMEDIATE')
        set_handoff(db, attempt_id, 'loaded')
    session = get_session(db, attempt_id)
    return {'status': 'opened', 'attempt_id': attempt_id,
            'review_id': session['review_id'], 'handoff': 'loaded',
            'state': OPEN, 'review': _session_document(session),
            'load': package, 'ticket': package, 'package': package,
            'loaded_options': loaded.get('options')}


def _session_document(session):
    return {
        'status': session['state'],
        'state': session['state'],
        'attempt_id': session['attempt_id'],
        'review_id': session['review_id'],
        'desk_id': session['desk_id'],
        'edition_id': session['edition_id'],
        'handoff': session['handoff'],
        'revision': session['teacher_revision'],
        'answer_id': session['teacher_answer'],
        'teacher_revision': session['teacher_revision'],
        'teacher_answer': session['teacher_answer'],
        'teacher': {'revision': session['teacher_revision'],
                    'answer_id': session['teacher_answer']},
        'confirmed_request_id': session['confirmed_request_id'],
        'receipt': session['receipt'],
    }


def teacher_review_status(db, attempt_id):
    session = get_session(db, attempt_id)
    return _session_document(session)


def save_teacher_draft(db, params):
    attempt_id = params['attempt_id']
    with db:
        db.execute('BEGIN IMMEDIATE')
        session = get_session(db, attempt_id)
        if session['state'] == CONFIRMED:
            raise FileExistsError('review_drafts_closed')
        edition = get_edition(db, session['edition_id'])
        if params['answer_id'] not in edition.answers:
            raise ValueError('answer_outside_edition')
        if params['revision'] != session['teacher_revision']:
            raise FileExistsError('review_revision_conflict')
        new_revision = session['teacher_revision'] + 1
        update_teacher_draft(db, attempt_id, params['answer_id'], new_revision)
    return {'status': 'saved', 'end': 'teacher', 'attempt_id': attempt_id,
            'review_id': session['review_id'], 'answer_id': params['answer_id'],
            'revision': new_revision,
            'teacher_revision': new_revision,
            'teacher': {'revision': new_revision, 'answer_id': params['answer_id']}}


def _store_pending_ledger(db, params):
    record = get_confirmation(db, params['attempt_id'], params['request_id'])
    if record is None:
        with db:
            db.execute('BEGIN IMMEDIATE')
            reserve_number(db, params['attempt_id'], params['request_id'],
                            'review-confirm')
            insert_confirmation(db, params['attempt_id'], params['request_id'],
                                params)
        return None
    return record


def _committed_response(session):
    receipt = session['receipt']
    return {'status': CONFIRMED, 'state': CONFIRMED, 'finalized': True,
            'attempt_id': session['attempt_id'],
            'request_id': session['confirmed_request_id'], 'receipt': receipt}


def confirm_review(db, peer, payload):
    params = normalize_confirm_params(
        payload, desk_id=payload.get('desk_id') if isinstance(payload, dict) else None)
    attempt_id = params['attempt_id']
    request_id = params['request_id']
    params_text = canonical_json(params)

    session = get_session(db, attempt_id)
    ledger = get_confirmation(db, attempt_id, request_id)
    if ledger is not None and ledger['params_text'] != params_text:
        raise FileExistsError('confirm_arguments_changed')

    if session['state'] == CONFIRMED:
        if session['confirmed_request_id'] == request_id:
            # 同号同参复领首执；台账里的已提交应答优先原样返回。
            if ledger is not None and ledger['state'] == COMMITTED \
                    and ledger['response'] is not None:
                return ledger['response']
            return _committed_response(session)
        raise FileExistsError('review_already_confirmed')

    if ledger is not None:
        if ledger['state'] == COMMITTED:
            return ledger['response']
        if ledger['state'] == CONFLICT:
            error = ledger['error'] or 'review_revision_conflict'
            raise FileExistsError(error)
        # pending：同号同参续办，继续走核对与提交。
    else:
        _store_pending_ledger(db, params)

    # 本端修订必须就是确认所凭的当前修订。
    if session['teacher_revision'] != params['teacher_revision']:
        doc = CONFLICT_DOC('review_revision_conflict')
        with db:
            db.execute('BEGIN IMMEDIATE')
            mark_confirmation_conflict(db, attempt_id, request_id,
                                       'review_revision_conflict', doc)
        raise FileExistsError('review_revision_conflict')
    if not session['teacher_answer']:
        raise ValueError('teacher_draft_missing')

    # 核对练习台当前修订（只读查询，不推进任何状态）。
    try:
        peer_doc = peer.review_status(attempt_id)
    except PeerHttpError as exc:
        _peer_conflict(exc)
    if peer_doc is None:
        result = _pending_result(attempt_id, request_id, 'practice_status_unknown')
        with db:
            db.execute('BEGIN IMMEDIATE')
            save_confirmation_response(db, attempt_id, request_id, PENDING,
                                      response=result.document)
        return result

    peer_state = peer_doc.get('status') or peer_doc.get('state') or OPEN
    if peer_state == CONFIRMED:
        # 上一次 attest 可能已在练习台成立但应答丢失：同号复领路径。
        if peer_doc.get('request_id') != request_id:
            raise FileExistsError('review_already_confirmed')
    else:
        peer_revision = peer_doc.get('practice_revision')
        if peer_revision is None:
            peer_revision = peer_doc.get('revision')
        if peer_revision != params['practice_revision']:
            doc = CONFLICT_DOC('review_revision_conflict')
            with db:
                db.execute('BEGIN IMMEDIATE')
                mark_confirmation_conflict(db, attempt_id, request_id,
                                           'review_revision_conflict', doc)
            raise FileExistsError('review_revision_conflict')
    practice_answer = peer_doc.get('practice_answer') or peer_doc.get('answer_id')
    if not practice_answer:
        raise ValueError('practice_draft_missing')

    edition = get_edition(db, session['edition_id'])
    if params['selected_end'] == TEACHER_END:
        chosen_answer = session['teacher_answer']
    else:
        chosen_answer = practice_answer
    if chosen_answer not in edition.answers:
        raise ValueError('answer_outside_edition')
    correct = chosen_answer == edition.correct
    receipt = build_receipt(session=session, params=params, edition=edition,
                            chosen_answer=chosen_answer, correct=correct)
    receipt['practice'] = {'revision': params['practice_revision'],
                           'answer_id': practice_answer}

    # 先让练习台在本机事务内凭同一对修订条件冻结（确认先成立的远端支点）。
    try:
        attest_doc = peer.review_attest(
            {'attempt_id': attempt_id, 'request_id': request_id,
             'receipt': receipt})
    except PeerHttpError as exc:
        _peer_conflict(exc)
    if attest_doc is None:
        result = _pending_result(attempt_id, request_id, 'practice_attest_unknown',
                                 {'receipt': receipt})
        with db:
            db.execute('BEGIN IMMEDIATE')
            save_confirmation_response(db, attempt_id, request_id, PENDING,
                                      response=result.document)
        return result
    if not isinstance(attest_doc, dict) or attest_doc.get('status') != CONFIRMED \
            or attest_doc.get('receipt') != receipt:
        result = _pending_result(attempt_id, request_id,
                                 'practice_attest_unexpected', {'receipt': receipt})
        with db:
            db.execute('BEGIN IMMEDIATE')
            save_confirmation_response(db, attempt_id, request_id, PENDING,
                                      response=result.document)
        return result

    response = {'status': CONFIRMED, 'state': CONFIRMED, 'finalized': True,
                'attempt_id': attempt_id, 'request_id': request_id,
                'receipt': receipt}
    with db:
        db.execute('BEGIN IMMEDIATE')
        fresh = get_session(db, attempt_id)
        if fresh['state'] == CONFIRMED:
            if fresh['confirmed_request_id'] == request_id:
                committed = {'status': CONFIRMED, 'state': CONFIRMED,
                             'finalized': True, 'attempt_id': attempt_id,
                             'request_id': request_id,
                             'receipt': fresh['receipt']}
                mark_confirmation_committed(db, attempt_id, request_id, committed)
                return committed
            raise FileExistsError('review_already_confirmed')
        existing_answer = get_answer(db, attempt_id)
        if existing_answer is None:
            db.execute('''INSERT INTO answers
                (attempt_id, edition_id, answer_id, correct)
                VALUES (?, ?, ?, ?)''',
                (attempt_id, edition.edition_id, chosen_answer,
                 int(correct)))
        elif (existing_answer.answer_id != chosen_answer
              or existing_answer.edition_id != edition.edition_id):
            raise FileExistsError('answer_already_fixed')
        mark_session_confirmed(db, attempt_id, request_id, receipt)
        mark_confirmation_committed(db, attempt_id, request_id, response)
    return response
