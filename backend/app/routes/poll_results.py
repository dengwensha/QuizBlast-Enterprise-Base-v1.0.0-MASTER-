"""Scoped owner and read-only display aggregates from persisted accepted votes."""
from datetime import timezone
from hashlib import sha256
from hmac import compare_digest
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from app.services.poll_export import (
    CSV_MEDIA, XLSX_MEDIA, COMPARISON_HEADERS, PollExportError,
    report_rows, comparison_rows, render_csv, render_xlsx,
)


def create_poll_results_router(session_factory, User, PollDefinition,
                               PollSession, PollParticipant, PollVote, authenticate):
    router = APIRouter(tags=['polls'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def aggregate(db, session, definition):
        counts = dict(
            db.query(PollVote.option_index, func.count(PollVote.id))
            .filter(PollVote.session_id == session.id)
            .group_by(PollVote.option_index).all()
        )
        registered = db.query(func.count(PollParticipant.id)).filter(
            PollParticipant.session_id == session.id).scalar() or 0
        total = sum(counts.values())
        options = [
            dict(index=index, label=label, votes=counts.get(index, 0),
                 percent=round(counts.get(index, 0) * 100 / total, 2) if total else 0.0)
            for index, label in enumerate(definition.options)
        ]
        return dict(session_id=session.id, status=session.status,
                    definition_revision=session.definition_revision,
                    question=definition.question, total_votes=total,
                    registered_participants=registered,
                    response_rate_percent=round(total * 100 / registered, 2)
                    if registered else 0.0, options=options)

    @router.get('/polls/{poll_id}/sessions')
    def closed_sessions(poll_id: UUID, limit: int = Query(20, ge=1, le=100),
                        offset: int = Query(0, ge=0, le=1000000),
                        owner_id: int = Depends(owner)):
        """Only closed execution metadata for the authenticated definition owner."""
        with session_factory() as db:
            exists = db.query(PollDefinition.id).filter_by(
                id=poll_id.hex, owner_id=owner_id).first()
            if exists is None:
                raise HTTPException(404, detail='poll_not_found')
            # Explicit scalar projection: never load the invite/display digests.
            rows = db.query(PollSession.id, PollSession.status,
                            PollSession.definition_revision, PollSession.created_at).filter(
                PollSession.poll_id == poll_id.hex,
                PollSession.status == 'closed').order_by(
                PollSession.created_at.desc(), PollSession.id.desc()
            ).offset(offset).limit(limit + 1).all()
            items = []
            for session_id, status, revision, created_at in rows[:limit]:
                if created_at is not None and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                items.append(dict(session_id=session_id, status=status,
                                  definition_revision=revision, created_at=created_at))
            return dict(items=items, has_more=len(rows) > limit)

    @router.get('/poll-sessions/{session_id}/results')
    def results(session_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            session = db.query(PollSession).filter_by(
                id=session_id.hex).with_for_update(read=True).first()
            if session is None:
                raise HTTPException(404, detail='poll_session_not_found')
            definition = db.query(PollDefinition).filter_by(
                id=session.poll_id, owner_id=owner_id).first()
            if definition is None:
                raise HTTPException(404, detail='poll_session_not_found')
            return aggregate(db, session, definition)

    @router.get('/poll-sessions/{session_id}/export')
    def export_results(session_id: UUID, format: Literal['csv', 'xlsx'] = Query('csv'),
                       compare_to: UUID | None = Query(None), owner_id: int = Depends(owner)):
        other_result = other_created_at = None
        with session_factory() as db:
            ids = {session_id.hex}
            if compare_to is not None:
                ids.add(compare_to.hex)
            # Lock in stable ID order regardless of requested A/B order.
            sessions = {row.id: row for row in db.query(PollSession).filter(
                PollSession.id.in_(ids)).order_by(PollSession.id).with_for_update(read=True).all()}
            if len(sessions) != len(ids):
                raise HTTPException(404, detail='poll_session_not_found')
            definitions = {}
            for sid, row in sessions.items():
                definition = db.query(PollDefinition).filter_by(
                    id=row.poll_id, owner_id=owner_id).first()
                if definition is None:
                    raise HTTPException(404, detail='poll_session_not_found')
                definitions[sid] = definition
            if any(row.status != 'closed' for row in sessions.values()):
                raise HTTPException(409, detail='poll_export_requires_closed_session')
            session = sessions[session_id.hex]
            if compare_to is not None:
                other = sessions[compare_to.hex]
                if (session.id == other.id or session.poll_id != other.poll_id
                        or session.definition_revision != other.definition_revision):
                    raise HTTPException(409, detail='poll_export_incompatible_sessions')
                other_result = aggregate(db, other, definitions[other.id])
                other_created_at = other.created_at
            result = aggregate(db, session, definitions[session.id])
            created_at = session.created_at
        try:
            if other_result is None:
                rows = report_rows(result, created_at)
                body = render_xlsx(rows) if format == 'xlsx' else render_csv(rows)
                filename = f'quizblast-poll-{session_id.hex}.{format}'
            else:
                rows = comparison_rows(result, created_at, other_result, other_created_at)
                body = (render_xlsx(rows, COMPARISON_HEADERS, (5, 16), 'Poll comparison')
                        if format == 'xlsx' else render_csv(rows, COMPARISON_HEADERS, (5, 16)))
                filename = f'quizblast-poll-comparison-{session_id.hex}-{compare_to.hex}.{format}'
        except PollExportError as error:
            raise HTTPException(422, detail=str(error)) from error
        return Response(content=body, media_type=XLSX_MEDIA if format == 'xlsx' else CSV_MEDIA,
                        headers={
                            'Content-Disposition': f'attachment; filename="{filename}"',
                            'Cache-Control': 'no-store',
                            'X-Content-Type-Options': 'nosniff',
                        })

    @router.get('/poll-sessions/{session_id}/display-results')
    def display_results(session_id: UUID, authorization: str | None = Header(default=None)):
        # Display bearer credential is never a participant, invite or Host token.
        if not authorization or not authorization.startswith('Bearer '):
            raise HTTPException(401, detail='poll_display_unauthorized')
        key = authorization[7:]
        if len(key) != 43 or not all(char.isalnum() or char in '-_' for char in key):
            raise HTTPException(401, detail='poll_display_unauthorized')
        digest = sha256(key.encode()).hexdigest()
        with session_factory() as db:
            session = db.query(PollSession).filter_by(
                id=session_id.hex).with_for_update(read=True).first()
            if session is None or not session.display_digest or not compare_digest(
                    session.display_digest, digest):
                raise HTTPException(404, detail='poll_display_not_found')
            definition = db.get(PollDefinition, session.poll_id)
            if definition is None:
                raise HTTPException(404, detail='poll_display_not_found')
            return aggregate(db, session, definition)

    return router
