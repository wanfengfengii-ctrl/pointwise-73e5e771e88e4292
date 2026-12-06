import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Edition:
    edition_id: str
    draft_id: str
    title: str
    answers: list[str]
    correct: str
    hints: dict


def init_editions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS editions (
        edition_id TEXT PRIMARY KEY, document TEXT NOT NULL
    )''')


def store_edition(db, edition):
    row = db.execute('SELECT document FROM editions WHERE edition_id = ?',
                     (edition.edition_id,)).fetchone()
    if row is not None:
        if Edition(**json.loads(row[0])) != edition:
            raise FileExistsError('edition_already_frozen')
        return edition
    db.execute('INSERT INTO editions VALUES (?, ?)',
               (edition.edition_id, json.dumps(asdict(edition), ensure_ascii=False)))
    return edition


def get_edition(db, edition_id):
    row = db.execute('SELECT document FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
    if row is None:
        raise KeyError('edition_not_found')
    return Edition(**json.loads(row[0]))
