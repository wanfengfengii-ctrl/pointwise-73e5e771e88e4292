"""教师台原库中的双端校对会话与确认台账。

所有状态都落在教师台既有 SQLite 库（``teacher.sqlite``）里，不另建库；
表名与既有 ``offers`` / ``request_numbers`` 等表共存。
"""

import json

from review.model import COMMITTED, CONFLICT, PENDING, canonical_json


def init_review_tables(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS review_sessions (
            attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
            review_id TEXT NOT NULL,
            desk_id TEXT NOT NULL,
            edition_id TEXT NOT NULL REFERENCES editions(edition_id),
            state TEXT NOT NULL,
            teacher_revision INTEGER NOT NULL DEFAULT 0,
            teacher_answer TEXT,
            load_document TEXT NOT NULL,
            handoff TEXT NOT NULL DEFAULT 'pending',
            confirmed_request_id TEXT,
            receipt TEXT
        );
        CREATE TABLE IF NOT EXISTS review_confirmations (
            attempt_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            params TEXT NOT NULL,
            state TEXT NOT NULL,
            error TEXT,
            response TEXT,
            PRIMARY KEY (attempt_id, request_id)
        );
    ''')


def _session_row(row):
    if row is None:
        return None
    (attempt_id, review_id, desk_id, edition_id, state, teacher_revision,
     teacher_answer, load_document, handoff, confirmed_request_id, receipt) = row
    return {
        'attempt_id': attempt_id,
        'review_id': review_id,
        'desk_id': desk_id,
        'edition_id': edition_id,
        'state': state,
        'teacher_revision': teacher_revision,
        'teacher_answer': teacher_answer,
        'load': json.loads(load_document),
        'handoff': handoff,
        'confirmed_request_id': confirmed_request_id,
        'receipt': json.loads(receipt) if receipt else None,
    }


_SESSION_COLUMNS = '''attempt_id, review_id, desk_id, edition_id, state,
    teacher_revision, teacher_answer, load_document, handoff,
    confirmed_request_id, receipt'''


def find_session(db, attempt_id):
    row = db.execute(f'SELECT {_SESSION_COLUMNS} FROM review_sessions '
                      'WHERE attempt_id = ?', (attempt_id,)).fetchone()
    return _session_row(row)


def get_session(db, attempt_id):
    session = find_session(db, attempt_id)
    if session is None:
        raise KeyError('review_not_found')
    return session


def insert_session(db, *, attempt_id, review_id, desk_id, edition_id, load,
                   teacher_answer=None, teacher_revision=0):
    db.execute('''INSERT INTO review_sessions
        (attempt_id, review_id, desk_id, edition_id, state, teacher_revision,
         teacher_answer, load_document, handoff)
        VALUES (?, ?, ?, ?, 'open', ?, ?, ?, 'pending')''',
        (attempt_id, review_id, desk_id, edition_id, teacher_revision,
         teacher_answer, canonical_json(load)))


def set_handoff(db, attempt_id, handoff):
    db.execute('UPDATE review_sessions SET handoff = ? WHERE attempt_id = ?',
               (handoff, attempt_id))


def update_teacher_draft(db, attempt_id, answer_id, new_revision):
    db.execute('''UPDATE review_sessions
        SET teacher_answer = ?, teacher_revision = ?
        WHERE attempt_id = ? AND state = 'open' ''',
               (answer_id, new_revision, attempt_id))
    return db.total_changes


def mark_session_confirmed(db, attempt_id, request_id, receipt):
    db.execute('''UPDATE review_sessions
        SET state = 'confirmed', confirmed_request_id = ?, receipt = ?
        WHERE attempt_id = ?''',
               (request_id, canonical_json(receipt), attempt_id))


def get_confirmation(db, attempt_id, request_id):
    row = db.execute('''SELECT params, state, error, response
        FROM review_confirmations WHERE attempt_id = ? AND request_id = ?''',
        (attempt_id, request_id)).fetchone()
    if row is None:
        return None
    params, state, error, response = row
    return {
        'params': json.loads(params),
        'params_text': params,
        'state': state,
        'error': error,
        'response': json.loads(response) if response else None,
    }


def insert_confirmation(db, attempt_id, request_id, params, state=PENDING):
    db.execute('''INSERT INTO review_confirmations
        (attempt_id, request_id, params, state) VALUES (?, ?, ?, ?)''',
        (attempt_id, request_id, canonical_json(params), state))


def save_confirmation_response(db, attempt_id, request_id, state, response=None,
                               error=None):
    db.execute('''UPDATE review_confirmations
        SET state = ?, response = ?, error = ?
        WHERE attempt_id = ? AND request_id = ?''',
        (state, canonical_json(response) if response is not None else None,
         error, attempt_id, request_id))


def mark_confirmation_conflict(db, attempt_id, request_id, error, document):
    save_confirmation_response(db, attempt_id, request_id, CONFLICT,
                               response=document, error=error)


def mark_confirmation_committed(db, attempt_id, request_id, response):
    save_confirmation_response(db, attempt_id, request_id, COMMITTED,
                               response=response)


def get_confirmation_response(db, attempt_id, request_id):
    """供 /lookup 只读使用：返回台账里登记的应答文档，不推进任何状态。"""
    record = get_confirmation(db, attempt_id, request_id)
    if record is None:
        return None
    if record['state'] == CONFLICT and record['response'] is None:
        return {'status': 'conflict', 'error': record['error']}
    return record['response']
