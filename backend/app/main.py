
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Header, UploadFile, File, HTTPException, Request
from starlette.websockets import WebSocketState
from starlette.responses import Response, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import create_engine, Column, Integer, Boolean, String, ForeignKey, DateTime, or_, and_
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from passlib.context import CryptContext
from jose import jwt
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager, nullcontext, suppress
import os, random, asyncio, time, uuid, logging
from sqlalchemy.exc import OperationalError, InterfaceError, TimeoutError as PoolTimeoutError

# SQLAlchemy pool exhaustion is distinct from DBAPI connection errors.
RETRYABLE_GAME_DB_ERRORS = (OperationalError, InterfaceError, PoolTimeoutError)
from app.routes.events import create_events_router
from app.routes.polls import create_polls_router
from app.routes.poll_excel import create_poll_excel_router
from app.routes.poll_join import create_poll_join_router
from app.routes.poll_results import create_poll_results_router
from app.routes.quiz_reports import create_quiz_reports_router
from app.services.poll_store import register_poll_models
from app.services.runtime_schema_guard import (
    StartupGuardError, verify_runtime_schema, verify_versioned_runtime_schema,
    probe_versioned_runtime,
)
from app.services.poll_import_store import register_poll_import_model
from app.services.event_store import register_event_model, register_event_game_models, register_event_report_model, register_event_retention_model, register_event_agenda_model, register_event_run_model, register_event_deck_model, register_event_step_game_models
from app.services.room_creation import RoomBuilder
from app.services.quiz_report_store import register_quiz_report_model, stage_quiz_report
from secrets import compare_digest
from hmac import new as hmac_new
from hashlib import sha256
from threading import RLock, BoundedSemaphore
from anyio import to_thread
from app.services.excel_reader import read_excel_rows_from_bytes, MAX_BYTES as QUIZ_IMPORT_MAX_BYTES, QuizWorkbookError
from app.services.import_pipeline import run_qbds_import_pipeline, build_pipeline_user_message
from app.services.content_catalog import serialize_set, serialize_preview_question
from app.services.question_image_policy import validate_question_image
from app.services.content_copy import copy_published_set
from app.services.content_deploy import publish_if_requested
from app.services.host_authorization import (
    require_authenticated_email,
    require_room_host,
)
from app.services.answer_acceptance import valid_answer, answer_is_open
from app.services.quiz_nickname import nickname_key, valid_new_nickname
from app.services.game_progression import next_question_index, next_stage
from app.services.room_connections import close_replaced_socket, remove_connection, send_to_room
from app.services.perf_telemetry import telemetry
from app.services.room_question_cache import RoomQuestionCache
from app.services.game_recovery import (
    GamePlayer, GameRoom, RoomIdentity, ClosedRoomRetention, RecoveryBase,
    backfill_room_identities, backfill_closed_room_retention,
    purge_expired_closed_rooms, checkpoint_question,
    freeze_after_restart, new_player_token, pause_question,
    persist_game_state, player_token_matches, resume_question, room_state,
    token_digest,
)

from app.services.http_perimeter import (
    CORS_HEADERS,
    CORS_METHODS,
    SlidingWindowRateLimiter,
    parse_allowed_origins,
    read_positive_int,
)

DATABASE_URL=os.getenv('DATABASE_URL')
if not DATABASE_URL:
    raise RuntimeError('DATABASE_URL env var not set')
DATABASE_SECURITY_MODE=os.getenv('QB_DATABASE_SECURITY_MODE', 'legacy')
if DATABASE_SECURITY_MODE not in ('legacy', 'versioned'):
    raise RuntimeError('QB_DATABASE_SECURITY_MODE must be legacy or versioned')
SECRET_KEY=os.getenv('SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError('SECRET_KEY env var not set')
ALGORITHM='HS256'
ACCESS_TOKEN_EXPIRE_MINUTES=60*24
CORS_ORIGINS=parse_allowed_origins(os.getenv('CORS_ORIGINS','http://localhost:5173'))
AUTH_RATE_LIMIT_WINDOW_SECONDS=read_positive_int(os.getenv('AUTH_RATE_LIMIT_WINDOW_SECONDS','60'),'AUTH_RATE_LIMIT_WINDOW_SECONDS')
AUTH_LOGIN_RATE_LIMIT=read_positive_int(os.getenv('AUTH_LOGIN_RATE_LIMIT','5'),'AUTH_LOGIN_RATE_LIMIT')
AUTH_REGISTER_RATE_LIMIT=read_positive_int(os.getenv('AUTH_REGISTER_RATE_LIMIT','3'),'AUTH_REGISTER_RATE_LIMIT')
auth_rate_limiter=SlidingWindowRateLimiter(AUTH_RATE_LIMIT_WINDOW_SECONDS)
# Event profile defaults to Poll disabled; explicit opt-in only.
_poll_flag = os.getenv('QB_POLL_ENABLED', '0')
if _poll_flag not in ('0', '1'):
    raise RuntimeError('QB_POLL_ENABLED must be 0 or 1')
POLL_ENABLED = _poll_flag == '1'
# Separate quota so public poll participation never consumes login/register limits.
POLL_JOIN_WINDOW_SECONDS=read_positive_int(os.getenv('POLL_JOIN_WINDOW_SECONDS','60'),'POLL_JOIN_WINDOW_SECONDS')
POLL_JOIN_MAX_NEW_IDENTITIES=read_positive_int(os.getenv('POLL_JOIN_MAX_NEW_IDENTITIES','30'),'POLL_JOIN_MAX_NEW_IDENTITIES')
poll_join_rate_limiter=SlidingWindowRateLimiter(POLL_JOIN_WINDOW_SECONDS)

QUESTION_PREPARATION_SECONDS = 3

QUIZ_ROOM_MAX_PLAYERS=read_positive_int(os.getenv('QUIZ_ROOM_MAX_PLAYERS','120'),'QUIZ_ROOM_MAX_PLAYERS')

# PostgreSQL/libpq limits: these bound individual operations, not a whole
# request or a silent proxy that still acknowledges TCP traffic.
engine=create_engine(
    DATABASE_URL, pool_pre_ping=True, pool_timeout=2,
    connect_args={
        'connect_timeout': 5,
        'options': '-c statement_timeout=5000',
        'keepalives': 1,
        'keepalives_idle': 2,
        'keepalives_interval': 1,
        'keepalives_count': 2,
        'tcp_user_timeout': 4000,
    },
)
SessionLocal=sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base=declarative_base()

class Quiz(Base):
    __tablename__='quizzes'
    id=Column(Integer, primary_key=True, index=True)
    title=Column(String, nullable=False)
    owner_email=Column(String, nullable=True)
    questions=relationship('Question', back_populates='quiz', cascade='all, delete')

class Question(Base):
    __tablename__='questions'
    id=Column(Integer, primary_key=True, index=True)
    quiz_id=Column(Integer, ForeignKey('quizzes.id'))
    question=Column(String, nullable=False)
    image_url=Column(String, nullable=True)
    image_alt_text=Column(String, nullable=True)
    explanation=Column(String, nullable=True)
    option1=Column(String, nullable=False)
    option2=Column(String, nullable=False)
    option3=Column(String, nullable=False)
    option4=Column(String, nullable=False)
    correct=Column(Integer, nullable=False)
    time=Column(Integer, default=15)
    quiz=relationship('Quiz', back_populates='questions')


class PublishedQuizSet(Base):
    __tablename__ = 'published_quiz_sets'
    id = Column(Integer, primary_key=True)
    quiz_id = Column(Integer, ForeignKey('quizzes.id'), nullable=False, unique=True)
    slug = Column(String, unique=True, nullable=False)
    description = Column(String, nullable=True)
    topic = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    difficulty = Column(String, nullable=False)
    collection = Column(String, nullable=True)
    stage = Column(String, nullable=True)
    grade = Column(Integer, nullable=True)
    subject = Column(String, nullable=True)
    school_topic = Column(String, nullable=True)
    version = Column(Integer, nullable=False, default=1)
    is_published = Column(Boolean, nullable=False, default=False)


class ImportHistory(Base):
    __tablename__='import_history'
    id=Column(Integer, primary_key=True, index=True)
    session_id=Column(String, unique=True, nullable=False, index=True)
    filename=Column(String, nullable=True)
    owner_email=Column(String, nullable=True, index=True)
    quiz_id=Column(Integer, nullable=False, index=True)
    created_at=Column(DateTime, default=datetime.utcnow, nullable=False)
    total_rows=Column(Integer, default=0)
    imported_rows=Column(Integer, default=0)
    skipped_rows=Column(Integer, default=0)
    warning_rows=Column(Integer, default=0)
    error_rows=Column(Integer, default=0)
    status=Column(String, default='PENDING')
    message=Column(String, nullable=True)

class User(Base):
    __tablename__='users'
    id=Column(Integer, primary_key=True, index=True)
    email=Column(String, unique=True, nullable=False)
    password_hash=Column(String, nullable=False)

EventDraft = register_event_model(Base)
EventQuizSelection, EventGameSession = register_event_game_models(Base)
EventReport = register_event_report_model(Base)
QuizReport = register_quiz_report_model(Base)
EventRetention = register_event_retention_model(Base)
EventAgenda = register_event_agenda_model(Base)
EventRun = register_event_run_model(Base)
EventDeck = register_event_deck_model(Base)
EventStepSession, EventStepReport = register_event_step_game_models(Base)
PollDefinition, PollSession, PollParticipant, PollVote = register_poll_models(Base)
PollImportBatch = register_poll_import_model(Base)

# The schema is provisioned independently; runtime never repairs it.
if DATABASE_SECURITY_MODE == 'legacy':
    verify_runtime_schema(engine)
    print('PostgreSQL connected.')

class QuizHttpTimingMiddleware:
    """Emit application time for the isolated load runner."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()

        async def send_timing(message):
            if message['type'] == 'http.response.start':
                elapsed_ms = (time.perf_counter() - started) * 1000
                headers = [*message.get('headers', ()),
                           (b'server-timing', f'quiz-app;dur={elapsed_ms:.2f}'.encode('ascii'))]
                message = {**message, 'headers': headers}
            await send(message)

        await self.app(scope, receive, send_timing)


app=FastAPI()
app.state.secure_startup_complete = False
app.state.secure_dependency_ready = False
app.state.secure_readiness_blocked = False
readiness_slot = BoundedSemaphore(1)


def readiness_response(ready):
    return JSONResponse(
        {"status": "ready" if ready else "not-ready"},
        status_code=200 if ready else 503,
        headers={"Cache-Control": "no-store"},
    )


class SecureStartupMiddleware:
    """Fence new traffic before startup and after an observed readiness fault."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (not app.state.secure_startup_complete or not app.state.secure_dependency_ready
                or app.state.secure_readiness_blocked):
            if scope["type"] == "http" and scope.get("path") != "/health/ready":
                await readiness_response(False)(scope, receive, send)
                return
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
                return
        await self.app(scope, receive, send)


