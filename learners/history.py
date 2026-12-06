from dataclasses import dataclass

from learners.answers import AnswerReceipt
from learners.attempts import Attempt
from learners.progress import read_progress
from lessons.catalog import Edition, get_edition


@dataclass(frozen=True)
class AttemptHistory:
    attempt: Attempt
    edition: Edition
    answer: AnswerReceipt | None


def read_attempt_history(db, attempt_id):
    progress = read_progress(db, attempt_id)
    return AttemptHistory(progress.attempt, get_edition(db, progress.attempt.edition_id),
                          progress.answer)
