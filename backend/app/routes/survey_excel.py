"""Owner-only Excel-to-Survey-Form import using the Live Poll hardened parser."""
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from app.routes.poll_excel import validate_upload
from app.schemas.surveys import SurveyCreate


def create_survey_excel_router(session_factory, User, SurveyForm, SurveyQuestion,
                               SurveyImportBatch, authenticate):
    router = APIRouter(prefix='/surveys/import', tags=['surveys'])

    def owner(authorization: str | None = Header(default=None)):
        email = authenticate(authorization)
        with session_factory() as db:
            user = db.query(User).filter_by(email=email).first()
            if user is None:
                raise HTTPException(401, detail='invalid_authentication_credentials')
            return user.id

    @router.post('/preview')
    def preview(file: UploadFile = File(...), owner_id: int = Depends(owner)):
        parsed = validate_upload(file)
        parsed.pop('_file_digest', None)
        return parsed

    @router.post('/commit', status_code=201)
    def commit(file: UploadFile = File(...),
               title: str = Form(min_length=1, max_length=160),
               owner_id: int = Depends(owner)):
        # Commit reparses the trusted file bytes; browser preview is not authority.
        parsed = validate_upload(file)
        if not parsed['can_commit']:
            raise HTTPException(422, detail=dict(
                code='poll_import_validation_failed', count=parsed['count'],
                errors=parsed['errors']))
        # Reuse per-question PollCreate validation through SurveyCreate.
        # Do not trust a supplied list of items or client-reported row count.
        try:
            form = SurveyCreate.model_validate(dict(
                title=title, questions=[dict(question=item['question'],
                                             options=item['options'])
                                        for item in parsed['items']]))
        except ValidationError:
            # Form fields (e.g. whitespace-only title) are user errors, never 500s.
            raise HTTPException(422, detail='survey_import_form_invalid')
        digest = parsed['_file_digest']
        with session_factory() as db:
            existing = db.query(SurveyImportBatch).filter_by(
                owner_id=owner_id, file_sha256=digest, mode='form').first()
            if existing is not None:
                return dict(form_id=existing.result_form_id,
                            imported_count=len(parsed['items']), already_imported=True)

            record = SurveyForm(owner_id=owner_id, title=form.title)
            try:
                db.add(record)
                db.flush()
                questions = [
                    SurveyQuestion(form_id=record.id, position=i + 1,
                                   question=q.question, options=q.options)
                    for i, q in enumerate(form.questions)
                ]
                db.add_all(questions)
                db.add(SurveyImportBatch(owner_id=owner_id, file_sha256=digest,
                                         mode='form', result_form_id=record.id))
                db.commit()
            except IntegrityError:
                # Concurrent identical uploads: losing transaction is rolled back
                # and returns the existing, owner-scoped import result.
                db.rollback()
                prior = db.query(SurveyImportBatch).filter_by(
                    owner_id=owner_id, file_sha256=digest, mode='form').first()
                if prior is None:
                    raise
                return dict(form_id=prior.result_form_id,
                            imported_count=len(parsed['items']), already_imported=True)
            except Exception:
                db.rollback()
                raise
            return dict(form_id=record.id, imported_count=len(questions),
                        already_imported=False)

    return router
