from dataclasses import dataclass

from lessons.catalog import get_edition


@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    learner_id: str
    edition_id: str


def init_attempts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS attempts (
        attempt_id TEXT PRIMARY KEY, learner_id TEXT NOT NULL,
        edition_id TEXT NOT NULL REFERENCES editions(edition_id)
    )''')


def get_attempt(db, attempt_id):
    row = db.execute('SELECT attempt_id, learner_id, edition_id FROM attempts WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row is None:
        raise KeyError('attempt_not_found')
    return Attempt(*row)


def start(db, attempt_id, learner_id, edition_id):
    requested = Attempt(attempt_id, learner_id, edition_id)
    with db:
        db.execute('BEGIN IMMEDIATE')
        try:
            original = get_attempt(db, attempt_id)
        except KeyError:
            get_edition(db, edition_id)
            db.execute('INSERT INTO attempts VALUES (?, ?, ?)', (attempt_id, learner_id, edition_id))
            return requested
        if original != requested:
            raise FileExistsError('attempt_arguments_changed')
        return original
