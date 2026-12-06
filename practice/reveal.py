from practice.intake import get_loaded_offer
from practice.receipts import LocalReceipt, get_local_result, store_local_result


def reveal(db, attempt_id, offer_id, request_id, hint_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        offer = get_loaded_offer(db, attempt_id, offer_id)
        original = get_local_result(db, attempt_id, offer_id)
        if original is not None:
            if original.kind == 'returned':
                raise FileExistsError('offer_already_returned')
            if original.request_id != request_id or original.hint['id'] != hint_id:
                raise FileExistsError('reveal_already_fixed')
            return original
        for option in offer.options:
            if option['id'] == hint_id:
                receipt = LocalReceipt(attempt_id, offer_id, offer.learner_id, offer.edition_id,
                                       offer.desk_id, 'revealed', f'revealed:{offer_id}', request_id, option)
                return store_local_result(db, receipt)
        raise ValueError('unknown_reveal_option')
