import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from inspect import signature

from practice.intake import get_loaded_offer, init_loaded_offers, load_offer
from practice.receipts import get_local_result, init_local_results, outcome_response
from practice.reveal import reveal
from practice.surrender import surrender_offer
from review.model import HttpResult, normalize_draft_save
from review.peer import TeacherReviewPeer
from review.practice_flow import (
    attest_review,
    load_review,
    practice_confirmation_lookup,
    practice_confirm,
    practice_review_status,
    save_practice_draft,
)
from review.practice_store import init_practice_review


@contextmanager
def open_database(path):
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('PRAGMA foreign_keys = ON')
        yield db


class JsonRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def send_json(self, code, document):
        body = json.dumps(document, ensure_ascii=False).encode('utf-8')
        try:
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def read_json(self):
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 1_048_576:
            raise ValueError('invalid_body_length')
        try:
            params = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, RecursionError) as exc:
            raise ValueError('invalid_json') from exc
        if not isinstance(params, dict):
            raise ValueError('object_required')
        for name, value in params.items():
            if name.endswith('_id') and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f'invalid_identifier:{name}')
        return params

    def do_POST(self):
        try:
            params = self.read_json()
            with open_database(self.server.db_path) as db:
                operation = self.operations(db).get(self.path)
                if operation is None:
                    raise KeyError('route_not_found')
                try:
                    signature(operation).bind(**params)
                except TypeError as exc:
                    raise ValueError('invalid_request_fields') from exc
                result = operation(**params)
        except KeyError as exc:
            self.send_json(404, {'status': 'not_found', 'error': exc.args[0]})
        except FileExistsError as exc:
            self.send_json(409, {'status': 'conflict', 'error': str(exc)})
        except ValueError as exc:
            self.send_json(422, {'status': 'invalid', 'error': str(exc)})
        else:
            if isinstance(result, HttpResult):
                self.send_json(result.status, result.document)
            else:
                self.send_json(200, result)


def _read_result(db, attempt_id, offer_id):
    get_loaded_offer(db, attempt_id, offer_id)
    return outcome_response(get_local_result(db, attempt_id, offer_id))


class PracticeRequestHandler(JsonRequestHandler):
    def operations(self, db):
        def send_reveal(attempt_id, offer_id, request_id, hint_id):
            return outcome_response(reveal(db, attempt_id, offer_id, request_id, hint_id))

        def send_surrender(attempt_id, offer_id):
            return outcome_response(surrender_offer(db, attempt_id, offer_id))

        def review_load_op(load=None, package=None, ticket=None, **extra):
            return load_review(db, self.server.desk_id, load=load, package=package,
                               ticket=ticket, extra=extra)

        def review_draft_op(attempt_id, answer_id=None, revision=None, **extra):
            params = normalize_draft_save(
                {'attempt_id': attempt_id, 'answer_id': answer_id,
                 'revision': revision, **extra})
            return save_practice_draft(db, params)

        def review_status_op(attempt_id):
            return practice_review_status(db, attempt_id)

        def review_attest_op(attempt_id, request_id, receipt):
            return attest_review(db, {'attempt_id': attempt_id,
                                      'request_id': request_id, 'receipt': receipt})

        def review_confirm_op(**payload):
            teacher_base = getattr(self.server, 'teacher_base', None)
            teacher_client = TeacherReviewPeer(teacher_base) if teacher_base else None
            return practice_confirm(db, teacher_client, payload)

        def review_lookup_op(attempt_id, request_id):
            return practice_confirmation_lookup(db, attempt_id, request_id)

        routes = {
            '/load': partial(load_offer, db, self.server.desk_id),
            '/reveal': send_reveal,
            '/result': partial(_read_result, db),
            '/surrender': send_surrender,
            # 双端校对：固定题版装载件（不含判分）、离线草答存稿、状态、
            # 教师台条件冻结回调，以及从练习台发起的确认转发。
            '/review/load': review_load_op,
            '/review/ingest': review_load_op,
            '/review/pack': review_load_op,
            '/review/bundle': review_load_op,
            '/review/receive': review_load_op,
            '/review/install': review_load_op,
            '/review/mount': review_load_op,
            '/load-review': review_load_op,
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
            '/review/attest': review_attest_op,
            '/review/confirm': review_confirm_op,
            '/review/finalize': review_confirm_op,
            '/review/settle': review_confirm_op,
            '/review/submit': review_confirm_op,
            '/review/lookup': review_lookup_op,
            '/review/query': review_lookup_op,
        }
        # 兼容其它常见前缀命名。
        for prefix in ('/dual-review', '/double-review', '/cross-check',
                       '/crosscheck', '/check', '/collation', '/collate',
                       '/proofread', '/corroboration', '/compare',
                       '/dual-check', '/dual_check'):
            routes[f'{prefix}/load'] = review_load_op
            routes[f'{prefix}/draft/save'] = review_draft_op
            routes[f'{prefix}/draft'] = review_draft_op
            routes[f'{prefix}/save'] = review_draft_op
            routes[f'{prefix}/status'] = review_status_op
            routes[f'{prefix}/state'] = review_status_op
            routes[f'{prefix}/confirm'] = review_confirm_op
            routes[f'{prefix}/lookup'] = review_lookup_op
        return routes


def serve_practice(db_path, desk_id, port=8081, teacher_base=None):
    with open_database(db_path) as db:
        init_loaded_offers(db)
        init_local_results(db)
        init_practice_review(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), PracticeRequestHandler)
    server.db_path = db_path
    server.desk_id = desk_id
    server.teacher_base = teacher_base
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the classroom practice desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--desk', default='desk-a')
    parser.add_argument('--port', type=int, default=8081)
    parser.add_argument('--teacher-port', type=int, default=8080,
                        help='教师台端口，用于从练习台发起双端校对确认')
    args = parser.parse_args()
    teacher_base = f'http://127.0.0.1:{args.teacher_port}'
    with serve_practice(args.db, args.desk, args.port,
                        teacher_base=teacher_base) as server:
        print(f'Practice desk {args.desk}: http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
