"""SURVEY-03A: isolated invitation, immutable session snapshot, anonymous identity.

No survey answer or completion operations; no Live Poll or Event dependency.
"""
from base64 import urlsafe_b64encode
from hashlib import sha256
from hmac import compare_digest, new as hmac_new
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from app.services.poll_client_ip import poll_client_address


class SurveyJoinRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    join_key: str = Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]{43}$')



class RotateInviteRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    # Digest is a non-secret optimistic concurrency marker, not an auth token.
    expected_invite_digest: str = Field(min_length=64, max_length=64,
                                        pattern=r'^[0-9a-f]{64}
    router = APIRouter(tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def invited(db, invite):
        if not invite or len(invite) != 43 or not all(
                c.isalnum() or c in '-_' for c in invite):
            raise HTTPException(404, detail='survey_invite_not_found')
        session = db.query(SurveySession).filter_by(
            invite_digest=sha256(invite.encode()).hexdigest()).first()
        if session is None or session.status != 'open':
            raise HTTPException(404, detail='survey_invite_not_found')
        return session

    def scoped_participant(db, session_id, authorization):
        if not authorization or not authorization.startswith('Bearer '):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        token = authorization[7:]
        if len(token) != 43 or not all(c.isalnum() or c in '-_' for c in token):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        participant = db.query(SurveyParticipant).filter_by(
            session_id=session_id, token_digest=sha256(token.encode()).hexdigest()
        ).first()
        if participant is None:
            raise HTTPException(401, detail='survey_participant_unauthorized')
        return participant

    @router.post('/surveys/{form_id}/sessions', status_code=201)
    def open_session(form_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).with_for_update().first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            questions = (db.query(SurveyQuestion).filter_by(form_id=form.id)
                         .order_by(SurveyQuestion.position).all())
            if not questions or len(questions) > 100:
                raise HTTPException(409, detail='survey_definition_invalid')
            snapshot = {
                'title': form.title,
                'questions': [
                    dict(id=q.id, position=q.position, question=q.question,
                         options=q.options)
                    for q in questions
                ],
            }
            invite, display_key = token_urlsafe(32), token_urlsafe(32)
            session = SurveySession(
                form_id=form.id, form_revision=form.revision,
                snapshot=snapshot,
                invite_digest=sha256(invite.encode()).hexdigest(),
                display_digest=sha256(display_key.encode()).hexdigest(),
                status='open',
            )
            db.add(session)
            db.flush()
            db.add_all([
                SurveySessionQuestion(
                    session_id=session.id, question_id=q.id, option_count=len(q.options))
                for q in questions
            ])
            db.commit()
            return dict(session_id=session.id, status='open',
                        form_revision=session.form_revision,
                        invite=invite, display_key=display_key)

    @router.get('/surveys/{form_id}/sessions')
    def owner_sessions(form_id: UUID, owner_id: int = Depends(owner)):
        """Host F5 recovery: list owned sessions without exposing capabilities."""
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            rows = (db.query(SurveySession)
                    .filter_by(form_id=form.id)
                    .order_by(SurveySession.opened_at.desc(), SurveySession.id.desc())
                    .limit(100).all())
            return dict(items=[
                dict(session_id=s.id, form_id=s.form_id, status=s.status,
                     form_revision=s.form_revision, opened_at=s.opened_at,
                     invite_digest=s.invite_digest)
                for s in rows])

    @router.post('/survey-sessions/{session_id}/rotate-invite')
    def rotate_invite(session_id: UUID, data: RotateInviteRequest,
                      owner_id: int = Depends(owner)):
        """Explicit owner action: old QR invalidated; existing participants remain."""
        with session_factory() as db:
            # Serialize rotation, join, and close on the same session row.
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_closed')
            if not compare_digest(session.invite_digest, data.expected_invite_digest):
                raise HTTPException(409, detail='survey_invite_changed')
            invite = token_urlsafe(32)
            session.invite_digest = sha256(invite.encode()).hexdigest()
            db.commit()
            return dict(session_id=session.id, status=session.status,
                        invite=invite, invite_digest=session.invite_digest,
                        previous_invite_invalidated=True,
                        existing_participants_preserved=True)

    @router.get('/survey-invites/{invite}')
    def public_survey(invite: str):
        with session_factory() as db:
            session = invited(db, invite)
            return dict(session_id=session.id, status=session.status,
                        title=session.snapshot['title'],
                        questions=session.snapshot['questions'])

    @router.post('/survey-invites/{invite}/join')
    def join(invite: str, data: SurveyJoinRequest, request: Request):
        with session_factory() as db:
            # Serialize join against close on the authoritative session.
            session = db.query(SurveySession).filter_by(
                invite_digest=sha256(invite.encode()).hexdigest()
            ).with_for_update().first() if len(invite) == 43 else None
            if session is None or session.status != 'open':
                raise HTTPException(404, detail='survey_invite_not_found')

            join_digest = sha256(data.join_key.encode()).hexdigest()
            # Domain-separated from Live Poll participant bearer token.
            message = ('survey:' + session.id + ':' + data.join_key).encode()
            credential = urlsafe_b64encode(
                hmac_new(secret_key.encode(), message, 'sha256').digest()
            ).decode().rstrip('=')
            token_digest = sha256(credential.encode()).hexdigest()
            participant = db.query(SurveyParticipant).filter_by(
                session_id=session.id, join_key_digest=join_digest).first()
            if participant is None:
                client_ip = poll_client_address(request)
                join_limiter.enforce(
                    f'survey-join:{client_ip}:{session.id}',
                    max_new_joins_per_ip,
                )
                participant = SurveyParticipant(
                    session_id=session.id, join_key_digest=join_digest,
                    token_digest=token_digest)
                db.add(participant)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    participant = db.query(SurveyParticipant).filter_by(
                        session_id=session.id, join_key_digest=join_digest).first()
                    if participant is None:
                        raise
            if not compare_digest(participant.token_digest, token_digest):
                raise HTTPException(409, detail='survey_join_identity_conflict')
            return dict(session_id=session.id, participant_id=participant.id,
                        participant_token=credential)

    @router.get('/survey-sessions/{session_id}/me')
    def my_state(session_id: UUID, authorization: str | None = Header(default=None)):
        with session_factory() as db:
            participant = scoped_participant(db, session_id.hex, authorization)
            session = db.get(SurveySession, session_id.hex)
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            return dict(session_id=session.id, participant_id=participant.id,
                        status=session.status, title=session.snapshot['title'],
                        questions=session.snapshot['questions'],
                        completed=participant.completed_at is not None,
                        answers=[])

    @router.post('/survey-sessions/{session_id}/close')
    def close_session(session_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status == 'closed':
                # Idempotent owner retry after a lost/timeout response.
                return dict(session_id=session.id, status='closed')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_invalid_state')
            from datetime import datetime, timezone
            session.status = 'closed'
            session.closed_at = datetime.now(timezone.utc)
            db.commit()
            return dict(session_id=session.id, status='closed')

    return router
)


def create_survey_invite_router(session_factory, User, SurveyForm,
                                SurveyQuestion, SurveySession, SurveyParticipant,
                                SurveySessionQuestion, authenticate, secret_key, join_limiter,
                                max_new_joins_per_ip):
    router = APIRouter(tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def invited(db, invite):
        if not invite or len(invite) != 43 or not all(
                c.isalnum() or c in '-_' for c in invite):
            raise HTTPException(404, detail='survey_invite_not_found')
        session = db.query(SurveySession).filter_by(
            invite_digest=sha256(invite.encode()).hexdigest()).first()
        if session is None or session.status != 'open':
            raise HTTPException(404, detail='survey_invite_not_found')
        return session

    def scoped_participant(db, session_id, authorization):
        if not authorization or not authorization.startswith('Bearer '):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        token = authorization[7:]
        if len(token) != 43 or not all(c.isalnum() or c in '-_' for c in token):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        participant = db.query(SurveyParticipant).filter_by(
            session_id=session_id, token_digest=sha256(token.encode()).hexdigest()
        ).first()
        if participant is None:
            raise HTTPException(401, detail='survey_participant_unauthorized')
        return participant

    @router.post('/surveys/{form_id}/sessions', status_code=201)
    def open_session(form_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).with_for_update().first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            questions = (db.query(SurveyQuestion).filter_by(form_id=form.id)
                         .order_by(SurveyQuestion.position).all())
            if not questions or len(questions) > 100:
                raise HTTPException(409, detail='survey_definition_invalid')
            snapshot = {
                'title': form.title,
                'questions': [
                    dict(id=q.id, position=q.position, question=q.question,
                         options=q.options)
                    for q in questions
                ],
            }
            invite, display_key = token_urlsafe(32), token_urlsafe(32)
            session = SurveySession(
                form_id=form.id, form_revision=form.revision,
                snapshot=snapshot,
                invite_digest=sha256(invite.encode()).hexdigest(),
                display_digest=sha256(display_key.encode()).hexdigest(),
                status='open',
            )
            db.add(session)
            db.flush()
            db.add_all([
                SurveySessionQuestion(
                    session_id=session.id, question_id=q.id, option_count=len(q.options))
                for q in questions
            ])
            db.commit()
            return dict(session_id=session.id, status='open',
                        form_revision=session.form_revision,
                        invite=invite, display_key=display_key)

    @router.get('/survey-invites/{invite}')
    def public_survey(invite: str):
        with session_factory() as db:
            session = invited(db, invite)
            return dict(session_id=session.id, status=session.status,
                        title=session.snapshot['title'],
                        questions=session.snapshot['questions'])

    @router.post('/survey-invites/{invite}/join')
    def join(invite: str, data: SurveyJoinRequest, request: Request):
        with session_factory() as db:
            # Serialize join against close on the authoritative session.
            session = db.query(SurveySession).filter_by(
                invite_digest=sha256(invite.encode()).hexdigest()
            ).with_for_update().first() if len(invite) == 43 else None
            if session is None or session.status != 'open':
                raise HTTPException(404, detail='survey_invite_not_found')

            join_digest = sha256(data.join_key.encode()).hexdigest()
            # Domain-separated from Live Poll participant bearer token.
            message = ('survey:' + session.id + ':' + data.join_key).encode()
            credential = urlsafe_b64encode(
                hmac_new(secret_key.encode(), message, 'sha256').digest()
            ).decode().rstrip('=')
            token_digest = sha256(credential.encode()).hexdigest()
            participant = db.query(SurveyParticipant).filter_by(
                session_id=session.id, join_key_digest=join_digest).first()
            if participant is None:
                client_ip = poll_client_address(request)
                join_limiter.enforce(
                    f'survey-join:{client_ip}:{session.id}',
                    max_new_joins_per_ip,
                )
                participant = SurveyParticipant(
                    session_id=session.id, join_key_digest=join_digest,
                    token_digest=token_digest)
                db.add(participant)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    participant = db.query(SurveyParticipant).filter_by(
                        session_id=session.id, join_key_digest=join_digest).first()
                    if participant is None:
                        raise
            if not compare_digest(participant.token_digest, token_digest):
                raise HTTPException(409, detail='survey_join_identity_conflict')
            return dict(session_id=session.id, participant_id=participant.id,
                        participant_token=credential)

    @router.get('/survey-sessions/{session_id}/me')
    def my_state(session_id: UUID, authorization: str | None = Header(default=None)):
        with session_factory() as db:
            participant = scoped_participant(db, session_id.hex, authorization)
            session = db.get(SurveySession, session_id.hex)
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            return dict(session_id=session.id, participant_id=participant.id,
                        status=session.status, title=session.snapshot['title'],
                        questions=session.snapshot['questions'],
                        completed=participant.completed_at is not None,
                        answers=[])

    @router.post('/survey-sessions/{session_id}/close')
    def close_session(session_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status == 'closed':
                # Idempotent owner retry after a lost/timeout response.
                return dict(session_id=session.id, status='closed')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_invalid_state')
            from datetime import datetime, timezone
            session.status = 'closed'
            session.closed_at = datetime.now(timezone.utc)
            db.commit()
            return dict(session_id=session.id, status='closed')

    return router
)


def create_survey_invite_router(session_factory, User, SurveyForm,
                                SurveyQuestion, SurveySession, SurveyParticipant,
                                SurveySessionQuestion, authenticate, secret_key, join_limiter,
                                max_new_joins_per_ip):
    router = APIRouter(tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def invited(db, invite):
        if not invite or len(invite) != 43 or not all(
                c.isalnum() or c in '-_' for c in invite):
            raise HTTPException(404, detail='survey_invite_not_found')
        session = db.query(SurveySession).filter_by(
            invite_digest=sha256(invite.encode()).hexdigest()).first()
        if session is None or session.status != 'open':
            raise HTTPException(404, detail='survey_invite_not_found')
        return session

    def scoped_participant(db, session_id, authorization):
        if not authorization or not authorization.startswith('Bearer '):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        token = authorization[7:]
        if len(token) != 43 or not all(c.isalnum() or c in '-_' for c in token):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        participant = db.query(SurveyParticipant).filter_by(
            session_id=session_id, token_digest=sha256(token.encode()).hexdigest()
        ).first()
        if participant is None:
            raise HTTPException(401, detail='survey_participant_unauthorized')
        return participant

    @router.post('/surveys/{form_id}/sessions', status_code=201)
    def open_session(form_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).with_for_update().first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            questions = (db.query(SurveyQuestion).filter_by(form_id=form.id)
                         .order_by(SurveyQuestion.position).all())
            if not questions or len(questions) > 100:
                raise HTTPException(409, detail='survey_definition_invalid')
            snapshot = {
                'title': form.title,
                'questions': [
                    dict(id=q.id, position=q.position, question=q.question,
                         options=q.options)
                    for q in questions
                ],
            }
            invite, display_key = token_urlsafe(32), token_urlsafe(32)
            session = SurveySession(
                form_id=form.id, form_revision=form.revision,
                snapshot=snapshot,
                invite_digest=sha256(invite.encode()).hexdigest(),
                display_digest=sha256(display_key.encode()).hexdigest(),
                status='open',
            )
            db.add(session)
            db.flush()
            db.add_all([
                SurveySessionQuestion(
                    session_id=session.id, question_id=q.id, option_count=len(q.options))
                for q in questions
            ])
            db.commit()
            return dict(session_id=session.id, status='open',
                        form_revision=session.form_revision,
                        invite=invite, display_key=display_key)

    @router.get('/surveys/{form_id}/sessions')
    def owner_sessions(form_id: UUID, owner_id: int = Depends(owner)):
        """Host F5 recovery: list owned sessions without exposing capabilities."""
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            rows = (db.query(SurveySession)
                    .filter_by(form_id=form.id)
                    .order_by(SurveySession.opened_at.desc(), SurveySession.id.desc())
                    .limit(100).all())
            return dict(items=[
                dict(session_id=s.id, form_id=s.form_id, status=s.status,
                     form_revision=s.form_revision, opened_at=s.opened_at,
                     invite_digest=s.invite_digest)
                for s in rows])

    @router.post('/survey-sessions/{session_id}/rotate-invite')
    def rotate_invite(session_id: UUID, data: RotateInviteRequest,
                      owner_id: int = Depends(owner)):
        """Explicit owner action: old QR invalidated; existing participants remain."""
        with session_factory() as db:
            # Serialize rotation, join, and close on the same session row.
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_closed')
            if not compare_digest(session.invite_digest, data.expected_invite_digest):
                raise HTTPException(409, detail='survey_invite_changed')
            invite = token_urlsafe(32)
            session.invite_digest = sha256(invite.encode()).hexdigest()
            db.commit()
            return dict(session_id=session.id, status=session.status,
                        invite=invite, invite_digest=session.invite_digest,
                        previous_invite_invalidated=True,
                        existing_participants_preserved=True)

    @router.get('/survey-invites/{invite}')
    def public_survey(invite: str):
        with session_factory() as db:
            session = invited(db, invite)
            return dict(session_id=session.id, status=session.status,
                        title=session.snapshot['title'],
                        questions=session.snapshot['questions'])

    @router.post('/survey-invites/{invite}/join')
    def join(invite: str, data: SurveyJoinRequest, request: Request):
        with session_factory() as db:
            # Serialize join against close on the authoritative session.
            session = db.query(SurveySession).filter_by(
                invite_digest=sha256(invite.encode()).hexdigest()
            ).with_for_update().first() if len(invite) == 43 else None
            if session is None or session.status != 'open':
                raise HTTPException(404, detail='survey_invite_not_found')

            join_digest = sha256(data.join_key.encode()).hexdigest()
            # Domain-separated from Live Poll participant bearer token.
            message = ('survey:' + session.id + ':' + data.join_key).encode()
            credential = urlsafe_b64encode(
                hmac_new(secret_key.encode(), message, 'sha256').digest()
            ).decode().rstrip('=')
            token_digest = sha256(credential.encode()).hexdigest()
            participant = db.query(SurveyParticipant).filter_by(
                session_id=session.id, join_key_digest=join_digest).first()
            if participant is None:
                client_ip = poll_client_address(request)
                join_limiter.enforce(
                    f'survey-join:{client_ip}:{session.id}',
                    max_new_joins_per_ip,
                )
                participant = SurveyParticipant(
                    session_id=session.id, join_key_digest=join_digest,
                    token_digest=token_digest)
                db.add(participant)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    participant = db.query(SurveyParticipant).filter_by(
                        session_id=session.id, join_key_digest=join_digest).first()
                    if participant is None:
                        raise
            if not compare_digest(participant.token_digest, token_digest):
                raise HTTPException(409, detail='survey_join_identity_conflict')
            return dict(session_id=session.id, participant_id=participant.id,
                        participant_token=credential)

    @router.get('/survey-sessions/{session_id}/me')
    def my_state(session_id: UUID, authorization: str | None = Header(default=None)):
        with session_factory() as db:
            participant = scoped_participant(db, session_id.hex, authorization)
            session = db.get(SurveySession, session_id.hex)
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            return dict(session_id=session.id, participant_id=participant.id,
                        status=session.status, title=session.snapshot['title'],
                        questions=session.snapshot['questions'],
                        completed=participant.completed_at is not None,
                        answers=[])

    @router.post('/survey-sessions/{session_id}/close')
    def close_session(session_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status == 'closed':
                # Idempotent owner retry after a lost/timeout response.
                return dict(session_id=session.id, status='closed')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_invalid_state')
            from datetime import datetime, timezone
            session.status = 'closed'
            session.closed_at = datetime.now(timezone.utc)
            db.commit()
            return dict(session_id=session.id, status='closed')

    return router
)


def create_survey_invite_router(session_factory, User, SurveyForm,
                                SurveyQuestion, SurveySession, SurveyParticipant,
                                SurveySessionQuestion, authenticate, secret_key, join_limiter,
                                max_new_joins_per_ip):
    router = APIRouter(tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def invited(db, invite):
        if not invite or len(invite) != 43 or not all(
                c.isalnum() or c in '-_' for c in invite):
            raise HTTPException(404, detail='survey_invite_not_found')
        session = db.query(SurveySession).filter_by(
            invite_digest=sha256(invite.encode()).hexdigest()).first()
        if session is None or session.status != 'open':
            raise HTTPException(404, detail='survey_invite_not_found')
        return session

    def scoped_participant(db, session_id, authorization):
        if not authorization or not authorization.startswith('Bearer '):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        token = authorization[7:]
        if len(token) != 43 or not all(c.isalnum() or c in '-_' for c in token):
            raise HTTPException(401, detail='survey_participant_unauthorized')
        participant = db.query(SurveyParticipant).filter_by(
            session_id=session_id, token_digest=sha256(token.encode()).hexdigest()
        ).first()
        if participant is None:
            raise HTTPException(401, detail='survey_participant_unauthorized')
        return participant

    @router.post('/surveys/{form_id}/sessions', status_code=201)
    def open_session(form_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).with_for_update().first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            questions = (db.query(SurveyQuestion).filter_by(form_id=form.id)
                         .order_by(SurveyQuestion.position).all())
            if not questions or len(questions) > 100:
                raise HTTPException(409, detail='survey_definition_invalid')
            snapshot = {
                'title': form.title,
                'questions': [
                    dict(id=q.id, position=q.position, question=q.question,
                         options=q.options)
                    for q in questions
                ],
            }
            invite, display_key = token_urlsafe(32), token_urlsafe(32)
            session = SurveySession(
                form_id=form.id, form_revision=form.revision,
                snapshot=snapshot,
                invite_digest=sha256(invite.encode()).hexdigest(),
                display_digest=sha256(display_key.encode()).hexdigest(),
                status='open',
            )
            db.add(session)
            db.flush()
            db.add_all([
                SurveySessionQuestion(
                    session_id=session.id, question_id=q.id, option_count=len(q.options))
                for q in questions
            ])
            db.commit()
            return dict(session_id=session.id, status='open',
                        form_revision=session.form_revision,
                        invite=invite, display_key=display_key)

    @router.get('/survey-invites/{invite}')
    def public_survey(invite: str):
        with session_factory() as db:
            session = invited(db, invite)
            return dict(session_id=session.id, status=session.status,
                        title=session.snapshot['title'],
                        questions=session.snapshot['questions'])

    @router.post('/survey-invites/{invite}/join')
    def join(invite: str, data: SurveyJoinRequest, request: Request):
        with session_factory() as db:
            # Serialize join against close on the authoritative session.
            session = db.query(SurveySession).filter_by(
                invite_digest=sha256(invite.encode()).hexdigest()
            ).with_for_update().first() if len(invite) == 43 else None
            if session is None or session.status != 'open':
                raise HTTPException(404, detail='survey_invite_not_found')

            join_digest = sha256(data.join_key.encode()).hexdigest()
            # Domain-separated from Live Poll participant bearer token.
            message = ('survey:' + session.id + ':' + data.join_key).encode()
            credential = urlsafe_b64encode(
                hmac_new(secret_key.encode(), message, 'sha256').digest()
            ).decode().rstrip('=')
            token_digest = sha256(credential.encode()).hexdigest()
            participant = db.query(SurveyParticipant).filter_by(
                session_id=session.id, join_key_digest=join_digest).first()
            if participant is None:
                client_ip = poll_client_address(request)
                join_limiter.enforce(
                    f'survey-join:{client_ip}:{session.id}',
                    max_new_joins_per_ip,
                )
                participant = SurveyParticipant(
                    session_id=session.id, join_key_digest=join_digest,
                    token_digest=token_digest)
                db.add(participant)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    participant = db.query(SurveyParticipant).filter_by(
                        session_id=session.id, join_key_digest=join_digest).first()
                    if participant is None:
                        raise
            if not compare_digest(participant.token_digest, token_digest):
                raise HTTPException(409, detail='survey_join_identity_conflict')
            return dict(session_id=session.id, participant_id=participant.id,
                        participant_token=credential)

    @router.get('/survey-sessions/{session_id}/me')
    def my_state(session_id: UUID, authorization: str | None = Header(default=None)):
        with session_factory() as db:
            participant = scoped_participant(db, session_id.hex, authorization)
            session = db.get(SurveySession, session_id.hex)
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            return dict(session_id=session.id, participant_id=participant.id,
                        status=session.status, title=session.snapshot['title'],
                        questions=session.snapshot['questions'],
                        completed=participant.completed_at is not None,
                        answers=[])

    @router.post('/survey-sessions/{session_id}/close')
    def close_session(session_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            session = db.query(SurveySession).filter_by(
                id=session_id.hex).with_for_update().first()
            if session is None:
                raise HTTPException(404, detail='survey_session_not_found')
            form = db.query(SurveyForm).filter_by(
                id=session.form_id, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_session_not_found')
            if session.status == 'closed':
                # Idempotent owner retry after a lost/timeout response.
                return dict(session_id=session.id, status='closed')
            if session.status != 'open':
                raise HTTPException(409, detail='survey_session_invalid_state')
            from datetime import datetime, timezone
            session.status = 'closed'
            session.closed_at = datetime.now(timezone.utc)
            db.commit()
            return dict(session_id=session.id, status='closed')

    return router
