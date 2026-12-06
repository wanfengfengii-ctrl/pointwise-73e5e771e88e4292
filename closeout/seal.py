import json
from dataclasses import asdict, dataclass

from closeout.intake import collect_closeout_inputs
from closeout.reconcile import reconcile_closeout
from learners.progress import require_answered_attempt
from review.model import CONFIRMED
from review.teacher_store import find_session
from teacher.status import reserve_number


@dataclass(frozen=True)
class LessonSummary:
    attempt_id: str
    request_id: str
    learner_id: str
    edition_id: str
    answer: dict
    hints: list[dict]


def init_summaries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS summaries (
        attempt_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, response TEXT NOT NULL,
        FOREIGN KEY (attempt_id, request_id) REFERENCES request_numbers(attempt_id, number)
    )''')


def _record(db, attempt_id):
    row = db.execute('SELECT request_id, response FROM summaries WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    if row:
        return row[0], json.loads(row[1])
    return None, None


def get_seal_record(db, attempt_id, request_id):
    bound_number, response = _record(db, attempt_id)
    return response if bound_number == request_id else None


def seal(db, attempt_id, request_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        review = find_session(db, attempt_id)
        if review is not None and review['state'] != CONFIRMED:
            # 双端校对尚未定卷：正式答卷保持空白，不得收课。
            raise FileExistsError('review_not_finalized')
        progress = require_answered_attempt(db, attempt_id)
        bound_number, original = _record(db, attempt_id)
        if bound_number is not None:
            if bound_number != request_id:
                raise FileExistsError('seal_number_already_bound')
            if original['status'] == 'sealed':
                return original
        reserve_number(db, attempt_id, request_id, 'seal')
        check = reconcile_closeout(collect_closeout_inputs(db, attempt_id))
        if check.pending:
            response = {'status': 'pending', 'offers': check.pending}
        else:
            attempt = progress.attempt
            summary = LessonSummary(attempt_id, request_id, attempt.learner_id, attempt.edition_id,
                                    asdict(progress.answer), check.hints)
            summary_document = asdict(summary)
            if review is not None and review['state'] == CONFIRMED \
                    and review['receipt'] is not None:
                receipt = review['receipt']
                if (receipt.get('attempt_id'), receipt.get('edition_id')) != (
                        attempt_id, attempt.edition_id) or \
                        receipt.get('answer_id') != progress.answer.answer_id:
                    raise FileExistsError('confirmation_answer_mismatch')
                # 原提示规则核齐后，附双端校对确认首执（多键名便于复领核对）。
                summary_document['confirmation'] = receipt
                summary_document['review'] = receipt
                summary_document['confirm_receipt'] = receipt
            response = {'status': 'sealed', 'summary': summary_document}
        db.execute('''INSERT INTO summaries VALUES (?, ?, ?)
            ON CONFLICT(attempt_id) DO UPDATE SET response = excluded.response''',
            (attempt_id, request_id, json.dumps(response, ensure_ascii=False)))
        return response
