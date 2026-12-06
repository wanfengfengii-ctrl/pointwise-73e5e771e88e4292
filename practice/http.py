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

        return {
            '/load': partial(load_offer, db, self.server.desk_id),
            '/reveal': send_reveal,
            '/result': partial(_read_result, db),
            '/surrender': send_surrender,
        }


def serve_practice(db_path, desk_id, port=8081):
    with open_database(db_path) as db:
        init_loaded_offers(db)
        init_local_results(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), PracticeRequestHandler)
    server.db_path = db_path
    server.desk_id = desk_id
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the classroom practice desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--desk', default='desk-a')
    parser.add_argument('--port', type=int, default=8081)
    args = parser.parse_args()
    with serve_practice(args.db, args.desk, args.port) as server:
        print(f'Practice desk {args.desk}: http://127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
