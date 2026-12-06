from dataclasses import dataclass

from learners.answers import AnswerReceipt, get_answer
from learners.attempts import Attempt, get_attempt


@dataclass(frozen=True)
class AttemptProgress:
    attempt: Attempt
    answer: AnswerReceipt | None

    @property
    def answered(self):
        return self.answer is not None


def read_progress(db, attempt_id):
    return AttemptProgress(get_attempt(db, attempt_id), get_answer(db, attempt_id))


def require_answered_attempt(db, attempt_id):
    progress = read_progress(db, attempt_id)
    if not progress.answered:
        raise FileExistsError('attempt_requires_answer')
    return progress