if DATABASE_SECURITY_MODE == 'versioned':
    app.add_middleware(SecureStartupMiddleware)


@app.get('/health/ready', include_in_schema=False)
def secure_readiness():
    if (DATABASE_SECURITY_MODE != 'versioned' or not app.state.secure_startup_complete
            or app.state.secure_readiness_blocked or not readiness_slot.acquire(blocking=False)):
        return readiness_response(False)
    try:
        if not app.state.secure_startup_complete or app.state.secure_readiness_blocked:
            return readiness_response(False)
        try:
            ready = probe_versioned_runtime(engine)
        except StartupGuardError:
            app.state.secure_dependency_ready = False
            app.state.secure_readiness_blocked = True
            return readiness_response(False)
        app.state.secure_dependency_ready = ready and app.state.secure_startup_complete
        return readiness_response(app.state.secure_dependency_ready)
    finally:
        readiness_slot.release()

if telemetry.enabled:
    app.add_middleware(QuizHttpTimingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(CORS_ORIGINS),
    allow_credentials=False,
    allow_methods=list(CORS_METHODS),
    allow_headers=list(CORS_HEADERS),
)

room_builder = RoomBuilder(Quiz, Question, PublishedQuizSet, GameRoom, RoomIdentity,
                           lambda: generate_pin(), lambda pin: pin in rooms)
room_initialization_lock = RLock()

app.include_router(create_quiz_reports_router(
    SessionLocal, User, QuizReport,
    lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
))

app.include_router(create_events_router(
    SessionLocal, User, EventDraft,
    lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
    game_features=dict(Selection=EventQuizSelection, EventSession=EventGameSession,
                       Retention=EventRetention, Report=EventReport, Agenda=EventAgenda, Run=EventRun, Deck=EventDeck, StepSession=EventStepSession, StepReport=EventStepReport, builder=room_builder, initialize=lambda *args: initialize_lobby_room(*args)),
))

if POLL_ENABLED:
    app.include_router(create_poll_excel_router(
        SessionLocal, User, PollDefinition, PollImportBatch,
        lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
    ))

    app.include_router(create_polls_router(
        SessionLocal, User, PollDefinition,
        lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
    ))

    app.include_router(create_poll_results_router(
        SessionLocal, User, PollDefinition, PollSession, PollParticipant, PollVote,
        lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
    ))
    app.include_router(create_poll_join_router(
        SessionLocal, User, PollDefinition, PollSession, PollParticipant, PollVote,
        lambda authorization: require_authenticated_email(authorization, SECRET_KEY, ALGORITHM),
        SECRET_KEY,
        poll_join_rate_limiter, POLL_JOIN_MAX_NEW_IDENTITIES,
    ))

@app.get('/release-features')
def release_features():
    return {'poll_enabled': POLL_ENABLED}

rooms={}; scores={}; current_question_index={}; answered_players={}; room_quiz_map={}; room_host_map={}; answer_stats_map={}; waiting_next_question={}; game_tasks={}; question_start_time={}
game_phase={}; remaining_seconds={}; question_deadline={}
room_instance_map={}
room_question_cache=RoomQuestionCache()
pending_answers={}
pending_host_transitions={}
closed_room_cleanup_task=None


def save_game(room_pin):
    with db_session() as db:
        if game_phase[room_pin] == 'completed':
            for link_model, report_model, key in (
                (EventGameSession, EventReport, 'event_id'),
                (EventStepSession, EventStepReport, 'instance_id'),
            ):
                link = db.query(link_model).filter_by(
                    pin=room_pin, instance_id=room_instance_map.get(room_pin)
                ).with_for_update().first()
                if not link:
                    continue
                report_id = getattr(link, key)
                if db.get(report_model, report_id) is None:
                    completed = datetime.now(timezone.utc)
                    ranking = sorted(scores[room_pin].items(), key=lambda item: item[1], reverse=True)
                    db.add(report_model(**{key: report_id},
                        event_title=db.get(EventDraft, link.event_id).title,
                        quiz_title=db.get(Quiz, link.quiz_id).title,
                        completed_at=completed, expires_at=completed + timedelta(days=15),
                        ranking=[dict(name=name, score=score) for name, score in ranking]))
                break
            else:
                # A durable phase transition is the idempotency boundary.
                # The lock also serializes report creation with room closure.
                record = db.query(GameRoom).filter_by(pin=room_pin).with_for_update().one()
                if record.phase != 'completed':
                    quiz = db.get(Quiz, record.quiz_id)
                    title = quiz.title if quiz is not None else f'Quiz #{record.quiz_id}'
                    stage_quiz_report(db, QuizReport, record, title, scores[room_pin])
        persist_game_state(
            db, room_pin, phase=game_phase[room_pin],
            index=current_question_index[room_pin], scores=scores[room_pin],
            answered=answered_players[room_pin], stats=answer_stats_map[room_pin],
            remaining=remaining_seconds.get(room_pin),
            deadline=question_deadline.get(room_pin),
        )


@app.on_event('startup')
async def restore_active_rooms():
    global closed_room_cleanup_task
    app.state.secure_startup_complete = False
    app.state.secure_dependency_ready = False
    if DATABASE_SECURITY_MODE == 'versioned':
        verify_versioned_runtime_schema(engine)
        app.state.secure_readiness_blocked = False
    with db_session() as db:
        snapshots=[]
        publish_status = publish_if_requested(
            db, Quiz, Question, PublishedQuizSet
        )
        if publish_status != "disabled":
            print("Initial catalog:", publish_status)
        backfill_closed_room_retention(db)
        backfill_room_identities(db)
        for record in db.query(GameRoom).filter(GameRoom.phase != 'closed').all():
            freeze_after_restart(record)
            snapshots.append(room_state(record))
            room_instance_map[record.pin]=record.identity.instance_id
        db.commit()
    for state in snapshots:
        pin=state['pin']
        rooms[pin]=[]
        scores[pin]=state['scores']
        current_question_index[pin]=state['index']
        answered_players[pin]=state['answered']
        room_quiz_map[pin]=state['quiz_id']
        room_host_map[pin]=state['host_email']
        answer_stats_map[pin]=state['stats']
        game_phase[pin]=state['phase']
        remaining_seconds[pin]=state['remaining']
        question_deadline[pin]=None
        waiting_next_question[pin]=state['phase'] in {'result', 'leaderboard'}
        question_start_time[pin]=None
        if state['phase'] in {'question','result'}:
            game_tasks[pin]=asyncio.create_task(game_loop(pin))
    closed_room_cleanup_task=asyncio.create_task(cleanup_closed_rooms_periodically())
    telemetry.start()
    if DATABASE_SECURITY_MODE == 'versioned':
        app.state.secure_dependency_ready = True
        app.state.secure_startup_complete = True


def purge_closed_room_batches():
    while True:
        with db_session() as db:
            count=purge_expired_closed_rooms(db)
            now = datetime.now(timezone.utc)
            for report in (EventReport, EventStepReport, QuizReport):
                db.query(report).filter(report.expires_at <= now).delete(synchronize_session=False)
            db.commit()
        if count < 100:
            return


