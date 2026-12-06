import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class OfflineOffer:
    attempt_id: str
    offer_id: str
    learner_id: str
    edition_id: str
    desk_id: str
    options: list[dict]


@dataclass(frozen=True)
class OfferOutcome:
    attempt_id: str
    offer_id: str
    learner_id: str
    edition_id: str
    desk_id: str
    kind: str
    receipt_id: str
    request_id: str | None
    hint: dict | None


def init_offers(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS request_numbers (
            attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),
            number TEXT NOT NULL, owner TEXT NOT NULL,
            PRIMARY KEY (attempt_id, number)
        );
        CREATE TABLE IF NOT EXISTS offers (
            attempt_id TEXT NOT NULL, offer_id TEXT NOT NULL,
            ticket TEXT NOT NULL, outcome TEXT,
            PRIMARY KEY (attempt_id, offer_id),
            FOREIGN KEY (attempt_id, offer_id) REFERENCES request_numbers(attempt_id, number)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_offer ON offers(attempt_id)
            WHERE outcome IS NULL;
    ''')


def number_owner(db, attempt_id, number):
    row = db.execute('SELECT owner FROM request_numbers WHERE attempt_id = ? AND number = ?',
                     (attempt_id, number)).fetchone()
    return row[0] if row else None


def reserve_number(db, attempt_id, number, owner):
    existing = number_owner(db, attempt_id, number)
    if existing is not None and existing != owner:
        raise FileExistsError('request_number_in_use')
    if existing is None:
        db.execute('INSERT INTO request_numbers VALUES (?, ?, ?)', (attempt_id, number, owner))


def store_offer(db, offer):
    reserve_number(db, offer.attempt_id, offer.offer_id, 'offer')
    db.execute('INSERT INTO offers VALUES (?, ?, ?, NULL)',
               (offer.attempt_id, offer.offer_id, json.dumps(asdict(offer), ensure_ascii=False)))


def _decode(row):
    ticket, outcome = row
    return OfflineOffer(**json.loads(ticket)), OfferOutcome(**json.loads(outcome)) if outcome else None


def fetch_offer(db, attempt_id, offer_id):
    row = db.execute('SELECT ticket, outcome FROM offers WHERE attempt_id = ? AND offer_id = ?',
                     (attempt_id, offer_id)).fetchone()
    if row is None:
        raise KeyError('offer_not_found')
    return _decode(row)


def read_attempt_offers(db, attempt_id):
    rows = db.execute('SELECT ticket, outcome FROM offers WHERE attempt_id = ? ORDER BY offer_id',
                      (attempt_id,))
    return [_decode(row) for row in rows]


def offer_status(outcome):
    if outcome is None:
        return {'status': 'pending'}
    return {'status': 'resolved', 'outcome': asdict(outcome)}


def _matching_outcome(offer, payload):
    if not isinstance(payload, dict):
        return None
    try:
        outcome = OfferOutcome(**payload)
    except TypeError:
        return None
    for field in ('attempt_id', 'offer_id', 'learner_id', 'edition_id', 'desk_id'):
        if getattr(outcome, field) != getattr(offer, field):
            return None
    if outcome.receipt_id != f'{outcome.kind}:{offer.offer_id}':
        return None
    if outcome.kind == 'revealed':
        if isinstance(outcome.request_id, str) and outcome.request_id.strip() and outcome.hint in offer.options:
            return outcome
    if outcome.kind == 'returned' and outcome.request_id is None and outcome.hint is None:
        return outcome
    return None


def accept_offer_outcome(db, offer, payload):
    current, recorded = fetch_offer(db, offer.attempt_id, offer.offer_id)
    if current != offer:
        return None
    if recorded is not None:
        return recorded
    outcome = _matching_outcome(current, payload)
    if outcome is not None:
        db.execute('UPDATE offers SET outcome = ? WHERE attempt_id = ? AND offer_id = ?',
                   (json.dumps(asdict(outcome), ensure_ascii=False), offer.attempt_id, offer.offer_id))
    return outcome


def verified_offer_receipts(db, attempt_id):
    return [outcome for _, outcome in read_attempt_offers(db, attempt_id)
            if outcome is not None and outcome.kind == 'revealed']
