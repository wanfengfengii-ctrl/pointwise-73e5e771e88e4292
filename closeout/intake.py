from dataclasses import dataclass

from learners.history import AttemptHistory, read_attempt_history
from teacher.online import OnlineReceipt, list_online_receipts
from teacher.status import OfferOutcome, read_attempt_offers, verified_offer_receipts


@dataclass(frozen=True)
class CloseoutInputs:
    history: AttemptHistory
    online: list[OnlineReceipt]
    offline: list[OfferOutcome]
    unsettled: list[str]


def collect_closeout_inputs(db, attempt_id):
    history = read_attempt_history(db, attempt_id)
    online = list_online_receipts(db, attempt_id)
    offline = verified_offer_receipts(db, attempt_id)
    unsettled = [offer.offer_id for offer, outcome in read_attempt_offers(db, attempt_id)
                 if outcome is None]
    return CloseoutInputs(history, online, offline, unsettled)
