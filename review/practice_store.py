"""练习台原库中的双端校对装载件与本端草答修订。

练习台在装载后即可离线保存草答：存稿只写本机 ``practice.sqlite``，
不依赖教师台或 HTTP。确认的条件冻结（attest）也在本机事务内完成，
保证断联恢复后同号同参可以复领或续办。
"""

import json

from review.model import CONFIRMED, OPEN, canonical_json


def init_practice_review(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS review_desk (
            attempt_id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL,
            desk_id TEXT NOT NULL,
            edition_id TEXT NOT NULL,
            document TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'loaded',
            revision INTEGER NOT NULL DEFAULT 0,
            answer_id TEXT,
            request_id TEXT,
            receipt TEXT
        );
        CREATE TABLE IF NOT EXISTS review_confirm_outbox (
            attempt_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            params TEXT NOT NULL,
            state TEXT NOT NULL,
            response TEXT,
            PRIMARY KEY (attempt_id, request_id)
        );
    ''')


def _desk_row(row):
    if row is None:
        return None
    (attempt_id, review_id, desk_id, edition_id, document, state, revision,
     answer_id, request_id, receipt) = row
    return {
        'attempt_id': attempt_id,
        'review_id': review_id,
        'desk_id': desk_id,
        'edition_id': edition_id,
        'load': json.loads(document),
        'state': state if state != 'loaded' else OPEN,
        'revision': revision,
        'answer_id': answer_id,
        'request_id': request_id,
        'receipt': json.loads(receipt) if receipt else None,
    }


_COLUMNS = '''attempt_id, review_id, desk_id, edition_id, document, state,
    revision, answer_id, request_id, receipt'''


def find_desk(db, attempt_id):
    row = db.execute(f'SELECT {_COLUMNS} FROM review_desk WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    return _desk_row(row)


def require_desk(db, attempt_id):
    desk = find_desk(db, attempt_id)
    if desk is None:
        raise KeyError('review_load_not_found')
    return desk


def store_load(db, packet):
    db.execute('''INSERT INTO review_desk
        (attempt_id, review_id, desk_id, edition_id, document, state)
        VALUES (?, ?, ?, ?, ?, 'loaded')''',
        (packet['attempt_id'], packet['review_id'], packet['desk_id'],
         packet['edition_id'], canonical_json(packet)))


def update_draft(db, attempt_id, answer_id, new_revision):
    db.execute('''UPDATE review_desk
        SET answer_id = ?, revision = ?
        WHERE attempt_id = ? AND state = 'loaded' ''',
               (answer_id, new_revision, attempt_id))


def freeze_with_receipt(db, attempt_id, request_id, receipt):
    db.execute('''UPDATE review_desk
        SET state = 'confirmed', request_id = ?, receipt = ?
        WHERE attempt_id = ?''',
               (request_id, canonical_json(receipt), attempt_id))


# ---- 练习台作为确认入口时的转发台账（同号同参复领 / 续办） ----

def get_outbox(db, attempt_id, request_id):
    row = db.execute('''SELECT params, state, response
        FROM review_confirm_outbox WHERE attempt_id = ? AND request_id = ?''',
        (attempt_id, request_id)).fetchone()
    if row is None:
        return None
    params, state, response = row
    return {'params': json.loads(params), 'state': state,
            'response': json.loads(response) if response else None}


def insert_outbox(db, attempt_id, request_id, params, state='pending'):
    db.execute('''INSERT INTO review_confirm_outbox
        (attempt_id, request_id, params, state) VALUES (?, ?, ?, ?)''',
        (attempt_id, request_id, canonical_json(params), state))


def update_outbox(db, attempt_id, request_id, state, response):
    db.execute('''UPDATE review_confirm_outbox SET state = ?, response = ?
        WHERE attempt_id = ? AND request_id = ?''',
        (state, canonical_json(response) if response is not None else None,
         attempt_id, request_id))


def get_outbox_response(db, attempt_id, request_id):
    record = get_outbox(db, attempt_id, request_id)
    return record['response'] if record else None
