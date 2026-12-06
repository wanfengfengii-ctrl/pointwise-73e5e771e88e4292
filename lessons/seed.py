import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from lessons.catalog import get_edition, init_editions
from lessons.drafts import init_drafts, insert_sample_draft, parse_draft
from lessons.publication import publish_snapshot


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'touch.json'


def seed_lessons(db):
    entries = json.loads(SAMPLE.read_text(encoding='utf-8'))
    inserted_drafts = []
    inserted_editions = []
    with db:
        db.execute('BEGIN IMMEDIATE')
        for entry in entries:
            draft = parse_draft(entry['draft'])
            edition_id = entry['edition_id']
            if insert_sample_draft(db, draft):
                inserted_drafts.append(draft.draft_id)
            try:
                existing = get_edition(db, edition_id)
            except KeyError:
                publish_snapshot(db, draft, edition_id)
                inserted_editions.append(edition_id)
            else:
                if existing.draft_id != draft.draft_id:
                    raise FileExistsError('sample_edition_number_in_use')
    return {'status': 'seeded', 'drafts': inserted_drafts, 'editions': inserted_editions}


def main():
    parser = argparse.ArgumentParser(description='Initialize classroom sample lessons')
    parser.add_argument('--db', required=True)
    args = parser.parse_args()
    with closing(sqlite3.connect(args.db)) as db:
        init_drafts(db)
        init_editions(db)
        print(json.dumps(seed_lessons(db), ensure_ascii=False))


if __name__ == '__main__':
    main()
