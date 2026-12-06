import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class LocalReceipt:
    attempt_id: str
    offer_id: str
    learner_id: str
    edition_id: str
    desk_id: str
    kind: str
    receipt_id: str
    request_id: str | None
    hint: dict | None


def init_local_results(db):
    db.execute('''CREATE TABLE IF NOT EXISTS local_results (
        attempt_id TEXT NOT NULL, offer_id TEXT NOT NULL, document TEXT NOT NULL,
        PRIMARY KEY (attempt_id, offer_id),
        FOREIGN KEY (attempt_id, offer_id) REFERENCES loaded_offers(attempt_id, offer_id)
    )''')


def get_local_result(db, attempt_id, offer_id):
    row = db.execute('SELECT document FROM local_results WHERE attempt_id = ? AND offer_id = ?',
                     (attempt_id, offer_id)).fetchone()
    return LocalReceipt(**json.loads(row[0])) if row else None


def store_local_result(db, receipt):
    db.execute('INSERT INTO local_results VALUES (?, ?, ?)',
               (receipt.attempt_id, receipt.offer_id, json.dumps(asdict(receipt), ensure_ascii=False)))
    return receipt


def outcome_response(receipt):
    if receipt is None:
        return {'status': 'pending'}
    return {'status': 'resolved', 'outcome': asdict(receipt)}
