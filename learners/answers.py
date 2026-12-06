from dataclasses import dataclass

from learners.attempts import get_attempt
from lessons.catalog import get_edition
from review.teacher_store import find_session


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


def store_answer(db, receipt):
    db.execute('INSERT INTO answers VALUES (?, ?, ?, ?)',
               (receipt.attempt_id, receipt.edition_id, receipt.answer_id,
                int(receipt.correct)))
    return receipt


def answer(db, attempt_id, answer_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        attempt = get_attempt(db, attempt_id)
        original = get_answer(db, attempt_id)
        if original is not None:
            if answer_id != original.answer_id:
                raise FileExistsError('answer_already_fixed')
            return original
        # 开办了双端校对但确认尚未定卷的题次，不得用原 /answer 抢先交卷；
        # 定卷由校对确认在同一事务内写入正式答卷。
        review = find_session(db, attempt_id)
        if review is not None and review['state'] == 'open':
            raise FileExistsError('review_requires_confirmation')
        edition = get_edition(db, attempt.edition_id)
        if answer_id not in edition.answers:
            raise ValueError('answer_outside_edition')
        correct = answer_id == edition.correct
        return store_answer(db, AnswerReceipt(attempt_id, edition.edition_id,
                                              answer_id, correct))
