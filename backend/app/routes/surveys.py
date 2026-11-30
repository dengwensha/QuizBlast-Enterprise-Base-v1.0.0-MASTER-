"""Owner-only Survey Form draft operations; no session or vote endpoints."""
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.schemas.surveys import SurveyCreate


def create_survey_router(session_factory, User, SurveyForm, SurveyQuestion, authenticate):
    router = APIRouter(prefix='/surveys', tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    def serialize(row, questions):
        return dict(
            id=row.id, title=row.title, revision=row.revision,
            status=row.status,
            questions=[dict(id=q.id, position=q.position,
                            question=q.question, options=q.options)
                       for q in questions],
        )

    @router.post('', status_code=201)
    def create_survey(data: SurveyCreate, owner_id: int = Depends(owner)):
        with session_factory() as db:
            record = SurveyForm(owner_id=owner_id, title=data.title)
            try:
                db.add(record)
                db.flush()
                questions = [
                    SurveyQuestion(form_id=record.id, position=i + 1,
                                   question=q.question, options=q.options)
                    for i, q in enumerate(data.questions)
                ]
                db.add_all(questions)
                db.commit()
            except Exception:
                db.rollback()
                raise
            db.refresh(record)
            return serialize(record, questions)

    @router.get('')
    def list_surveys(limit: int = Query(20, ge=1, le=100),
                     offset: int = Query(0, ge=0, le=1000000),
                     owner_id: int = Depends(owner)):
        with session_factory() as db:
            forms = (db.query(SurveyForm).filter_by(owner_id=owner_id)
                     .order_by(SurveyForm.created_at.desc(), SurveyForm.id.desc())
                     .offset(offset).limit(limit + 1).all())
            return dict(items=[dict(id=f.id, title=f.title,
                                    revision=f.revision, status=f.status)
                               for f in forms[:limit]],
                        has_more=len(forms) > limit)

    @router.get('/{form_id}')
    def get_survey(form_id: UUID, owner_id: int = Depends(owner)):
        with session_factory() as db:
            form = db.query(SurveyForm).filter_by(
                id=form_id.hex, owner_id=owner_id).first()
            if form is None:
                raise HTTPException(404, detail='survey_not_found')
            questions = (db.query(SurveyQuestion)
                         .filter_by(form_id=form.id)
                         .order_by(SurveyQuestion.position).all())
            return serialize(form, questions)

    return router
