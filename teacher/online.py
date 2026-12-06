import json
from dataclasses import asdict, dataclass

from learners.progress import read_progress
from lessons.candidates import intersect_candidates
from lessons.catalog import get_edition
from teacher.status import read_attempt_offers, reserve_number, verified_offer_receipts


@dataclass(frozen=True)
class OnlineReceipt:
    attempt_id: str
    request_id: str
    edition_id: str
    hint_id: str
    text: str
    candidates: list[str]


def init_online_requests(db):
    db.execute('''CREATE TABLE IF NOT EXISTS online_requests (
        attempt_id TEXT NOT NULL, request_id TEXT NOT NULL, hint_id TEXT NOT NULL,
        response TEXT NOT NULL,
        PRIMARY KEY (attempt_id, request_id),
        FOREIGN KEY (attempt_id, request_id) REFERENCES request_numbers(attempt_id, number)
    )''')


def _get_request(db, attempt_id, request_id):
    row = db.execute('''SELECT hint_id, response FROM online_requests
        WHERE attempt_id = ? AND request_id = ?''', (attempt_id, request_id)).fetchone()
    if row:
        return row[0], json.loads(row[1])
    return None, None


def _answered_response():
    return {'status': 'rejected', 'reason': 'attempt_answered'}


def get_online_request(db, attempt_id, request_id):
    _, response = _get_request(db, attempt_id, request_id)
    if response and response['status'] == 'pending' and read_progress(db, attempt_id).answered:
        return _answered_response()
    return response


def list_online_receipts(db, attempt_id):
    rows = db.execute('SELECT response FROM online_requests WHERE attempt_id = ? ORDER BY request_id',
                      (attempt_id,))
    receipts = []
    for (document,) in rows:
        response = json.loads(document)
        if response['status'] == 'issued':
            receipts.append(OnlineReceipt(**response['receipt']))
    return receipts


def formal_candidate_groups(db, attempt_id):
    online = [receipt.candidates for receipt in list_online_receipts(db, attempt_id)]
    offline = [receipt.hint['candidates'] for receipt in verified_offer_receipts(db, attempt_id)]
    return online + offline


def _assess(db, edition, attempt_id, proposed):
    groups = formal_candidate_groups(db, attempt_id) + [proposed['candidates']]
    unresolved = [offer for offer, outcome in read_attempt_offers(db, attempt_id)
                  if outcome is None]
    if not unresolved:
        return [{'option': None, **asdict(intersect_candidates(edition.answers, groups))}]
    (offer,) = unresolved
    return [
        {'option': option['id'], **asdict(intersect_candidates(
            edition.answers, groups + [option['candidates']]))}
        for option in offer.options
    ]


def hint(db, attempt_id, request_id, hint_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        progress = read_progress(db, attempt_id)
        old_hint, original = _get_request(db, attempt_id, request_id)
        if original is not None:
            if old_hint != hint_id:
                raise FileExistsError('hint_arguments_changed')
            if original['status'] != 'pending':
                return original
            if progress.answered:
                return _answered_response()
        if progress.answered:
            raise FileExistsError('attempt_answered')
        edition = get_edition(db, progress.attempt.edition_id)
        if hint_id not in edition.hints:
            raise ValueError('unknown_hint')
        reserve_number(db, attempt_id, request_id, 'hint')
        proposed = edition.hints[hint_id]
        branches = _assess(db, edition, attempt_id, proposed)
        safe = sum(branch['count'] >= 2 for branch in branches)
        if safe == len(branches):
            receipt = OnlineReceipt(attempt_id, request_id, edition.edition_id, hint_id,
                                    proposed['text'], proposed['candidates'])
            response = {'status': 'issued', 'receipt': asdict(receipt), 'branches': branches}
        else:
            response = {'status': 'pending' if safe else 'rejected', 'branches': branches}
        db.execute('''INSERT INTO online_requests VALUES (?, ?, ?, ?)
            ON CONFLICT(attempt_id, request_id) DO UPDATE SET response = excluded.response''',
            (attempt_id, request_id, hint_id, json.dumps(response, ensure_ascii=False)))
        return response