async def cleanup_closed_rooms_periodically():
    while True:
        try:
            await asyncio.to_thread(purge_closed_room_batches)
        except Exception as exc:
            print('Closed room cleanup failed:', exc)
        await asyncio.sleep(60 * 60)


@app.on_event('shutdown')
async def stop_closed_room_cleanup():
    app.state.secure_startup_complete = False
    app.state.secure_dependency_ready = False
    await telemetry.stop()
    if closed_room_cleanup_task:
        closed_room_cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await closed_room_cleanup_task

class QuizCreate(BaseModel): title: str
class QuestionCreate(BaseModel):
    question: str
    options: list[str]
    correct: int
    time: int = 15
    image_url: str | None = None
    image_alt_text: str | None = None
    explanation: str | None = None
class UserRegister(BaseModel): email: str; password: str
class UserLogin(BaseModel): email: str; password: str

pwd_context=CryptContext(schemes=['bcrypt'], deprecated='auto')

@contextmanager
def db_session():
    db=SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def generate_pin(): return str(random.randint(100000,999999))

def generate_import_session_id():
    return f"QB-IMP-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"

def normalize_question_text(value: str) -> str:
    return ' '.join((value or '').strip().casefold().split())
def hash_password(password): return pwd_context.hash(password)
def verify_password(password, password_hash): return pwd_context.verify(password, password_hash)

