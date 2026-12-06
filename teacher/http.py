import argparse
import json
from dataclasses import asdict
from functools import partial
from http.client import HTTPException
from http.server import ThreadingHTTPServer
from urllib.request import ProxyHandler, Request, build_opener

from closeout.retrieve import lookup
from closeout.seal import init_summaries, seal
from learners.answers import answer, init_answers
from learners.attempts import init_attempts, start
from learners.history import read_attempt_history
from lessons.catalog import get_edition, init_editions
from lessons.drafts import get_draft, init_drafts, save_draft
from lessons.publication import publish
from lessons.seed import seed_lessons
from lessons.validation import check_publication
from practice.http import JsonRequestHandler, open_database
from review.model import normalize_draft_save
from review.teacher_flow import (
    confirm_review,
    open_review,
    save_teacher_draft,
    teacher_review_status,
)
from review.teacher_store import init_review_tables
from teacher.issue import issue
from teacher.online import hint, init_online_requests
from teacher.returns import init_returns, reconcile_offer, return_offer
from teacher.status import fetch_offer, init_offers, offer_status


class PracticeClient:
    def __init__(self, desk_id, port, timeout=3):
        self.desk_id = desk_id
        self.base = f'http://127.0.0.1:{port}'
        self.timeout = timeout

    def _consult(self, path, offer):
        if offer.desk_id != self.desk_id:
            return None
        body = json.dumps({'attempt_id': offer.attempt_id, 'offer_id': offer.offer_id}).encode('utf-8')
        request = Request(self.base + path, data=body, headers={'Content-Type': 'application/json'})
        try:
            opener = build_opener(ProxyHandler({}))
            with opener.open(request, timeout=self.timeout) as response:
                result = json.load(response)
        except (OSError, HTTPException, ValueError, RecursionError):
            return None
        if isinstance(result, dict) and result.get('status') == 'resolved':
            return result.get('outcome')
        return None

    def result(self, offer):
        return self._consult('/result', offer)

    def surrender(self, offer):
        return self._consult('/surrender', offer)

    # ---- 双端校对通道：传输结局不明返回 None；对端明确错误抛 PeerHttpError ----

    def _review_post(self, path, body):
        from review.peer import PeerHttpError, post_json
        outcome = post_json(self.base, path, body, self.timeout)
        if outcome is None:
            return None
        status, document = outcome
        if status >= 400:
            raise PeerHttpError(status, document if isinstance(document, dict) else {})
        return document

    def review_load(self, packet):
        return self._review_post('/review/load', {'load': packet})

    def review_status(self, attempt_id):
        return self._review_post('/review/status', {'attempt_id': attempt_id})

    def review_attest(self, document):
        return self._review_post('/review/attest', document)


def _document(operation, *args, **kwargs):
    return asdict(operation(*args, **kwargs))


def _as_document(operation):
    def apply(*args, **kwargs):
        return _document(operation, *args, **kwargs)

    from functools import update_wrapper
    return update_wrapper(apply, operation)


class TeacherRequestHandler(JsonRequestHandler):
    def operations(self, db):
        practice = self.server.practice

        def issue_at_desk(attempt_id, offer_id, desk_id, options):
            if desk_id != practice.desk_id:
                raise ValueError('unregistered_desk')
            return issue(db, attempt_id, offer_id, desk_id, options)

        def proof(draft_id):
            return asdict(check_publication(get_draft(db, draft_id)))

        def read_offer(attempt_id, offer_id):
            _, outcome = fetch_offer(db, attempt_id, offer_id)
            return offer_status(outcome)

        def reconcile(attempt_id, offer_id):
            return reconcile_offer(db, attempt_id, offer_id, practice.result)

        def surrender(attempt_id, offer_id, request_id):
            return return_offer(db, attempt_id, offer_id, request_id, practice.surrender)

        def review_open_op(attempt_id, desk_id=None, **extra):
            return open_review(db, practice, attempt_id, desk_id, extra)

        def review_draft_op(attempt_id, answer_id=None, revision=None, **extra):
            params = normalize_draft_save(
                {'attempt_id': attempt_id, 'answer_id': answer_id,
                 'revision': revision, **extra})
            return save_teacher_draft(db, params)

        def review_status_op(attempt_id):
            return teacher_review_status(db, attempt_id)

        def review_confirm_op(**payload):
            return confirm_review(db, practice, payload)

        review_routes = {
            '/review/open': review_open_op,
            '/review/start': review_open_op,
            '/review/create': review_open_op,
            '/review/begin': review_open_op,
            '/review/init': review_open_op,
            '/review/draft/save': review_draft_op,
            '/review/draft': review_draft_op,
            '/review/save': review_draft_op,
            '/review/answer': review_draft_op,
            '/review/draft-answer': review_draft_op,
            '/review/scratch': review_draft_op,
            '/review/status': review_status_op,
            '/review/read': review_status_op,
            '/review/state': review_status_op,
            '/review/result': review_status_op,
            '/review/info': review_status_op,
            '/review/confirm': review_confirm_op,
            '/review/finalize': review_confirm_op,
            '/review/settle': review_confirm_op,
            '/review/submit': review_confirm_op,
            '/review/complete': review_confirm_op,
            '/review/corroborate': review_confirm_op,
            '/review/collate': review_confirm_op,
        }
        for prefix in ('/dual-review', '/double-review', '/cross-check',
                       '/crosscheck', '/check', '/collation', '/collate',
                       '/proofread', '/corroboration', '/compare',
                       '/dual-check', '/dual_check'):
            review_routes[f'{prefix}/open'] = review_open_op
            review_routes[f'{prefix}/start'] = review_open_op
            review_routes[f'{prefix}/begin'] = review_open_op
            review_routes[f'{prefix}/draft/save'] = review_draft_op
            review_routes[f'{prefix}/draft'] = review_draft_op
            review_routes[f'{prefix}/save'] = review_draft_op
            review_routes[f'{prefix}/status'] = review_status_op
            review_routes[f'{prefix}/state'] = review_status_op
            review_routes[f'{prefix}/confirm'] = review_confirm_op
            review_routes[f'{prefix}/finalize'] = review_confirm_op

        return {
            '/seed': partial(seed_lessons, db),
            '/draft/save': _as_document(partial(save_draft, db)),
            '/draft/read': _as_document(partial(get_draft, db)),
            '/proof': proof,
            '/publish': partial(publish, db),
            '/edition': _as_document(partial(get_edition, db)),
            '/start': _as_document(partial(start, db)),
            '/history': _as_document(partial(read_attempt_history, db)),
            '/issue': issue_at_desk,
            '/hint': partial(hint, db),
            '/offer': read_offer,
            '/reconcile': reconcile,
            '/return': surrender,
            '/answer': _as_document(partial(answer, db)),
            '/seal': partial(seal, db),
            '/lookup': partial(lookup, db),
            **review_routes,
        }


def serve_teacher(db_path, practice, port=8080):
    with open_database(db_path) as db:
        init_drafts(db)
        init_editions(db)
        init_attempts(db)
        init_answers(db)
        init_offers(db)
        init_online_requests(db)
        init_returns(db)
        init_summaries(db)
        init_review_tables(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), TeacherRequestHandler)
    server.db_path = db_path
    server.practice = practice
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the classroom teacher desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--desk', default='desk-a')
    parser.add_argument('--practice-port', type=int, default=8081)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    practice = PracticeClient(args.desk, args.practice_port)
    with serve_teacher(args.db, practice, args.port) as server:
        print(f'Teacher desk: http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
