from dataclasses import asdict

from lessons.catalog import Edition, store_edition
from lessons.drafts import get_draft
from lessons.validation import check_publication


def publish_snapshot(db, draft, edition_id):
    proof = check_publication(draft)
    edition = Edition(edition_id, draft.draft_id, draft.title, proof.answers,
                      draft.correct, proof.hints)
    store_edition(db, edition)
    return {'status': 'published', 'edition': asdict(edition), 'proof': asdict(proof)}


def publish(db, draft_id, edition_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        return publish_snapshot(db, get_draft(db, draft_id), edition_id)