def create_access_token(data: dict):
    to_encode=data.copy()
    expire=datetime.utcnow()+timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({'exp':expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_current_email(authorization: str | None):
    if not authorization: return None
    try:
        scheme, token = authorization.split(' ')
        if scheme.lower()!='bearer': return None
        payload=jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get('sub')
    except Exception:
        return None

def serialize_question(q):
    return {'id':q.id,'question':q.question,'image_url':q.image_url,'image_alt_text':q.image_alt_text,'explanation':q.explanation,'options':[q.option1,q.option2,q.option3,q.option4],'correct':q.correct,'time':q.time}

def get_room_questions(room_pin):
    quiz_id=room_quiz_map.get(room_pin)
    if not quiz_id: return []
    def load():
        with telemetry.measure('questions_db'):
            with db_session() as db:
                qs=db.query(Question).filter(Question.quiz_id==quiz_id).order_by(Question.id).all()
                return [serialize_question(q) for q in qs]
    return room_question_cache.get(room_pin, room_instance_map.get(room_pin), quiz_id, load)

def lock_editable_quiz(db, quiz_id, email):
    quiz = db.query(Quiz).filter(
        Quiz.id == quiz_id, Quiz.owner_email == email,
    ).with_for_update().first()
    if quiz and db.query(GameRoom.pin).filter(
        GameRoom.quiz_id == quiz_id, GameRoom.phase != 'closed',
    ).first():
        raise HTTPException(status_code=409, detail='quiz_has_game_rooms')
    return quiz

def visible_player_count(room_pin):
    return len([p for p in rooms.get(room_pin,[]) if p['name'] not in {'HOST','DISPLAY'}])

@app.get('/room-instance/{room_pin}')
def get_room_instance(room_pin: str):
    with db_session() as db:
        record=db.get(GameRoom,room_pin)
        if not record or record.phase=='closed':
            raise HTTPException(status_code=404, detail='room_not_found')
        return {'instance_id':record.identity.instance_id}

def room_display_key(instance_id):
    return hmac_new(SECRET_KEY.encode(), ('quizblast-display-v1:' + instance_id).encode(),
                    sha256).hexdigest()


@app.get('/host/rooms/{room_pin}/display-key')
def get_room_display_key(room_pin: str, authorization: str | None = Header(default=None)):
    from fastapi.responses import JSONResponse
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    with db_session() as db:
        record = db.get(GameRoom, room_pin)
        if not record or record.phase == 'closed':
            raise HTTPException(404, detail='room_not_found')
        if record.host_email != email:
            raise HTTPException(403, detail='host_forbidden')
        key = room_display_key(record.identity.instance_id)
    return JSONResponse({'display_key': key}, headers={'Cache-Control': 'no-store'})


@app.get('/host/rooms')
def list_host_rooms(authorization: str | None = Header(default=None)):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    with db_session() as db:
        records = db.query(GameRoom).filter(
            GameRoom.host_email == email, GameRoom.phase != 'closed'
        ).order_by(GameRoom.pin).all()
        return [{'pin': room.pin, 'instance_id': room.identity.instance_id,
                 'quiz_id': room.quiz_id, 'phase': room.phase,
                 'status': ('paused' if room.phase == 'question' and room.deadline_epoch is None
                            and room.remaining_seconds is not None else room.phase)}
                for room in records]

@app.get('/')
def root(): return {'status':'running'}

@app.post('/auth/register')
def register_user(data: UserRegister, request: Request):
    client_host=request.client.host if request.client else 'unknown'
    auth_rate_limiter.enforce(
        f'{client_host}:/auth/register',
        AUTH_REGISTER_RATE_LIMIT,
    )
    with db_session() as db:
        existing=db.query(User).filter(User.email==data.email).first()
        if existing: return {'error':'user_already_exists'}
        user=User(email=data.email, password_hash=hash_password(data.password))
        db.add(user); db.commit(); db.refresh(user)
        return {'status':'registered','user_id':user.id,'email':user.email}

@app.post('/auth/login')
def login_user(data: UserLogin, request: Request):
    client_host=request.client.host if request.client else 'unknown'
    auth_rate_limiter.enforce(
        f'{client_host}:/auth/login',
        AUTH_LOGIN_RATE_LIMIT,
    )
    with db_session() as db:
        user=db.query(User).filter(User.email==data.email).first()
        if not user or not verify_password(data.password, user.password_hash):
            return {'error':'invalid_credentials'}
        token=create_access_token({'sub':user.email,'user_id':user.id})
        return {'access_token':token,'token_type':'bearer','email':user.email}

def _published_catalog_query(db):
    return db.query(PublishedQuizSet, Quiz).join(
        Quiz, Quiz.id == PublishedQuizSet.quiz_id
    ).filter(
        PublishedQuizSet.is_published.is_(True),
        Quiz.owner_email.is_(None),
    )


def _catalog_response(db, record, quiz):
    questions = db.query(Question).filter(
        Question.quiz_id == quiz.id
    ).order_by(Question.id).all()
    return serialize_set(record, quiz, questions), questions


@app.get('/content/sets')
def list_published_content_sets():
    with db_session() as db:
        rows = _published_catalog_query(db).order_by(
            PublishedQuizSet.id
        ).all()
        return [_catalog_response(db, record, quiz)[0] for record, quiz in rows]


@app.get('/content/sets/{set_id}')
def get_published_content_set(set_id: int):
    with db_session() as db:
        row = _published_catalog_query(db).filter(
            PublishedQuizSet.id == set_id
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail='content_set_not_found')
        record, quiz = row
        metadata, _ = _catalog_response(db, record, quiz)
        return metadata


@app.get('/content/sets/{set_id}/preview')
def preview_published_content_set(set_id: int):
    with db_session() as db:
        row = _published_catalog_query(db).filter(
            PublishedQuizSet.id == set_id
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail='content_set_not_found')
        record, quiz = row
        metadata, questions = _catalog_response(db, record, quiz)
        return {
            **metadata,
            'questions': [serialize_preview_question(q) for q in questions],
        }


@app.post('/content/sets/{set_id}/copy')
def copy_content_set(set_id: int, authorization: str | None = Header(default=None)):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    with db_session() as db:
        result = copy_published_set(db, set_id, email, Quiz, Question, PublishedQuizSet)
        db.commit()
        return result


@app.get('/quizzes')
def get_quizzes(authorization: str | None = Header(default=None)):
    email=get_current_email(authorization)
    if not email: return []
    with db_session() as db:
        quizzes=db.query(Quiz).filter(Quiz.owner_email==email).all()
        return [{'id':qz.id,'title':qz.title,'questions':[{'id':q.id,'question':q.question} for q in qz.questions]} for qz in quizzes]

@app.post('/quizzes')
def create_quiz(data: QuizCreate, authorization: str | None = Header(default=None)):
    email=get_current_email(authorization)
    if not email: return {'error':'unauthorized'}
    with db_session() as db:
        quiz=Quiz(title=data.title, owner_email=email)
        db.add(quiz); db.commit(); db.refresh(quiz)
        return {'id':quiz.id,'title':quiz.title}

@app.post('/quizzes/{quiz_id}/questions')
def add_question(quiz_id:int, data: QuestionCreate, authorization: str | None = Header(default=None)):
    if len(data.options)!=4: return {'error':'4_options_required'}
    email=get_current_email(authorization)
    if not email: return {'error':'unauthorized'}
    try:
        image_url, image_alt_text = validate_question_image(data.image_url, data.image_alt_text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with db_session() as db:
        quiz=lock_editable_quiz(db, quiz_id, email)
        if not quiz: return {'error':'quiz_not_found'}
        q=Question(quiz_id=quiz_id,question=data.question,image_url=image_url,image_alt_text=image_alt_text,explanation=data.explanation,option1=data.options[0],option2=data.options[1],option3=data.options[2],option4=data.options[3],correct=data.correct,time=data.time)
        db.add(q); db.commit()
        return {'status':'question_added'}

@app.get('/quizzes/{quiz_id}/questions')
def get_questions(quiz_id:int, authorization: str | None = Header(default=None)):
    email=get_current_email(authorization)
    if not email: return []
    with db_session() as db:
        quiz=db.query(Quiz).filter(Quiz.id==quiz_id, Quiz.owner_email==email).first()
        if not quiz: return []
        qs=db.query(Question).filter(Question.quiz_id==quiz_id).order_by(Question.id).all()
        return [serialize_question(q) for q in qs]

@app.delete('/quizzes/{quiz_id}')
def delete_quiz(quiz_id:int, authorization: str | None = Header(default=None)):
    email=get_current_email(authorization)
    if not email: return {'error':'unauthorized'}
    with db_session() as db:
        quiz=db.query(Quiz).filter(Quiz.id==quiz_id, Quiz.owner_email==email).with_for_update().first()
        if not quiz: return {'error':'quiz_not_found'}
        if db.query(GameRoom.pin).filter(GameRoom.quiz_id == quiz_id).first():
            raise HTTPException(status_code=409, detail='quiz_has_game_rooms')
        # Agenda save and live start lock the same quiz row before committing.
        owned_events = db.query(EventDraft.id).join(User, EventDraft.owner_id == User.id).filter(User.email == email)
        selected = db.query(EventQuizSelection.event_id).filter(
            EventQuizSelection.quiz_id == quiz_id, EventQuizSelection.event_id.in_(owned_events))
        agendas = db.query(EventAgenda.steps).filter(EventAgenda.event_id.in_(owned_events))
        runs = db.query(EventRun.steps, EventRun.cursor).filter(EventRun.event_id.in_(owned_events))
        def references(steps):
            return any(step.get('quiz_id') == quiz_id for step in steps if step['kind'] == 'quiz')
        if (selected.first() or any(references(steps) for steps, in agendas.yield_per(64))
                or any(references(steps[cursor:]) for steps, cursor in runs.yield_per(64))):
            raise HTTPException(status_code=409, detail='quiz_used_in_event')
        db.delete(quiz); db.commit()
        return {'status':'quiz_deleted'}

@app.delete('/questions/{question_id}')
def delete_question(question_id:int, authorization: str | None = Header(default=None)):
    email=get_current_email(authorization)
    if not email: return {'error':'unauthorized'}
    with db_session() as db:
        quiz_id=db.query(Question.quiz_id).filter(Question.id==question_id).scalar()
        if quiz_id is None or not lock_editable_quiz(db, quiz_id, email):
            return {'error':'question_not_found'}
        q=db.get(Question, question_id)
        if not q: return {'error':'question_not_found'}
        db.delete(q); db.commit()
        return {'status':'question_deleted'}


@app.put('/questions/{question_id}')
def update_question(question_id:int, data: QuestionCreate, authorization: str | None = Header(default=None)):
    if len(data.options)!=4: return {'error':'4_options_required'}
    email=get_current_email(authorization)
    if not email: return {'error':'unauthorized'}
    try:
        image_url, image_alt_text = validate_question_image(data.image_url, data.image_alt_text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with db_session() as db:
        quiz_id=db.query(Question.quiz_id).filter(Question.id==question_id).scalar()
        if quiz_id is None or not lock_editable_quiz(db, quiz_id, email):
            return {'error':'question_not_found'}
        q=db.get(Question, question_id)
        if not q: return {'error':'question_not_found'}
        q.question=data.question
        q.image_url=image_url
        q.image_alt_text=image_alt_text
        q.explanation=data.explanation
        q.option1=data.options[0]
        q.option2=data.options[1]
        q.option3=data.options[2]
        q.option4=data.options[3]
        q.correct=data.correct
        q.time=data.time
        db.commit()
        return {'status':'question_updated'}

@app.post('/create-room/{quiz_id}')
def create_room(
    quiz_id: int,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(
        authorization,
        SECRET_KEY,
        ALGORITHM,
    )

    with db_session() as db:
        room_builder.lock_quiz(db, quiz_id, email)
        room = room_builder.stage(db, quiz_id, email)
        pin, instance_id = room.pin, room.identity.instance_id
        db.commit()
    initialize_lobby_room(pin, quiz_id, email, instance_id)
    return {'room_pin': pin, 'quiz_id': quiz_id}


def initialize_lobby_room(pin, quiz_id, email, instance_id):
    with room_initialization_lock:
        if room_instance_map.get(pin) == instance_id:
            return
        with db_session() as db:
            record = db.get(GameRoom, pin)
            if (record is None or record.phase != 'lobby' or
                    record.identity.instance_id != instance_id):
                return
        rooms[pin] = []
        scores[pin] = {}
        current_question_index[pin] = 0
        answered_players[pin] = set()
        room_quiz_map[pin] = quiz_id
        room_host_map[pin] = email
        answer_stats_map[pin] = [0, 0, 0, 0]
        waiting_next_question[pin] = False
        question_start_time[pin] = None
        game_phase[pin] = 'lobby'
        remaining_seconds[pin] = None
        question_deadline[pin] = None
        room_instance_map[pin] = instance_id


@app.post('/close-room/{room_pin}')
async def close_room(room_pin: str, authorization: str | None = Header(default=None)):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    require_room_host(room_pin, email, rooms, room_host_map)
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions:
        raise HTTPException(503, detail='host_transition_pending')
    with db_session() as db:
        db.query(Quiz).filter(Quiz.id == room_quiz_map[room_pin]).with_for_update().one()
        record = db.get(GameRoom, room_pin)
        if record.phase == 'closed':
            raise HTTPException(status_code=409, detail='room_closed')
        for link_model, report_model, key in (
            (EventStepSession, EventStepReport, 'instance_id'),
            (EventGameSession, EventReport, 'event_id'),
        ):
            link = db.query(link_model).filter_by(
                pin=room_pin, instance_id=record.identity.instance_id
            ).first()
            if link and db.get(report_model, getattr(link, key)) is None:
                raise HTTPException(409, detail='event_quiz_not_completed')
        record.phase = 'closed'
        record.deadline_epoch = None
        record.retention = ClosedRoomRetention(closed_at=time.time())
        db.commit()

    game_phase[room_pin] = 'closed'
    room_question_cache.discard(room_pin, room_instance_map.get(room_pin))
    task = game_tasks.pop(room_pin, None)
    if task and not task.done():
        task.cancel()
    connections = tuple(rooms.get(room_pin, []))
    await safe_broadcast_json(room_pin, {'type': 'room_closed'})
    for state in (rooms, scores, current_question_index, answered_players,
                  room_quiz_map, room_host_map, answer_stats_map,
                  waiting_next_question, question_start_time, game_phase,
                  remaining_seconds, question_deadline, room_instance_map):
        state.pop(room_pin, None)
    for participant in connections:
        try:
            await participant['socket'].close()
        except Exception:
            pass
    return {'status': 'room_closed'}


@app.post('/start-game/{room_pin}')
async def start_game(
    room_pin: str,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(
        authorization,
        SECRET_KEY,
        ALGORITHM,
    )

    require_room_host(
        room_pin,
        email,
        rooms,
        room_host_map,
    )
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions:
        raise HTTPException(503, detail='host_transition_pending')

    if game_phase[room_pin] == 'completed':
        with db_session() as db:
            if any(db.query(model.event_id).filter_by(instance_id=room_instance_map[room_pin]).first()
                   for model in (EventGameSession, EventStepSession)):
                raise HTTPException(409, detail='event_session_completed')

    old_task = game_tasks.get(room_pin)
    if game_phase[room_pin] in {'question', 'result'} or (old_task and not old_task.done()):
        raise HTTPException(status_code=409, detail='game_already_running')

    if visible_player_count(room_pin) == 0:
        return {'error': 'no_players'}

    if not get_room_questions(room_pin):
        raise HTTPException(status_code=409, detail='no_questions')

    initial_scores = {
        player['name']: 0
        for player in rooms[room_pin]
        if player['name'] not in {'HOST', 'DISPLAY'}
    }
    # Restore the previous in-memory state on a failed durable start.
    # No task or question is published until the absolute start state is saved.
    try:
        persist_loop_transition(room_pin, (
            (scores, initial_scores),
            (current_question_index, 0),
            (answered_players, set()),
            (answer_stats_map, [0, 0, 0, 0]),
            (waiting_next_question, False),
            (question_start_time, None),
            (game_phase, 'question'),
            (remaining_seconds, None),
            (question_deadline, None),
        ))
    except RETRYABLE_GAME_DB_ERRORS:
        raise HTTPException(503, detail='game_start_persistence_unavailable') from None

    game_tasks[room_pin] = asyncio.create_task(
        game_loop(room_pin)
    )

    return {'status': 'started'}



@app.post('/pause-game/{room_pin}')
async def pause_game(
    room_pin: str,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    require_room_host(room_pin, email, rooms, room_host_map)
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions:
        raise HTTPException(503, detail='host_transition_pending')
    if game_phase.get(room_pin) != 'question' or question_deadline.get(room_pin) is None:
        raise HTTPException(status_code=409, detail='game_not_running')

    with db_session() as db:
        record = db.get(GameRoom, room_pin)
        pause_question(record)
        remaining_seconds[room_pin] = record.remaining_seconds
        question_deadline[room_pin] = None
        db.commit()
    question_start_time[room_pin] = None
    await safe_broadcast_json(room_pin, {
        'type': 'game_paused',
        'remaining': remaining_seconds[room_pin],
    })
    return {'status': 'paused', 'remaining': remaining_seconds[room_pin]}


@app.post('/resume-game/{room_pin}')
async def resume_game(
    room_pin: str,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    require_room_host(room_pin, email, rooms, room_host_map)
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions:
        raise HTTPException(503, detail='host_transition_pending')
    if game_phase.get(room_pin) != 'question' or question_deadline.get(room_pin) is not None:
        raise HTTPException(status_code=409, detail='game_not_paused')
    if remaining_seconds.get(room_pin) is None:
        raise HTTPException(status_code=409, detail='game_not_paused')

    with db_session() as db:
        record = db.get(GameRoom, room_pin)
        resume_question(record)
        remaining_seconds[room_pin] = record.remaining_seconds
        question_deadline[room_pin] = record.deadline_epoch
        db.commit()
    questions = get_room_questions(room_pin)
    q = questions[current_question_index[room_pin]]
    question_start_time[room_pin] = question_deadline[room_pin] - int(q['time'] or 15)
    for participant in tuple(rooms.get(room_pin, [])):
        await send_current_state(participant['socket'], room_pin, participant['name'])
    return {'status': 'resumed'}



@app.post('/end-game/{room_pin}')
async def end_game(
    room_pin: str,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    require_room_host(room_pin, email, rooms, room_host_map)
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions and pending_host_transitions[room_pin] != 'completed':
        raise HTTPException(503, detail='host_transition_pending')
    if game_phase.get(room_pin) not in {'question', 'result', 'leaderboard'}:
        raise HTTPException(status_code=409, detail='game_not_running')

    await request_host_transition(room_pin, 'completed')
    return {'status': 'completed'}


@app.post('/reveal-leaderboard/{room_pin}')
async def reveal_leaderboard(
    room_pin: str,
    expected_index: int | None = None,
    authorization: str | None = Header(default=None),
):
    email = require_authenticated_email(authorization, SECRET_KEY, ALGORITHM)
    require_room_host(room_pin, email, rooms, room_host_map)
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')
    if room_pin in pending_host_transitions and pending_host_transitions[room_pin] != 'leaderboard':
        raise HTTPException(503, detail='host_transition_pending')
    index = current_question_index[room_pin]
    if expected_index is not None and expected_index != index:
        raise HTTPException(status_code=409, detail='stale_question_transition')
    if game_phase.get(room_pin) == 'leaderboard':
        return {'status': 'leaderboard', 'question_index': index, 'already_revealed': True}
    if next_stage(game_phase.get(room_pin), 'reveal_leaderboard') is None:
        raise HTTPException(status_code=409, detail='question_result_not_ready')
    await request_host_transition(room_pin, 'leaderboard')
    return {'status': 'leaderboard', 'question_index': current_question_index[room_pin]}


@app.post('/next-question/{room_pin}')
async def next_question(
    room_pin: str,
    expected_index: int | None = None,
    authorization: str | None = Header(default=None),
    response: Response = None,
):
    started = time.perf_counter() if telemetry.enabled else None
    email = require_authenticated_email(
        authorization,
        SECRET_KEY,
        ALGORITHM,
    )

    require_room_host(
        room_pin,
        email,
        rooms,
        room_host_map,
    )
    if room_pin in pending_answers:
        raise HTTPException(503, detail='answer_persistence_pending')

    index = current_question_index.get(room_pin, 0)
    pending = pending_host_transitions.get(room_pin)
    if pending is not None:
        # Only the same advance may retry an outstanding absolute intent.
        if not isinstance(pending, tuple) or pending[0] != 'next':
            raise HTTPException(503, detail='host_transition_pending')
        if expected_index is not None and expected_index != index:
            raise HTTPException(409, detail='stale_question_transition')
        await request_host_transition(room_pin, pending)
        return next_transition_response(pending[1], pending[2])

    if expected_index is not None and index == expected_index + 1:
        phase = game_phase.get(room_pin)
        if phase == 'question':
            return {'status': 'ok', 'question_index': index, 'already_advanced': True}
        if phase == 'completed':
            return {'status': 'game_over', 'already_advanced': True}
    if expected_index is not None and expected_index != index:
        raise HTTPException(status_code=409, detail='stale_question_transition')
    if game_phase.get(room_pin) != 'leaderboard':
        raise HTTPException(status_code=409, detail='leaderboard_not_revealed')
    questions = get_room_questions(room_pin)
    next_index = next_question_index(
        index, len(questions), waiting_next_question.get(room_pin, False),
    )
    if next_index is None:
        raise HTTPException(status_code=409, detail='question_result_not_ready')

    target = 'completed' if next_index >= len(questions) else 'question'
    await request_host_transition(room_pin, ('next', next_index, target))
    if response is not None and started is not None:
        response.headers['Server-Timing'] = f'quiz-advance;dur={(time.perf_counter() - started) * 1000:.2f}'
    return next_transition_response(next_index, target)


def next_transition_response(index, target):
    if target == 'completed':
        return {'status': 'game_over'}
    return {'status': 'ok', 'question_index': index}


# Shared admission across both Quiz import endpoints, per backend process.
QUIZ_IMPORT_SLOT = BoundedSemaphore(1)


@app.post('/quizzes/{quiz_id}/import/preview')
async def preview_quiz_import(
    quiz_id: int,
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None)
):
    if not QUIZ_IMPORT_SLOT.acquire(blocking=False):
        raise HTTPException(status_code=429, detail='quiz_import_busy',
                            headers={'Retry-After': '2'})
    try:
        # Shield the worker wait from direct asyncio cancellation too. Do not
        # release the slot or allow request-file cleanup while work is active.
        worker = asyncio.create_task(to_thread.run_sync(
            _preview_quiz_import, quiz_id, file, authorization))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Cancellation does not abort a running synchronous DB transaction.
            # Wait for completion before releasing the slot.
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()
            raise
    finally:
        QUIZ_IMPORT_SLOT.release()


def _preview_quiz_import(quiz_id, file, authorization):
    '''
    Sprint 2.3.1 Backend Preview Endpoint.

    Reads uploaded Excel file and runs QBDS Import Pipeline.
    Does NOT write anything to database.
    '''
    email = get_current_email(authorization)

    if not email:
        return {'error': 'unauthorized'}

    with db_session() as db:
        quiz = db.query(Quiz).filter(Quiz.id == quiz_id, Quiz.owner_email == email).first()

        if not quiz:
            return {'error': 'quiz_not_found'}

    filename = file.filename or ''

    if not filename.lower().endswith(('.xlsx', '.xlsm')):
        return {
            'error': 'invalid_file_type',
            'message': 'Lütfen .xlsx veya .xlsm dosyası yükleyin.'
        }

    content = file.file.read(QUIZ_IMPORT_MAX_BYTES + 1)
    if len(content) > QUIZ_IMPORT_MAX_BYTES:
        return {'error': 'import_file_size_limit', 'message': 'Excel dosyası en fazla 2 MiB olabilir.'}

    try:
        raw_rows = read_excel_rows_from_bytes(content)
        pipeline_result = run_qbds_import_pipeline(raw_rows, first_data_row_no=2)

        result = pipeline_result.to_dict()
        result['message'] = build_pipeline_user_message(pipeline_result)
        result['filename'] = filename
        result['quiz_id'] = quiz_id
        result['session_id'] = generate_import_session_id()
        result['mode'] = 'preview_only'

        return result

    except QuizWorkbookError as exc:
        return {'error': str(exc), 'message': 'Excel dosyası geçersiz veya güvenlik sınırlarını aşıyor.'}
    except Exception:
        return {
            'error': 'preview_failed',
            'message': 'Excel önizlemesi oluşturulamadı.',
            'filename': filename,
            'quiz_id': quiz_id
        }



@app.post('/quizzes/{quiz_id}/import/commit')
async def commit_quiz_import(
    quiz_id: int,
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None)
):
    if not QUIZ_IMPORT_SLOT.acquire(blocking=False):
        raise HTTPException(status_code=429, detail='quiz_import_busy',
                            headers={'Retry-After': '2'})
    try:
        # Shield the worker wait from direct asyncio cancellation too. Do not
        # release the slot or allow request-file cleanup while work is active.
        worker = asyncio.create_task(to_thread.run_sync(
            _commit_quiz_import, quiz_id, file, authorization))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Cancellation does not abort a running synchronous DB transaction.
            # Wait for completion before releasing the slot.
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()
            raise
    finally:
        QUIZ_IMPORT_SLOT.release()


def _commit_quiz_import(quiz_id, file, authorization):
    """
    SR-03 hardened Enterprise Import Commit Endpoint.

    Re-reads the uploaded workbook and re-runs the canonical mapping and
    validation pipeline before committing server-approved rows in one
    transaction. No preview payload supplied by the client is trusted.
    """
    email = require_authenticated_email(
        authorization,
        SECRET_KEY,
        ALGORITHM,
    )
    filename = file.filename or ''

    if not filename.lower().endswith(('.xlsx', '.xlsm')):
        raise HTTPException(
            status_code=415,
            detail='invalid_import_file_type',
        )

    with db_session() as db:
        if not db.query(Quiz).filter(Quiz.id == quiz_id, Quiz.owner_email == email).first():
            raise HTTPException(status_code=404, detail='quiz_not_found')

    content = file.file.read(QUIZ_IMPORT_MAX_BYTES + 1)
    if len(content) > QUIZ_IMPORT_MAX_BYTES:
        raise HTTPException(status_code=413, detail='import_file_size_limit')

    try:
        raw_rows = read_excel_rows_from_bytes(content)
        pipeline_result = run_qbds_import_pipeline(
            raw_rows,
            first_data_row_no=2,
        )
    except QuizWorkbookError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=422, detail='invalid_import_file') from None

    items = pipeline_result.importable_payloads
    preview_summary = (
        pipeline_result.preview_payload or {}
    ).get('summary', {})
    blocked_rows = int(preview_summary.get('blocked_rows', 0) or 0)
    mapping_errors = len(pipeline_result.mapping_errors)
    failed = blocked_rows + mapping_errors
    validation_warnings = int(
        preview_summary.get('warning_count', 0) or 0
    )

    if not items:
        raise HTTPException(
            status_code=422,
            detail='no_importable_rows',
        )

    session_id = generate_import_session_id()
    started_at = time.time()
    imported = 0
    skipped = 0

    try:
        with db_session() as db:
            quiz = lock_editable_quiz(db, quiz_id, email)

            if not quiz:
                raise HTTPException(
                    status_code=404,
                    detail='quiz_not_found',
                )

            existing_texts = {
                normalize_question_text(q.question)
                for q in db.query(Question).filter(Question.quiz_id == quiz_id).all()
            }
            batch_texts = set()

            history = ImportHistory(
                session_id=session_id,
                filename=filename,
                owner_email=email,
                quiz_id=quiz_id,
                total_rows=len(raw_rows),
                status='RUNNING'
            )
            db.add(history)

            for item in items:
                normalized = normalize_question_text(item['question'])
                is_duplicate = normalized in existing_texts or normalized in batch_texts

                if is_duplicate:
                    skipped += 1
                    continue

                q = Question(
                    quiz_id=quiz_id,
                    question=item['question'],
                    image_url=item.get('image_url'),
                    image_alt_text=item.get('image_alt_text'),
                    explanation=item.get('explanation'),
                    option1=item['options'][0],
                    option2=item['options'][1],
                    option3=item['options'][2],
                    option4=item['options'][3],
                    correct=item['correct'],
                    time=item['time']
                )
                db.add(q)
                imported += 1
                batch_texts.add(normalized)

            history.imported_rows = imported
            history.skipped_rows = skipped
            history.warning_rows = validation_warnings + skipped
            history.error_rows = failed
            history.status = 'SUCCESS'
            history.message = 'Import commit tamamlandı.'
            db.commit()

        duration = round(time.time() - started_at, 2)
        return {
            'success': True,
            'session_id': session_id,
            'imported': imported,
            'skipped': skipped,
            'warnings': validation_warnings + skipped,
            'failed': failed,
            'duration': f'{duration}s'
        }

    except HTTPException:
        raise
    except Exception as exc:
        # Main transaction is rolled back by SQLAlchemy if commit is not reached.
        try:
            with db_session() as db:
                failed_history = ImportHistory(
                    session_id=session_id,
                    filename=filename,
                    owner_email=email,
                    quiz_id=quiz_id,
                    total_rows=len(raw_rows),
                    imported_rows=0,
                    skipped_rows=0,
                    warning_rows=0,
                    error_rows=len(raw_rows),
                    status='FAILED',
                    message=str(exc)
                )
                db.add(failed_history)
                db.commit()
        except Exception:
            pass

        return {
            'error': 'commit_failed',
            'message': str(exc),
            'session_id': session_id,
            'imported': 0,
            'skipped': 0,
            'failed': len(raw_rows)
        }

@app.get('/imports/history')
def get_import_history(authorization: str | None = Header(default=None)):
    email = get_current_email(authorization)

    if not email:
        return []

    with db_session() as db:
        rows = db.query(ImportHistory).filter(ImportHistory.owner_email == email).order_by(ImportHistory.created_at.desc()).limit(50).all()

        return [
            {
                'session_id': row.session_id,
                'filename': row.filename,
                'quiz_id': row.quiz_id,
                'created_at': row.created_at.isoformat() if row.created_at else None,
                'total_rows': row.total_rows,
                'imported_rows': row.imported_rows,
                'skipped_rows': row.skipped_rows,
                'warning_rows': row.warning_rows,
                'error_rows': row.error_rows,
                'status': row.status,
                'message': row.message
            }
            for row in rows
        ]

def admit_quiz_player(room_pin, name, supplied_token, instance, raw_name=None):
    """Serialize admission on the durable room row; no await under the lock."""
    with db_session() as db:
        record=db.query(GameRoom).filter_by(pin=room_pin).with_for_update().first()
        if not record or record.phase=='closed':
            return name, None, False, 'room_closed' if record else 'room_not_found'
        if not record.identity or record.identity.instance_id!=instance:
            return name, None, False, 'room_instance_mismatch'
        saved=next((p for p in record.players if p.name.casefold()==name.casefold()),None)
        if saved:
            if not supplied_token or not player_token_matches(saved,supplied_token):
                return name, None, False, 'player_unauthorized'
            return saved.name, None, True, None
        if not valid_new_nickname(name if raw_name is None else raw_name):
            return name, None, False, 'invalid_name'
        if any(nickname_key(p.name)==nickname_key(name) for p in record.players):
            return name, None, False, 'duplicate_name'
        if len(record.players)>=QUIZ_ROOM_MAX_PLAYERS:
            return name, None, False, 'room_full'
        if supplied_token:
            player_token=None
            digest=token_digest(supplied_token)
        else:
            player_token,digest=new_player_token()
        record.players.append(GamePlayer(name=name,token_hash=digest))
        db.commit()
        return name, player_token, False, None


@app.websocket('/ws/{room_pin}/{player_name}')
async def websocket_endpoint(websocket: WebSocket, room_pin:str, player_name:str):
    entry_started = time.perf_counter() if telemetry.enabled else 0
    clean_name=player_name.strip()
    is_host=clean_name.casefold()=='host'
    protocols=[part.strip() for part in websocket.headers.get('sec-websocket-protocol','').split(',')]
    negotiated_protocol = (
        'quizblast-host' if is_host and len(protocols)==2 and protocols[0]=='quizblast-host'
        else protocols[0] if clean_name.casefold()=='display' and len(protocols)==2
            and protocols[0] in {'quizblast-display','quizblast-program','quizblast-display-owner'}
        else 'quizblast-player' if not is_host and clean_name.casefold()!='display'
            and len(protocols)==2 and protocols[0]=='quizblast-player'
        else None
    )
    with telemetry.measure('ws_accept'):
        await websocket.accept(subprotocol=negotiated_protocol)
    if not clean_name or (clean_name.casefold() in {'host','display'} and player_name!=clean_name):
        await websocket.send_json({'type':'join_error','reason':'invalid_name'}); await websocket.close(); return
    if room_pin not in rooms:
        with db_session() as db:
            record=db.get(GameRoom,room_pin)
            reason='room_closed' if record and record.phase=='closed' else 'room_not_found'
        await websocket.send_json({'type':'join_error','reason':reason}); await websocket.close(); return
    if websocket.query_params.get('instance') != room_instance_map[room_pin]:
        await websocket.send_json({'type':'join_error','reason':'room_instance_mismatch'}); await websocket.close(); return
    if is_host:
        try:
            if len(protocols)!=2 or protocols[0]!='quizblast-host':
                raise HTTPException(status_code=401, detail='missing_host_token')
            email=require_authenticated_email(f'Bearer {protocols[1]}',SECRET_KEY,ALGORITHM)
            require_room_host(room_pin,email,rooms,room_host_map)
        except HTTPException:
            await websocket.send_json({'type':'join_error','reason':'host_unauthorized'}); await websocket.close(); return
        clean_name='HOST'
    elif clean_name.casefold()=='display':
        clean_name='DISPLAY'
    normalized_name=clean_name.casefold()
    existing={p['name'].strip().casefold() for p in rooms.get(room_pin,[])}
    old_display = None
    display_digest = None
    if normalized_name == 'display':
        protocol, credential = protocols if len(protocols) == 2 else ('', '')
        program = protocol == 'quizblast-program'
        if program:
            # The program key grants Display access only to the current quiz instance.
            with db_session() as db:
                run = db.query(EventRun).filter_by(display_key=credential).first() if len(credential) == 43 else None
                step = run.steps[run.cursor] if run and run.view == 'step' and 0 <= run.cursor < len(run.steps) else {}
                link = None
                if step.get('kind') == 'quiz':
                    link = (db.get(EventStepSession, (run.event_id, step['step_id'])) if step.get('quiz_id')
                            else db.get(EventGameSession, run.event_id))
                allowed = link and link.pin == room_pin and link.instance_id == room_instance_map[room_pin]
            if not allowed:
                await websocket.send_json({'type':'join_error','reason':'display_unauthorized'})
                await websocket.close()
                return
        else:
            allowed = False
            if protocol == 'quizblast-display-owner':
                try:
                    email = require_authenticated_email(f'Bearer {credential}', SECRET_KEY, ALGORITHM)
                    require_room_host(room_pin, email, rooms, room_host_map)
                    allowed = True
                except HTTPException:
                    pass
            elif protocol == 'quizblast-display' and len(credential) == 64 and credential.isascii():
                allowed = compare_digest(credential, room_display_key(room_instance_map[room_pin]))
            if not allowed:
                await websocket.send_json({'type':'join_error','reason':'display_unauthorized'})
                await websocket.close()
                return
        previous = next((p for p in rooms[room_pin] if p['name'] == 'DISPLAY'), None)
        if previous:
            # Only an authorized owner, room capability or current program
            # capability can replace an existing projection.
            old_display = previous['socket']
            rooms[room_pin] = remove_connection(rooms[room_pin], old_display)
    player_token=None
    returning_player=False
    if not is_host and normalized_name != 'display':
        supplied_token=(protocols[1] if len(protocols)==2 and protocols[0]=='quizblast-player' else None)
        if supplied_token and len(supplied_token)>128:
            await websocket.send_json({'type':'join_error','reason':'player_unauthorized'})
            await websocket.close()
            return
        with telemetry.measure('ws_admission_db'):
            clean_name, player_token, returning_player, reason = admit_quiz_player(
                room_pin, clean_name, supplied_token, websocket.query_params.get('instance'), raw_name=player_name)
        if reason:
            await websocket.send_json({'type':'join_error','reason':reason})
            await websocket.close()
            return
        if normalized_name in existing and returning_player:
            old_connections=[p['socket'] for p in rooms[room_pin]
                             if p['name'].casefold()==normalized_name]
            rooms[room_pin]=[p for p in rooms[room_pin]
                            if p['name'].casefold()!=normalized_name]
            for old_socket in old_connections:
                await close_replaced_socket(old_socket)
    if is_host and normalized_name in existing:
        old_connections=[p['socket'] for p in rooms[room_pin]
                         if p['name']=='HOST']
        rooms[room_pin]=[p for p in rooms[room_pin] if p['name']!='HOST']
        for old_socket in old_connections:
            await close_replaced_socket(old_socket)
    rooms[room_pin].append({'name':clean_name,'socket':websocket, 'display_digest':display_digest})
    if room_pin not in scores: scores[room_pin]={}
    if clean_name not in {'HOST','DISPLAY'} and clean_name not in scores[room_pin]:
        scores[room_pin][clean_name]=0
    try:
        if old_display is not None:
            with suppress(Exception):
                await old_display.close(code=4001, reason='display_replaced')
        if player_token:
            await websocket.send_json({'type':'player_session','token':player_token})
        with telemetry.measure('ws_roster'):
            await broadcast_players(room_pin)
        if is_host and room_pin not in pending_host_transitions and game_phase[room_pin]=='question' and question_deadline.get(room_pin) is None and remaining_seconds.get(room_pin) is not None:
            with db_session() as db:
                record=db.get(GameRoom,room_pin)
                resume_question(record)
                remaining_seconds[room_pin]=record.remaining_seconds
                question_deadline[room_pin]=record.deadline_epoch
                db.commit()
            q=get_room_questions(room_pin)[current_question_index[room_pin]]
            question_start_time[room_pin]=question_deadline[room_pin]-int(q['time'] or 15)
            for participant in tuple(rooms[room_pin]):
                await send_current_state(participant['socket'],room_pin,participant['name'])
        else:
            with telemetry.measure('ws_snapshot'):
                await send_current_state(websocket,room_pin,clean_name)
        if telemetry.enabled:
            elapsed = time.perf_counter() - entry_started
            telemetry.observe('ws_entry_to_ready', elapsed)
            if returning_player:
                telemetry.observe('ws_returning_entry_to_ready', elapsed)
        # A concurrent broadcast or session replacement can close this socket.
        while websocket.application_state is WebSocketState.CONNECTED:
            data=await websocket.receive_json()
            if not isinstance(data, dict): continue
            if data.get('type')=='answer':
                if clean_name in {'HOST','DISPLAY'}: continue
                idx=current_question_index.get(room_pin, 0)
                requested_index=data.get('index', idx)
                if type(requested_index) is not int or requested_index!=idx:
                    continue
                if game_phase.get(room_pin)!='question' or question_deadline.get(room_pin) is None:
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'rejected'})
                    continue
                if clean_name in answered_players[room_pin]:
                    await websocket.send_json({'type':'answer_status','index':current_question_index[room_pin],'status':'accepted'})
                    continue
                if room_pin in pending_host_transitions:
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'retry'})
                    continue
                if room_pin in pending_answers:
                    status = 'pending' if pending_answers[room_pin]['name']==clean_name else 'retry'
                    await websocket.send_json({'type':'answer_status','index':current_question_index[room_pin],'status':status})
                    continue
                selected_answer=valid_answer(data.get('answer'))
                if selected_answer is None:
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'rejected'})
                    continue
                try:
                    questions=get_room_questions(room_pin)
                except RETRYABLE_GAME_DB_ERRORS:
                    await websocket.send_json({'type':'answer_status','index':current_question_index[room_pin],'status':'retry'})
                    continue
                idx=current_question_index[room_pin]
                if idx>=len(questions):
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'rejected'})
                    continue
                q=questions[idx]; question_time=int(q['time'] or 15)
                started_at=question_start_time.get(room_pin)
                now=time.time()
                if not answer_is_open(started_at, question_time, now):
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'rejected'})
                    continue
                points=100+int(max(0,question_time-(now-started_at))*10) if selected_answer==q['correct'] else 0
                pending_answers[room_pin]={'name':clean_name,'index':idx,'answer':selected_answer,'points':points}
                try:
                    with telemetry.measure('answer_commit'):
                        commit_pending_answer(room_pin)
                except RETRYABLE_GAME_DB_ERRORS:
                    # The commit may have succeeded despite the lost acknowledgement.
                    # Keep the exact candidate and let the game loop replay it.
                    await websocket.send_json({'type':'answer_status','index':idx,'status':'pending'})
                    continue
                with telemetry.measure('answer_publish'):
                    await publish_answer(room_pin, clean_name, idx)
                # Yield only after the durable transition and its publication.
                # Never suspend while staging or rolling back game state.
                await asyncio.sleep(0)
    except WebSocketDisconnect:
        pass
    finally:
        if room_pin in rooms:
            rooms[room_pin]=remove_connection(rooms[room_pin],websocket)
            if is_host and room_pin not in pending_host_transitions and not any(p['name']=='HOST' for p in rooms[room_pin]) and game_phase.get(room_pin)=='question':
                with db_session() as db:
                    record=db.get(GameRoom,room_pin)
                    pause_question(record)
                    remaining_seconds[room_pin]=record.remaining_seconds
                    question_deadline[room_pin]=None
                    db.commit()
                question_start_time[room_pin]=None
                await safe_broadcast_json(room_pin, {'type':'game_paused',
                    'remaining':remaining_seconds[room_pin]})
            await broadcast_players(room_pin)


