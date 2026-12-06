from closeout.seal import get_seal_record
from review.teacher_store import get_confirmation_response
from teacher.online import get_online_request
from teacher.returns import get_return_request
from teacher.status import fetch_offer, number_owner, offer_status


def lookup(db, attempt_id, request_id):
    owner = number_owner(db, attempt_id, request_id)
    if owner == 'offer':
        _, outcome = fetch_offer(db, attempt_id, request_id)
        return offer_status(outcome)
    readers = {'hint': get_online_request, 'return': get_return_request,
               'seal': get_seal_record, 'review-confirm': get_confirmation_response}
    reader = readers.get(owner)
    if reader is not None:
        result = reader(db, attempt_id, request_id)
        if result is not None:
            return result
    raise KeyError('request_not_found')
