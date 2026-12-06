from dataclasses import asdict, dataclass

from closeout.intake import CloseoutInputs


@dataclass(frozen=True)
class CloseoutCheck:
    pending: list[str]
    hints: list[dict]


def reconcile_closeout(inputs: CloseoutInputs):
    attempt, edition = inputs.history.attempt, inputs.history.edition
    if inputs.history.answer is None:
        raise FileExistsError('attempt_requires_answer')
    if (inputs.history.answer.attempt_id, inputs.history.answer.edition_id) != (
            attempt.attempt_id, attempt.edition_id):
        raise FileExistsError('answer_source_mismatch')
    hints = []
    for receipt in inputs.online:
        if (receipt.attempt_id, receipt.edition_id) != (attempt.attempt_id, attempt.edition_id):
            raise FileExistsError('hint_source_mismatch')
        content = {'text': receipt.text, 'candidates': receipt.candidates}
        if not receipt.request_id or edition.hints.get(receipt.hint_id) != content:
            raise FileExistsError('hint_content_mismatch')
        hints.append({'source': 'online', 'receipt': asdict(receipt)})
    for receipt in inputs.offline:
        if ((receipt.attempt_id, receipt.edition_id, receipt.learner_id) !=
                (attempt.attempt_id, attempt.edition_id, attempt.learner_id)
                or receipt.kind != 'revealed' or not receipt.request_id
                or receipt.receipt_id != f'revealed:{receipt.offer_id}' or receipt.hint is None):
            raise FileExistsError('reveal_source_mismatch')
        hint_id = receipt.hint['id']
        content = {'text': receipt.hint['text'], 'candidates': receipt.hint['candidates']}
        if edition.hints.get(hint_id) != content:
            raise FileExistsError('reveal_content_mismatch')
        hints.append({'source': 'offline', 'receipt': asdict(receipt)})
    return CloseoutCheck(inputs.unsettled, hints)
