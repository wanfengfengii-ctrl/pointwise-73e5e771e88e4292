import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class LessonDraft:
    draft_id: str
    title: str
    answers: list[str]
    correct: str
    hints: dict


def init_drafts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS drafts (
        draft_id TEXT PRIMARY KEY, document TEXT NOT NULL
    )''')


def parse_draft(document):
    fields = {'draft_id', 'title', 'answers', 'correct', 'hints'}
    if not isinstance(document, dict) or set(document) != fields:
        raise ValueError('invalid_draft_fields')
    draft = LessonDraft(**document)
    if any(not isinstance(value, str) or not value.strip()
           for value in (draft.draft_id, draft.title, draft.correct)):
        raise ValueError('invalid_draft_text')
    if not isinstance(draft.answers, list) or not isinstance(draft.hints, dict):
        raise ValueError('invalid_draft_content')
    return draft


def get_draft(db, draft_id):
    row = db.execute('SELECT document FROM drafts WHERE draft_id = ?', (draft_id,)).fetchone()
    if row is None:
        raise KeyError('draft_not_found')
    return LessonDraft(**json.loads(row[0]))


def save_draft(db, draft):
    parsed = parse_draft(draft)
    with db:
        db.execute('''INSERT INTO drafts VALUES (?, ?)
            ON CONFLICT(draft_id) DO UPDATE SET document = excluded.document''',
            (parsed.draft_id, json.dumps(asdict(parsed), ensure_ascii=False)))
    return parsed


def insert_sample_draft(db, draft):
    cursor = db.execute('''INSERT INTO drafts VALUES (?, ?)
        ON CONFLICT(draft_id) DO NOTHING''',
        (draft.draft_id, json.dumps(asdict(draft), ensure_ascii=False)))
    return cursor.rowcount == 1
