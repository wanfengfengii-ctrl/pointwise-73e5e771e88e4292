"""双端之间的 HTTP 交接客户端。

教师台 -> 练习台：装载件转交、本端状态核对、确认时的条件冻结（attest）。
练习台 -> 教师台：当确认从练习台发起时，把同一确认规范化后转发给教师台
（教师台是定卷与正式答卷的唯一登记处）。

传输层失败（断联、对端关闭、应答丢失）统一表现为 ``None``，由调用方按
“结局未明”落 202 台账；对端明确回了 4xx/5xx 则抛 :class:`PeerHttpError`，
由业务层映射成 409/422/404。
"""

import json
import urllib.error
from http.client import HTTPException
from urllib.request import ProxyHandler, Request, build_opener


class PeerHttpError(Exception):
    def __init__(self, status, document):
        self.status = status
        self.document = document if isinstance(document, dict) else {}
        super().__init__(self.document.get('error') or f'peer_http_{status}')


def post_json(base, path, body, timeout=3):
    """返回 ``(http_status, document)``；传输结局不明时返回 ``None``。"""
    if not base:
        return None
    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    request = Request(base.rstrip('/') + path, data=data,
                      headers={'Content-Type': 'application/json'})
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read() or b''
        try:
            document = json.loads(raw.decode('utf-8'))
        except (ValueError, RecursionError):
            document = {}
        raise PeerHttpError(exc.code, document) from exc
    except (OSError, HTTPException, ValueError, RecursionError):
        return None
    try:
        document = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    return status, document


class PracticeReviewPeer:
    """教师台侧使用的练习台校对通道（与 teacher.http.PracticeClient 同基址）。"""

    def __init__(self, base, desk_id=None, timeout=3):
        self.base = base
        self.desk_id = desk_id
        self.timeout = timeout

    def _call(self, path, body):
        outcome = post_json(self.base, path, body, self.timeout)
        if outcome is None:
            return None
        status, document = outcome
        if status >= 400:
            raise PeerHttpError(status, document)
        return document

    def review_load(self, packet):
        return self._call('/review/load', {'load': packet})

    def review_status(self, attempt_id):
        return self._call('/review/status', {'attempt_id': attempt_id})

    def review_attest(self, document):
        return self._call('/review/attest', document)


class TeacherReviewPeer:
    """练习台侧使用的教师台确认转发通道。"""

    def __init__(self, base, timeout=5):
        self.base = base
        self.timeout = timeout

    def confirm(self, payload):
        return post_json(self.base, '/review/confirm', payload, self.timeout)