async def send_current_state(websocket,room_pin,player_name):
    phase=game_phase.get(room_pin)
    idx=current_question_index[room_pin]
    questions=get_room_questions(room_pin)
    if phase in {'question','result','leaderboard'} and idx<len(questions):
        q=questions[idx]
        deadline=question_deadline.get(room_pin)
        now=time.time()
        time_left=max(0,deadline-now) if deadline is not None else remaining_seconds.get(room_pin)
        duration=int(q['time'] or 15)
        if time_left is not None:
            await websocket.send_json({'type':'question','is_snapshot':True,'question':q['question'],
                'image_url':q.get('image_url'),'image_alt_text':q.get('image_alt_text'),'options':q['options'],'index':idx,
                'question_count':len(questions),
                'time':min(duration,time_left) if phase=='question' else 0,
                'question_duration':duration,
                'preparation_remaining':max(0,time_left-duration) if phase=='question' else 0,
                'deadline_epoch':deadline if phase=='question' else None,
                'server_time_epoch':now,
                'paused':phase=='question' and deadline is None,
                'answered':player_name in answered_players[room_pin],
                'answer_pending':room_pin in pending_answers and pending_answers[room_pin]['name']==player_name})
        await websocket.send_json({'type':'answer_count',
            'count':len(answered_players[room_pin]),'total':visible_player_count(room_pin)})
        if phase in {'result', 'leaderboard'}:
            await websocket.send_json({'type':'question_result','correct':q['correct'],
                'stats':answer_stats_map[room_pin],'explanation':q.get('explanation')})
        await websocket.send_json({'type':'leaderboard',
            'scores':sorted(scores[room_pin].items(),key=lambda x:x[1],reverse=True)})
        await websocket.send_json({'type':'game_stage', 'phase': phase, 'index': idx})
    elif phase=='completed':
        await websocket.send_json({'type':'leaderboard',
            'scores':sorted(scores[room_pin].items(),key=lambda x:x[1],reverse=True)})
        await websocket.send_json({'type':'game_over'})

