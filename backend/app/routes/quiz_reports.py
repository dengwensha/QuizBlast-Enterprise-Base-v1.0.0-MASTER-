"""Read-only, owner-scoped access to unexpired standalone quiz reports."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _serialize(row, detail=False):
    data = dict(id=row.id, instance_id=row.instance_id, pin=row.pin,
                quiz_id=row.quiz_id, quiz_title=row.quiz_title,
                completed_at=_utc(row.completed_at), expires_at=_utc(row.expires_at),
                participant_count=len(row.ranking))
    if detail:
        data['ranking'] = row.ranking
    return data


def _private_response(data):
    return JSONResponse(jsonable_encoder(data), headers={'Cache-Control': 'no-store'})


def create_quiz_reports_router(session_factory, User, Report, authenticate):
    router = APIRouter(prefix='/host/quiz-reports', tags=['quiz-reports'])

    def owned_reports(db, authorization):
        email = authenticate(authorization)
        if db.query(User.id).filter_by(email=email).first() is None:
            raise HTTPException(401, detail='invalid_authentication_credentials')
        return db.query(Report).filter(
            Report.host_email == email, Report.expires_at > datetime.now(timezone.utc))

    @router.get('')
    def list_reports(authorization: str | None = Header(default=None),
                     instance_id: UUID | None = None,
                     limit: int = Query(default=50, ge=1, le=100),
                     offset: int = Query(default=0, ge=0)):
        with session_factory() as db:
            query = owned_reports(db, authorization)
            if instance_id is not None:
                query = query.filter(Report.instance_id == instance_id.hex)
            rows = query.order_by(Report.completed_at.desc(), Report.id.desc()).offset(offset).limit(limit + 1).all()
            return _private_response(dict(items=[_serialize(row) for row in rows[:limit]],
                                          next_offset=offset + limit if len(rows) > limit else None))

    @router.get('/{report_id}')
    def get_report(report_id: UUID, authorization: str | None = Header(default=None)):
        with session_factory() as db:
            row = owned_reports(db, authorization).filter(Report.id == report_id.hex).first()
            # Do not disclose whether another account owns this identifier.
            if row is None:
                raise HTTPException(404, detail='quiz_report_not_found',
                                    headers={'Cache-Control': 'no-store'})
            return _private_response(_serialize(row, detail=True))

    return router
