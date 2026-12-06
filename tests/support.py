import json
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from unittest import TestCase

from practice.http import serve_practice
from teacher.http import PracticeClient, serve_teacher


def exchange(port, path, body):
    connection = HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        connection.request('POST', path, body, {'Content-Type': 'application/json'})
        with connection.getresponse() as reply:
            return reply.status, reply.read()
    finally:
        connection.close()


def post(port, path, **params):
    status, body = exchange(port, path, json.dumps(params, ensure_ascii=False).encode('utf-8'))
    return status, json.loads(body)


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.port = server.server_port
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('HTTP service did not stop')


@dataclass
class HeldRequest:
    arrived: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)


@dataclass
class DroppedReply:
    remote: tuple[int, bytes] | None = None


class RelayHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_POST(self):
        relay = self.server.relay
        body = self.rfile.read(int(self.headers['Content-Length']))
        with relay.lock:
            hold = relay.held.pop(self.path, None)
            drop = relay.dropped.pop(self.path, None)
        if hold is not None:
            hold.arrived.set()
            if not hold.release.wait(10):
                self.send_error(504)
                return
        try:
            status, result = exchange(relay.target, self.path, body)
        except (OSError, HTTPException):
            self.send_error(502)
            return
        if drop is not None:
            drop.remote = (status, result)
            self.close_connection = True
            return
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(result)))
        self.end_headers()
        self.wfile.write(result)


class Relay:
    def __init__(self, target):
        self.target = target
        self.lock = Lock()
        self.held = {}
        self.dropped = {}
        server = ThreadingHTTPServer(('127.0.0.1', 0), RelayHandler)
        server.relay = self
        self.running = RunningServer(server)
        self.port = self.running.port

    @contextmanager
    def hold(self, path):
        holder = HeldRequest()
        with self.lock:
            self.held[path] = holder
        try:
            yield holder
        finally:
            holder.release.set()
            with self.lock:
                self.held.pop(path, None)

    def drop_next(self, path):
        receipt = DroppedReply()
        with self.lock:
            self.dropped[path] = receipt
        return receipt


class ClassroomTest(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='qingt-ing-')))
        self.teacher_path = directory / 'teacher.sqlite'
        self.practice_path = directory / 'practice.sqlite'
        self.desk = 'desk-a'
        self.teacher = None
        self.practice = RunningServer(serve_practice(self.practice_path, self.desk, 0))
        self.addCleanup(self.stop_practice)
        self.relay = Relay(self.practice.port)
        self.addCleanup(self.relay.running.close)
        self.addCleanup(self.stop_teacher)
        self.open_teacher()
        self.t('/seed')

    def stop_teacher(self):
        if self.teacher is not None:
            self.teacher.close()
            self.teacher = None

    def stop_practice(self):
        if self.practice is not None:
            self.practice.close()
            self.practice = None

    def open_teacher(self):
        client = PracticeClient(self.desk, self.relay.port)
        self.teacher = RunningServer(serve_teacher(self.teacher_path, client, 0))
        # 练习台作为校对确认入口时，需要一条直达教师台的 HTTP 通道；
        # 教师台 -> 练习台仍统一经过 relay，便于断联/丢应答演练。
        self.practice.server.teacher_base = f'http://127.0.0.1:{self.teacher.port}'

    def restart(self):
        self.stop_teacher()
        self.stop_practice()
        self.practice = RunningServer(serve_practice(self.practice_path, self.desk, 0))
        self.relay.target = self.practice.port
        self.open_teacher()

    def _call(self, port, path, expect, params):
        status, document = post(port, path, **params)
        self.assertEqual(status, expect, (path, document))
        return document

    def t(self, path, expect=200, **params):
        return self._call(self.teacher.port, path, expect, params)

    def p(self, path, expect=200, **params):
        return self._call(self.relay.port, path, expect, params)

    def start(self, attempt_id='t1', edition_id='touch-v1', learner_id='learner-1'):
        return self.t('/start', attempt_id=attempt_id, learner_id=learner_id, edition_id=edition_id)

    def issue_and_load(self, options, attempt_id='t1', offer_id='o1'):
        ticket = self.t('/issue', attempt_id=attempt_id, offer_id=offer_id,
                        desk_id=self.desk, options=options)['ticket']
        return ticket, self.p('/load', ticket=ticket)

    def dropped_document(self, reply):
        self.assertIsNotNone(reply.remote)
        status, body = reply.remote
        self.assertEqual(status, 200, body)
        return json.loads(body)


def scenario(case_id, input, expected, actual, downstream_expected, downstream_actual,
             code_paths, oracle):
    record = dict(case_id=case_id, input=input, expected=expected, actual=actual,
                  downstream_expected=downstream_expected, downstream_actual=downstream_actual,
                  code_paths=code_paths, oracle=oracle)
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, separators=(',', ':')), flush=True)