def persist_loop_transition(room_pin, updates):
    """Publish no in-memory transition until its persistence succeeds.

    No await occurs while staging or restoring state. Retrying the same
    question/result state is safe even if the commit acknowledgement was lost.
    """
    previous = [(state, state[room_pin]) for state, _ in updates]
    for state, value in updates:
        state[room_pin] = value
    try:
        save_game(room_pin)
    except BaseException:
        for state, value in previous:
            state[room_pin] = value
        raise


async def apply_pending_host_transition(room_pin):
    intent = pending_host_transitions[room_pin]
    advance = isinstance(intent, tuple) and intent[0] == 'next'
    target = intent[2] if advance else intent
    updates = [(game_phase, target)]
    if advance:
        updates.append((current_question_index, intent[1]))
    if advance or target == 'completed':
        updates.extend(((waiting_next_question, False), (question_start_time, None),
                        (remaining_seconds, None), (question_deadline, None)))
    # No await until durable save succeeds; on ambiguous commit retain the
    # intent and replay the absolute transition, not a different game state.
    if advance:
        with telemetry.measure('advance_request_db'):
            persist_loop_transition(room_pin, updates)
    else:
        persist_loop_transition(room_pin, updates)
    del pending_host_transitions[room_pin]
    if target == 'completed':
        task = game_tasks.pop(room_pin, None)
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()
        with telemetry.measure('advance_final_ws') if advance else nullcontext():
            await safe_broadcast_json(room_pin, {
                'type': 'leaderboard',
                'scores': sorted(scores[room_pin].items(), key=lambda x: x[1], reverse=True),
            })
            await safe_broadcast_json(room_pin, {'type': 'game_over'})
    elif target == 'leaderboard':
        await safe_broadcast_json(room_pin, {
            'type': 'game_stage', 'phase': 'leaderboard',
            'index': current_question_index[room_pin],
        })
    # For an intermediate advance, the existing game loop publishes the
    # next question only after its own durable preparation checkpoint.


