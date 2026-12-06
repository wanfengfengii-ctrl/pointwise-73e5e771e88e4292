from practice.intake import get_loaded_offer
from practice.receipts import LocalReceipt, get_local_result, store_local_result


def surrender_offer(db, attempt_id, offer_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        offer = get_loaded_offer(db, attempt_id, offer_id)
        original = get_local_result(db, attempt_id, offer_id)
        if original is not None:
            return original
        receipt = LocalReceipt(attempt_id, offer_id, offer.learner_id, offer.edition_id,
                               offer.desk_id, 'returned', f'returned:{offer_id}', None, None)
        return store_local_result(db, receipt)
