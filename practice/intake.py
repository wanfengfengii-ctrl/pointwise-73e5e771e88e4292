import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class LoadedOffer:
    attempt_id: str
    offer_id: str
    learner_id: str
    edition_id: str
    desk_id: str
    options: list[dict]


def init_loaded_offers(db):
    db.execute('''CREATE TABLE IF NOT EXISTS loaded_offers (
        attempt_id TEXT NOT NULL, offer_id TEXT NOT NULL, ticket TEXT NOT NULL,
        PRIMARY KEY (attempt_id, offer_id)
    )''')


def get_loaded_offer(db, attempt_id, offer_id):
    row = db.execute('SELECT ticket FROM loaded_offers WHERE attempt_id = ? AND offer_id = ?',
                     (attempt_id, offer_id)).fetchone()
    if row is None:
        raise KeyError('loaded_offer_not_found')
    return LoadedOffer(**json.loads(row[0]))


def _nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def _validated_ticket(packet, desk_id):
    if not isinstance(packet, dict):
        raise ValueError('invalid_ticket')
    try:
        offer = LoadedOffer(**packet)
    except TypeError as exc:
        raise ValueError('invalid_ticket_fields') from exc
    identity = (offer.attempt_id, offer.offer_id, offer.learner_id, offer.edition_id, offer.desk_id)
    if not all(map(_nonempty_text, identity)):
        raise ValueError('invalid_ticket_identity')
    if offer.desk_id != desk_id:
        raise FileExistsError('ticket_for_another_desk')
    if not isinstance(offer.options, list) or len(offer.options) != 2:
        raise ValueError('invalid_ticket_options')
    names = set()
    for option in offer.options:
        if not isinstance(option, dict) or set(option) != {'id', 'text', 'candidates'}:
            raise ValueError('invalid_ticket_option')
        if not _nonempty_text(option['id']) or not _nonempty_text(option['text']):
            raise ValueError('invalid_ticket_option')
        if option['id'] in names:
            raise ValueError('duplicate_ticket_option')
        candidates = option['candidates']
        if (not isinstance(candidates, list) or len(candidates) < 2
                or not all(map(_nonempty_text, candidates)) or len(set(candidates)) != len(candidates)):
            raise ValueError('invalid_ticket_candidates')
        names.add(option['id'])
    return offer


def load_offer(db, desk_id, ticket):
    offer = _validated_ticket(ticket, desk_id)
    with db:
        db.execute('BEGIN IMMEDIATE')
        try:
            original = get_loaded_offer(db, offer.attempt_id, offer.offer_id)
        except KeyError:
            db.execute('INSERT INTO loaded_offers VALUES (?, ?, ?)',
                       (offer.attempt_id, offer.offer_id, json.dumps(asdict(offer), ensure_ascii=False)))
        else:
            if original != offer:
                raise FileExistsError('loaded_ticket_changed')
    return {'status': 'loaded', 'attempt_id': offer.attempt_id, 'offer_id': offer.offer_id,
            'options': [option['id'] for option in offer.options]}
