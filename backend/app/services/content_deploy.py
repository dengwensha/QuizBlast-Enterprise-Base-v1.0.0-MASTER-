"""Opt-in, fail-closed, idempotent first-collection publisher.

No default startup writes. Only QB_PUBLISH_INITIAL_CONTENT=publish-v1 enables it.
"""
import os

from app.services.content_seed import (
    load_initial_sets, validate_initial_sets, publish_initial_sets,
    EDUCATION_FILE, validate_education_sets, publish_education_sets,
)


def publish_if_requested(db, Quiz, Question, PublishedQuizSet, *, flag=None):
    flag = os.environ.get("QB_PUBLISH_INITIAL_CONTENT", "") if flag is None else flag
    if flag == "publish-education-v1":
        return _publish_education_if_requested(db, Quiz, Question, PublishedQuizSet)
    if flag != "publish-v1":
        return "disabled"

    data = load_initial_sets()
    expected = validate_initial_sets(data)
    slugs = [item["slug"] for item in data["sets"]]
    # Check all catalog rows, including unpublished drafts; never overwrite.
    existing = db.query(PublishedQuizSet).filter(
        PublishedQuizSet.slug.in_(slugs)
    ).all()
    if existing:
        if len(existing) != len(slugs):
            raise RuntimeError("partial_initial_catalog_requires_manual_review")
        for record in existing:
            quiz = db.get(Quiz, record.quiz_id)
            if (not record.is_published or quiz is None or
                    quiz.owner_email is not None or
                    len(quiz.questions) != 6 or record.version != 1):
                raise RuntimeError("initial_catalog_differs_requires_manual_review")
        return "already_published"

    summary = publish_initial_sets(
        db, data, Quiz, Question, PublishedQuizSet
    )
    if summary != expected:
        raise RuntimeError("unexpected_initial_catalog_summary")
    # Caller owns the transaction and must commit.
    return "published"


def _publish_education_if_requested(db, Quiz, Question, PublishedQuizSet):
    data = load_initial_sets(EDUCATION_FILE)
    expected = validate_education_sets(data)
    items = {item["slug"]: item for item in data["sets"]}
    existing = db.query(PublishedQuizSet).filter(PublishedQuizSet.slug.in_(items)).all()
    if existing:
        if len(existing) != len(items):
            raise RuntimeError("partial_education_catalog_requires_manual_review")
        for record in existing:
            item = items[record.slug]
            quiz = db.get(Quiz, record.quiz_id)
            if (not record.is_published or quiz is None or quiz.owner_email is not None
                    or quiz.title != item["title"] or len(quiz.questions) != 10 or record.version != 1
                    or any(getattr(record, key) != item[key] for key in
                           ("collection", "stage", "grade", "subject", "school_topic"))):
                raise RuntimeError("education_catalog_differs_requires_manual_review")
        return "already_published"
    summary = publish_education_sets(db, data, Quiz, Question, PublishedQuizSet)
    if summary != expected:
        raise RuntimeError("unexpected_education_catalog_summary")
    return "published"