async def request_host_transition(room_pin, target):
    pending_host_transitions[room_pin] = target
    try:
        await apply_pending_host_transition(room_pin)
    except RETRYABLE_GAME_DB_ERRORS:
        # Keep the intent frozen until the loop or same authorized request retries.
        raise HTTPException(503, detail='host_transition_pending') from None


async def game_loop(room_pin):
    database_unavailable = False
    while game_phase.get(room_pin) in {'question','result','leaderboard'}:
        try:
            if not await game_loop_step(room_pin):
                break
        except RETRYABLE_GAME_DB_ERRORS:
            # Fresh sessions on retry; never print exception details or URLs.
            if not database_unavailable:
                logging.getLogger('quizblast.game').warning('Game loop database operation unavailable; retrying')
            database_unavailable = True
            await asyncio.sleep(1)
        except Exception:
            # Do not retry permanent defects or expose exception text/SQL/URLs.
            logging.getLogger('quizblast.game').error('Game loop terminated unexpectedly; operator recovery required')
            raise
        else:
            if database_unavailable:
                logging.getLogger('quizblast.game').info('Game loop database operation recovered')
                database_unavailable = False


def commit_pending_answer(room_pin):
    """Retry the same absolute answer state, never increment a committed candidate twice."""
    pending=pending_answers[room_pin]
    if game_phase.get(room_pin)!='question' or current_question_index[room_pin]!=pending['index']:
        raise RuntimeError('pending_answer_phase_mismatch')
    name=pending['name']
    updated_scores=dict(scores[room_pin])
    updated_scores[name]+=pending['points']
    updated_stats=list(answer_stats_map[room_pin])
    updated_stats[pending['answer']]+=1
    persist_loop_transition(room_pin, (
        (scores, updated_scores),
        (answer_stats_map, updated_stats),
        (answered_players, answered_players[room_pin] | {name}),
    ))
    del pending_answers[room_pin]


