"""SR03 F-04: idempotent PostgreSQL integrity upgrade for existing Survey tables.

Only new Survey tables/constraints. Abort on existing answer rows rather than
silently altering historical data or validating ambiguous membership.
"""
from sqlalchemy import inspect, text


def ensure_survey_answer_integrity(engine):
    if engine.dialect.name != 'postgresql':
        # New SQLite test databases already receive metadata constraints via create_all.
        # SQLite table alteration needs a dedicated rebuild; never claim otherwise.
        return
    with engine.begin() as db:
        # A transaction-wide lock protects the check+schema change against races
        # with another process starting this application at the same time.
        db.execute(text("SELECT pg_advisory_xact_lock(78290304)"))
        # After the upgrade, legitimate accepted answers must survive restarts.
        # Refuse ambiguous existing answers only if a required constraint is missing.
        required = (
            ('survey_participants', 'uq_survey_participant_id_session'),
            ('survey_answers', 'fk_survey_answer_participant_session'),
            ('survey_answers', 'fk_survey_answer_session_question'),
            ('survey_answers', 'ck_survey_answer_option_index'),
        )
        missing = [
            (table, name) for table, name in required
            if not db.execute(text(
                "SELECT 1 FROM pg_constraint "
                "WHERE conrelid=to_regclass(:table) AND conname=:name"),
                {'table': table, 'name': name}).first()
        ]
        if not missing:
            return
        answer_count = db.execute(text("SELECT count(*) FROM survey_answers")).scalar_one()
        if answer_count:
            # Pre-upgrade answers cannot be silently reinterpreted.
            raise RuntimeError('survey_integrity_manual_migration_required')

        # Earlier SURVEY-03A sessions may exist without relational snapshot rows.
        # Bind immutable session-question identities to their frozen JSON, not
        # mutable draft questions. Conflicts stop startup, fail-closed.
        rows = db.execute(text("SELECT id, snapshot FROM survey_sessions")).all()
        for session_id, snapshot in rows:
            questions = snapshot.get('questions', [])
            if not isinstance(questions, list) or not questions:
                raise RuntimeError('survey_integrity_invalid_session_snapshot')
            ids = set()
            for question in questions:
                question_id = question.get('id')
                options = question.get('options')
                if (not isinstance(question_id, str) or len(question_id) != 32
                        or question_id in ids or not isinstance(options, list)
                        or not 2 <= len(options) <= 6):
                    raise RuntimeError('survey_integrity_invalid_session_snapshot')
                ids.add(question_id)
                db.execute(text(
                    "INSERT INTO survey_session_questions "
                    "(id, session_id, question_id, option_count) "
                    "VALUES (md5(:session_id || ':' || :question_id), "
                    ":session_id, :question_id, :count) "
                    "ON CONFLICT (session_id, question_id) DO NOTHING"),
                    {'session_id': session_id, 'question_id': question_id,
                     'count': len(options)})
                actual = db.execute(text(
                    "SELECT option_count FROM survey_session_questions "
                    "WHERE session_id=:session_id AND question_id=:question_id"),
                    {'session_id': session_id, 'question_id': question_id}).scalar_one()
                if actual != len(options):
                    raise RuntimeError('survey_integrity_snapshot_mismatch')

        def missing_constraint(table, constraint):
            return not db.execute(text(
                "SELECT 1 FROM pg_constraint "
                "WHERE conrelid=to_regclass(:table) AND conname=:name"),
                {'table': table, 'name': constraint}).first()

        if missing_constraint('survey_participants', 'uq_survey_participant_id_session'):
            db.execute(text(
                "ALTER TABLE survey_participants "
                "ADD CONSTRAINT uq_survey_participant_id_session UNIQUE (id, session_id)"))
        if missing_constraint('survey_answers', 'fk_survey_answer_participant_session'):
            db.execute(text(
                "ALTER TABLE survey_answers "
                "ADD CONSTRAINT fk_survey_answer_participant_session "
                "FOREIGN KEY (participant_id, session_id) "
                "REFERENCES survey_participants(id, session_id) ON DELETE CASCADE"))
        if missing_constraint('survey_answers', 'fk_survey_answer_session_question'):
            db.execute(text(
                "ALTER TABLE survey_answers "
                "ADD CONSTRAINT fk_survey_answer_session_question "
                "FOREIGN KEY (session_id, question_id) "
                "REFERENCES survey_session_questions(session_id, question_id) "
                "ON DELETE CASCADE"))
        if missing_constraint('survey_answers', 'ck_survey_answer_option_index'):
            db.execute(text(
                "ALTER TABLE survey_answers "
                "ADD CONSTRAINT ck_survey_answer_option_index "
                "CHECK (option_index BETWEEN 0 AND 5)"))
