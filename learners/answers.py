from dataclasses import dataclass

from learners.attempts import get_attempt
from lessons.catalog import get_edition


@dataclass(frozen=True)
class AnswerReceipt:
    attempt_id: str
    edition_id: str
    answer_id: str
    correct: bool


def init_answers(db):
    db.execute('''CREATE TABLE IF NOT EXISTS answers (
        attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),
        edition_id TEXT NOT NULL REFERENCES editions(edition_id),
        answer_id TEXT NOT NULL, correct INTEGER NOT NULL CHECK(correct IN (0, 1))
    )''')


def get_answer(db, attempt_id):
    row = db.execute('SELECT edition_id, answer_id, correct FROM answers WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row is None:
        return None
    edition_id, answer_id, correct = row
    return AnswerReceipt(attempt_id, edition_id, answer_id, bool(correct))


def answer(db, attempt_id, answer_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        attempt = get_attempt(db, attempt_id)
        original = get_answer(db, attempt_id)
        if original is not None:
            if answer_id != original.answer_id:
                raise FileExistsError('answer_already_fixed')
            return original
        edition = get_edition(db, attempt.edition_id)
        if answer_id not in edition.answers:
            raise ValueError('answer_outside_edition')
        correct = answer_id == edition.correct
        db.execute('INSERT INTO answers VALUES (?, ?, ?, ?)',
                   (attempt_id, edition.edition_id, answer_id, int(correct)))
        return AnswerReceipt(attempt_id, edition.edition_id, answer_id, correct)