async def publish_answer(room_pin, name, index):
    for participant in tuple(rooms.get(room_pin, [])):
        if participant['name']==name:
            with suppress(Exception):
                await participant['socket'].send_json({'type':'answer_status','index':index,'status':'accepted'})
    await safe_broadcast_json(room_pin, {'type':'answer_count','count':len(answered_players[room_pin]),'total':visible_player_count(room_pin)})
    # During a question only the answerer needs immediate ranking data.
    # Reconnect snapshots and result/final broadcasts still carry the full ranking.
    if game_phase.get(room_pin) != 'question' or current_question_index.get(room_pin) != index:
        return
    for participant in tuple(rooms.get(room_pin, [])):
        if participant['name'] == name:
            with suppress(Exception):
                await participant['socket'].send_json({
                    'type': 'leaderboard',
                    'scores': sorted(scores[room_pin].items(), key=lambda x: x[1], reverse=True),
                })


async def game_loop_step(room_pin):
    if room_pin in pending_host_transitions:
        await apply_pending_host_transition(room_pin)
        return game_phase.get(room_pin) != 'completed'
    if room_pin in pending_answers:
        pending=pending_answers[room_pin]
        commit_pending_answer(room_pin)
        await publish_answer(room_pin, pending['name'], pending['index'])
        return True
    if game_phase[room_pin] in {'result','leaderboard'}:
        await asyncio.sleep(0.1)
        return True
    questions=get_room_questions(room_pin); idx=current_question_index[room_pin]
    if idx>=len(questions):
        return False
    if question_deadline.get(room_pin) is None:
        if remaining_seconds.get(room_pin) is None and any(
            p['name']=='HOST' for p in rooms.get(room_pin,[])
        ):
            await send_question(room_pin)
        else:
            await asyncio.sleep(0.1)
        return True
    if time.time()<question_deadline[room_pin]:
        with db_session() as db:
            record=db.get(GameRoom,room_pin)
            checkpoint_question(record)
            remaining=record.remaining_seconds
            db.commit()
        remaining_seconds[room_pin]=remaining
        await asyncio.sleep(min(0.25,max(0,question_deadline[room_pin]-time.time())))
        return True
    persist_loop_transition(room_pin, (
        (question_start_time, None),
        (question_deadline, None),
        (remaining_seconds, 0),
        (game_phase, 'result'),
        (waiting_next_question, True),
    ))
    q=questions[idx]
    await safe_broadcast_json(room_pin, {'type':'question_result','correct':q['correct'],'stats':answer_stats_map[room_pin],'explanation':q.get('explanation')})
    leaderboard=sorted(scores[room_pin].items(), key=lambda x:x[1], reverse=True)
    await safe_broadcast_json(room_pin, {'type':'leaderboard','scores':leaderboard})
    await safe_broadcast_json(room_pin, {'type':'game_stage', 'phase':'result', 'index':idx})
    return True


async def send_question(room_pin):
    questions=get_room_questions(room_pin); idx=current_question_index.get(room_pin,0)
    if idx>=len(questions): return
    q=questions[idx]
    question_time=int(q['time'] or 15)
    started_at=time.time()+QUESTION_PREPARATION_SECONDS
    with telemetry.measure('advance_prepare_db'):
        persist_loop_transition(room_pin, (
            (answered_players, set()),
            (answer_stats_map, [0,0,0,0]),
            (question_start_time, started_at),
            (remaining_seconds, question_time+QUESTION_PREPARATION_SECONDS),
            (question_deadline, started_at+question_time),
        ))
    with telemetry.measure('advance_question_ws'):
        await safe_broadcast_json(room_pin, {'type':'question','question':q['question'],'image_url':q.get('image_url'),'image_alt_text':q.get('image_alt_text'),'options':q['options'],'index':idx,'question_count':len(questions),'time':q['time'],'question_duration':question_time,'preparation_remaining':max(0,started_at-time.time()),'deadline_epoch':question_deadline[room_pin],'server_time_epoch':time.time()})


async def safe_broadcast_json(room_pin, payload):
    metric = {'players': 'broadcast_roster', 'answer_count': 'broadcast_answer_count'}.get(payload.get('type'), 'broadcast_other')
    with telemetry.measure(metric):
        await send_to_room(rooms, room_pin, payload)

async def broadcast_players(room_pin):
    await safe_broadcast_json(room_pin, {'type':'players','players':[p['name'] for p in rooms.get(room_pin,[])]})
