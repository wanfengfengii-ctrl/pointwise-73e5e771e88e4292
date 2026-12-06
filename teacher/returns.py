from teacher.status import accept_offer_outcome, fetch_offer, offer_status, reserve_number


def init_returns(db):
    db.execute('''CREATE TABLE IF NOT EXISTS return_requests (
        attempt_id TEXT NOT NULL, request_id TEXT NOT NULL, offer_id TEXT NOT NULL,
        PRIMARY KEY (attempt_id, request_id),
        FOREIGN KEY (attempt_id, request_id) REFERENCES request_numbers(attempt_id, number),
        FOREIGN KEY (attempt_id, offer_id) REFERENCES offers(attempt_id, offer_id)
    )''')


def _requested_offer(db, attempt_id, request_id):
    row = db.execute('SELECT offer_id FROM return_requests WHERE attempt_id = ? AND request_id = ?',
                     (attempt_id, request_id)).fetchone()
    return row[0] if row else None


def get_return_request(db, attempt_id, request_id):
    offer_id = _requested_offer(db, attempt_id, request_id)
    if offer_id is None:
        return None
    _, outcome = fetch_offer(db, attempt_id, offer_id)
    return offer_status(outcome)


def reconcile_offer(db, attempt_id, offer_id, consult):
    offer, outcome = fetch_offer(db, attempt_id, offer_id)
    if outcome is not None:
        return offer_status(outcome)
    evidence = consult(offer)
    with db:
        db.execute('BEGIN IMMEDIATE')
        return offer_status(accept_offer_outcome(db, offer, evidence))


def return_offer(db, attempt_id, offer_id, request_id, consult):
    with db:
        db.execute('BEGIN IMMEDIATE')
        bound_offer = _requested_offer(db, attempt_id, request_id)
        if bound_offer is not None and bound_offer != offer_id:
            raise FileExistsError('return_arguments_changed')
        fetch_offer(db, attempt_id, offer_id)
        reserve_number(db, attempt_id, request_id, 'return')
        if bound_offer is None:
            db.execute('INSERT INTO return_requests VALUES (?, ?, ?)',
                       (attempt_id, request_id, offer_id))
    return reconcile_offer(db, attempt_id, offer_id, consult)
