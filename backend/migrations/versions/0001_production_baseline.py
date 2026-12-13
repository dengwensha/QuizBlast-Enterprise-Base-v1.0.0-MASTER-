"""Immutable PostgreSQL baseline for QuizBlast (QB-SBC-V1).

Revision ID: 0001_baseline
Revises: None
Source contract SHA256:
398f42cfea2c6f0d4e9f11932b3f26ce1fb04c34230b855cbc4ac1a71c11d9ff

Structural DDL only; no application imports or data migration.
The Foundation env.py execution lock remains mandatory.
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

# Frozen SQL statements, independent of application models and contract files.
DDL = (
    "CREATE SEQUENCE \"public\".\"import_history_id_seq\" AS integer START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE",
    "CREATE SEQUENCE \"public\".\"published_quiz_sets_id_seq\" AS integer START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE",
    "CREATE SEQUENCE \"public\".\"questions_id_seq\" AS integer START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE",
    "CREATE SEQUENCE \"public\".\"quizzes_id_seq\" AS integer START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE",
    "CREATE SEQUENCE \"public\".\"users_id_seq\" AS integer START WITH 1 INCREMENT BY 1 MINVALUE 1 MAXVALUE 2147483647 CACHE 1 NO CYCLE",
    "CREATE TABLE \"public\".\"closed_room_retention\" (\n    \"pin\" character varying(6) NOT NULL,\n    \"closed_at\" double precision NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_agendas\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"steps\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_decks\" (\n    \"id\" character varying(32) NOT NULL,\n    \"event_id\" character varying(32) NOT NULL,\n    \"name\" character varying(160) NOT NULL,\n    \"agenda_unlinked_since\" timestamp with time zone,\n    \"page_count\" integer NOT NULL,\n    \"pages\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_drafts\" (\n    \"id\" character varying(32) NOT NULL,\n    \"owner_id\" integer NOT NULL,\n    \"title\" character varying(160) NOT NULL,\n    \"organization\" character varying(160),\n    \"scheduled_at\" timestamp with time zone,\n    \"revision\" integer NOT NULL,\n    \"created_at\" timestamp with time zone NOT NULL,\n    \"updated_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_game_sessions\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"pin\" character varying(6) NOT NULL,\n    \"instance_id\" character varying(32) NOT NULL,\n    \"quiz_id\" integer NOT NULL,\n    \"created_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_presentation_retention\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"preference\" character varying(24),\n    \"program_completed_at\" timestamp with time zone\n)",
    "CREATE TABLE \"public\".\"event_quiz_selections\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"quiz_id\" integer NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_reports\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"event_title\" character varying(160) NOT NULL,\n    \"quiz_title\" character varying NOT NULL,\n    \"completed_at\" timestamp with time zone NOT NULL,\n    \"expires_at\" timestamp with time zone NOT NULL,\n    \"ranking\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_runs\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"display_key\" character varying(64) NOT NULL,\n    \"title\" character varying(160) NOT NULL,\n    \"steps\" json NOT NULL,\n    \"cursor\" integer NOT NULL,\n    \"view\" character varying(16) NOT NULL,\n    \"revision\" integer NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_step_reports\" (\n    \"instance_id\" character varying(32) NOT NULL,\n    \"event_title\" character varying(160) NOT NULL,\n    \"quiz_title\" character varying NOT NULL,\n    \"completed_at\" timestamp with time zone NOT NULL,\n    \"expires_at\" timestamp with time zone NOT NULL,\n    \"ranking\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"event_step_sessions\" (\n    \"event_id\" character varying(32) NOT NULL,\n    \"step_id\" character varying(36) NOT NULL,\n    \"pin\" character varying(6) NOT NULL,\n    \"instance_id\" character varying(32) NOT NULL,\n    \"quiz_id\" integer NOT NULL\n)",
    "CREATE TABLE \"public\".\"game_players\" (\n    \"room_pin\" character varying(6) NOT NULL,\n    \"name\" character varying NOT NULL,\n    \"token_hash\" character varying(64) NOT NULL,\n    \"score\" integer NOT NULL,\n    \"answered_question_index\" integer\n)",
    "CREATE TABLE \"public\".\"game_room_identities\" (\n    \"pin\" character varying(6) NOT NULL,\n    \"instance_id\" character varying(32) NOT NULL\n)",
    "CREATE TABLE \"public\".\"game_rooms\" (\n    \"pin\" character varying(6) NOT NULL,\n    \"quiz_id\" integer NOT NULL,\n    \"host_email\" character varying NOT NULL,\n    \"phase\" character varying(16) NOT NULL,\n    \"question_index\" integer NOT NULL,\n    \"remaining_seconds\" double precision,\n    \"deadline_epoch\" double precision,\n    \"answer_stats\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"import_history\" (\n    \"id\" integer DEFAULT nextval('public.import_history_id_seq'::regclass) NOT NULL,\n    \"session_id\" character varying NOT NULL,\n    \"filename\" character varying,\n    \"owner_email\" character varying,\n    \"quiz_id\" integer NOT NULL,\n    \"created_at\" timestamp without time zone NOT NULL,\n    \"total_rows\" integer,\n    \"imported_rows\" integer,\n    \"skipped_rows\" integer,\n    \"warning_rows\" integer,\n    \"error_rows\" integer,\n    \"status\" character varying,\n    \"message\" character varying\n)",
    "CREATE TABLE \"public\".\"poll_definitions\" (\n    \"id\" character varying(32) NOT NULL,\n    \"owner_id\" integer NOT NULL,\n    \"question\" character varying(500) NOT NULL,\n    \"options\" json NOT NULL,\n    \"revision\" integer NOT NULL,\n    \"created_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"poll_import_batches\" (\n    \"id\" character varying(32) NOT NULL,\n    \"owner_id\" integer NOT NULL,\n    \"file_sha256\" character varying(64) NOT NULL,\n    \"poll_ids\" json NOT NULL,\n    \"created_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"poll_participants\" (\n    \"id\" character varying(32) NOT NULL,\n    \"session_id\" character varying(32) NOT NULL,\n    \"join_key_digest\" character varying(64) NOT NULL,\n    \"token_digest\" character varying(64) NOT NULL,\n    \"joined_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"poll_sessions\" (\n    \"id\" character varying(32) NOT NULL,\n    \"poll_id\" character varying(32) NOT NULL,\n    \"definition_revision\" integer NOT NULL,\n    \"invite_digest\" character varying(64) NOT NULL,\n    \"display_digest\" character varying(64),\n    \"status\" character varying(16) NOT NULL,\n    \"created_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"poll_votes\" (\n    \"id\" character varying(32) NOT NULL,\n    \"session_id\" character varying(32) NOT NULL,\n    \"participant_id\" character varying(32) NOT NULL,\n    \"option_index\" integer NOT NULL,\n    \"accepted_at\" timestamp with time zone NOT NULL\n)",
    "CREATE TABLE \"public\".\"published_quiz_sets\" (\n    \"id\" integer DEFAULT nextval('public.published_quiz_sets_id_seq'::regclass) NOT NULL,\n    \"quiz_id\" integer NOT NULL,\n    \"slug\" character varying NOT NULL,\n    \"description\" character varying,\n    \"topic\" character varying NOT NULL,\n    \"audience\" character varying NOT NULL,\n    \"difficulty\" character varying NOT NULL,\n    \"collection\" character varying,\n    \"stage\" character varying,\n    \"grade\" integer,\n    \"subject\" character varying,\n    \"school_topic\" character varying,\n    \"version\" integer NOT NULL,\n    \"is_published\" boolean NOT NULL\n)",
    "CREATE TABLE \"public\".\"questions\" (\n    \"id\" integer DEFAULT nextval('public.questions_id_seq'::regclass) NOT NULL,\n    \"quiz_id\" integer,\n    \"question\" character varying NOT NULL,\n    \"image_url\" character varying,\n    \"image_alt_text\" character varying,\n    \"explanation\" character varying,\n    \"option1\" character varying NOT NULL,\n    \"option2\" character varying NOT NULL,\n    \"option3\" character varying NOT NULL,\n    \"option4\" character varying NOT NULL,\n    \"correct\" integer NOT NULL,\n    \"time\" integer\n)",
    "CREATE TABLE \"public\".\"quiz_reports\" (\n    \"id\" character varying(32) NOT NULL,\n    \"instance_id\" character varying(32) NOT NULL,\n    \"pin\" character varying(6) NOT NULL,\n    \"host_email\" character varying NOT NULL,\n    \"quiz_id\" integer NOT NULL,\n    \"quiz_title\" character varying NOT NULL,\n    \"completed_at\" timestamp with time zone NOT NULL,\n    \"expires_at\" timestamp with time zone NOT NULL,\n    \"ranking\" json NOT NULL\n)",
    "CREATE TABLE \"public\".\"quizzes\" (\n    \"id\" integer DEFAULT nextval('public.quizzes_id_seq'::regclass) NOT NULL,\n    \"title\" character varying NOT NULL,\n    \"owner_email\" character varying\n)",
    "CREATE TABLE \"public\".\"users\" (\n    \"id\" integer DEFAULT nextval('public.users_id_seq'::regclass) NOT NULL,\n    \"email\" character varying NOT NULL,\n    \"password_hash\" character varying NOT NULL\n)",
    "ALTER SEQUENCE \"public\".\"import_history_id_seq\" OWNED BY \"public\".\"import_history\".\"id\"",
    "ALTER SEQUENCE \"public\".\"published_quiz_sets_id_seq\" OWNED BY \"public\".\"published_quiz_sets\".\"id\"",
    "ALTER SEQUENCE \"public\".\"questions_id_seq\" OWNED BY \"public\".\"questions\".\"id\"",
    "ALTER SEQUENCE \"public\".\"quizzes_id_seq\" OWNED BY \"public\".\"quizzes\".\"id\"",
    "ALTER SEQUENCE \"public\".\"users_id_seq\" OWNED BY \"public\".\"users\".\"id\"",
    "ALTER TABLE \"public\".\"closed_room_retention\" ADD CONSTRAINT \"closed_room_retention_pkey\" PRIMARY KEY (pin)",
    "ALTER TABLE \"public\".\"event_agendas\" ADD CONSTRAINT \"event_agendas_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_decks\" ADD CONSTRAINT \"event_decks_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"event_drafts\" ADD CONSTRAINT \"event_drafts_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"event_game_sessions\" ADD CONSTRAINT \"event_game_sessions_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_presentation_retention\" ADD CONSTRAINT \"event_presentation_retention_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_quiz_selections\" ADD CONSTRAINT \"event_quiz_selections_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_reports\" ADD CONSTRAINT \"event_reports_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_runs\" ADD CONSTRAINT \"event_runs_pkey\" PRIMARY KEY (event_id)",
    "ALTER TABLE \"public\".\"event_step_reports\" ADD CONSTRAINT \"event_step_reports_pkey\" PRIMARY KEY (instance_id)",
    "ALTER TABLE \"public\".\"event_step_sessions\" ADD CONSTRAINT \"event_step_sessions_pkey\" PRIMARY KEY (event_id, step_id)",
    "ALTER TABLE \"public\".\"game_players\" ADD CONSTRAINT \"game_players_pkey\" PRIMARY KEY (room_pin, name)",
    "ALTER TABLE \"public\".\"game_room_identities\" ADD CONSTRAINT \"game_room_identities_pkey\" PRIMARY KEY (pin)",
    "ALTER TABLE \"public\".\"game_rooms\" ADD CONSTRAINT \"game_rooms_pkey\" PRIMARY KEY (pin)",
    "ALTER TABLE \"public\".\"import_history\" ADD CONSTRAINT \"import_history_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"poll_definitions\" ADD CONSTRAINT \"poll_definitions_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"poll_import_batches\" ADD CONSTRAINT \"poll_import_batches_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"poll_participants\" ADD CONSTRAINT \"poll_participants_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"poll_sessions\" ADD CONSTRAINT \"poll_sessions_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"poll_votes\" ADD CONSTRAINT \"poll_votes_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"published_quiz_sets\" ADD CONSTRAINT \"published_quiz_sets_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"questions\" ADD CONSTRAINT \"questions_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"quiz_reports\" ADD CONSTRAINT \"quiz_reports_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"quizzes\" ADD CONSTRAINT \"quizzes_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"users\" ADD CONSTRAINT \"users_pkey\" PRIMARY KEY (id)",
    "ALTER TABLE \"public\".\"event_game_sessions\" ADD CONSTRAINT \"event_game_sessions_instance_id_key\" UNIQUE (instance_id)",
    "ALTER TABLE \"public\".\"event_runs\" ADD CONSTRAINT \"event_runs_display_key_key\" UNIQUE (display_key)",
    "ALTER TABLE \"public\".\"event_step_sessions\" ADD CONSTRAINT \"event_step_sessions_instance_id_key\" UNIQUE (instance_id)",
    "ALTER TABLE \"public\".\"game_room_identities\" ADD CONSTRAINT \"game_room_identities_instance_id_key\" UNIQUE (instance_id)",
    "ALTER TABLE \"public\".\"poll_import_batches\" ADD CONSTRAINT \"uq_poll_import_owner_file\" UNIQUE (owner_id, file_sha256)",
    "ALTER TABLE \"public\".\"poll_participants\" ADD CONSTRAINT \"uq_poll_participant_join\" UNIQUE (session_id, join_key_digest)",
    "ALTER TABLE \"public\".\"poll_sessions\" ADD CONSTRAINT \"poll_sessions_display_digest_key\" UNIQUE (display_digest)",
    "ALTER TABLE \"public\".\"poll_sessions\" ADD CONSTRAINT \"poll_sessions_invite_digest_key\" UNIQUE (invite_digest)",
    "ALTER TABLE \"public\".\"poll_votes\" ADD CONSTRAINT \"uq_poll_vote_once\" UNIQUE (session_id, participant_id)",
    "ALTER TABLE \"public\".\"published_quiz_sets\" ADD CONSTRAINT \"published_quiz_sets_quiz_id_key\" UNIQUE (quiz_id)",
    "ALTER TABLE \"public\".\"published_quiz_sets\" ADD CONSTRAINT \"published_quiz_sets_slug_key\" UNIQUE (slug)",
    "ALTER TABLE \"public\".\"users\" ADD CONSTRAINT \"users_email_key\" UNIQUE (email)",
    "ALTER TABLE \"public\".\"closed_room_retention\" ADD CONSTRAINT \"closed_room_retention_pin_fkey\" FOREIGN KEY (pin) REFERENCES \"public\".\"game_rooms\"(pin)",
    "ALTER TABLE \"public\".\"event_agendas\" ADD CONSTRAINT \"event_agendas_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_decks\" ADD CONSTRAINT \"event_decks_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_drafts\" ADD CONSTRAINT \"event_drafts_owner_id_fkey\" FOREIGN KEY (owner_id) REFERENCES \"public\".\"users\"(id)",
    "ALTER TABLE \"public\".\"event_game_sessions\" ADD CONSTRAINT \"event_game_sessions_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_presentation_retention\" ADD CONSTRAINT \"event_presentation_retention_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_quiz_selections\" ADD CONSTRAINT \"event_quiz_selections_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_reports\" ADD CONSTRAINT \"event_reports_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_game_sessions\"(event_id)",
    "ALTER TABLE \"public\".\"event_runs\" ADD CONSTRAINT \"event_runs_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"event_step_reports\" ADD CONSTRAINT \"event_step_reports_instance_id_fkey\" FOREIGN KEY (instance_id) REFERENCES \"public\".\"event_step_sessions\"(instance_id)",
    "ALTER TABLE \"public\".\"event_step_sessions\" ADD CONSTRAINT \"event_step_sessions_event_id_fkey\" FOREIGN KEY (event_id) REFERENCES \"public\".\"event_drafts\"(id)",
    "ALTER TABLE \"public\".\"game_players\" ADD CONSTRAINT \"game_players_room_pin_fkey\" FOREIGN KEY (room_pin) REFERENCES \"public\".\"game_rooms\"(pin)",
    "ALTER TABLE \"public\".\"game_room_identities\" ADD CONSTRAINT \"game_room_identities_pin_fkey\" FOREIGN KEY (pin) REFERENCES \"public\".\"game_rooms\"(pin)",
    "ALTER TABLE \"public\".\"poll_definitions\" ADD CONSTRAINT \"poll_definitions_owner_id_fkey\" FOREIGN KEY (owner_id) REFERENCES \"public\".\"users\"(id)",
    "ALTER TABLE \"public\".\"poll_import_batches\" ADD CONSTRAINT \"poll_import_batches_owner_id_fkey\" FOREIGN KEY (owner_id) REFERENCES \"public\".\"users\"(id)",
    "ALTER TABLE \"public\".\"poll_participants\" ADD CONSTRAINT \"poll_participants_session_id_fkey\" FOREIGN KEY (session_id) REFERENCES \"public\".\"poll_sessions\"(id)",
    "ALTER TABLE \"public\".\"poll_sessions\" ADD CONSTRAINT \"poll_sessions_poll_id_fkey\" FOREIGN KEY (poll_id) REFERENCES \"public\".\"poll_definitions\"(id)",
    "ALTER TABLE \"public\".\"poll_votes\" ADD CONSTRAINT \"poll_votes_participant_id_fkey\" FOREIGN KEY (participant_id) REFERENCES \"public\".\"poll_participants\"(id)",
    "ALTER TABLE \"public\".\"poll_votes\" ADD CONSTRAINT \"poll_votes_session_id_fkey\" FOREIGN KEY (session_id) REFERENCES \"public\".\"poll_sessions\"(id)",
    "ALTER TABLE \"public\".\"published_quiz_sets\" ADD CONSTRAINT \"published_quiz_sets_quiz_id_fkey\" FOREIGN KEY (quiz_id) REFERENCES \"public\".\"quizzes\"(id)",
    "ALTER TABLE \"public\".\"questions\" ADD CONSTRAINT \"questions_quiz_id_fkey\" FOREIGN KEY (quiz_id) REFERENCES \"public\".\"quizzes\"(id)",
    "CREATE INDEX ix_event_decks_event_id ON public.event_decks USING btree (event_id)",
    "CREATE INDEX ix_event_drafts_owner_id ON public.event_drafts USING btree (owner_id)",
    "CREATE INDEX ix_import_history_id ON public.import_history USING btree (id)",
    "CREATE INDEX ix_import_history_owner_email ON public.import_history USING btree (owner_email)",
    "CREATE INDEX ix_import_history_quiz_id ON public.import_history USING btree (quiz_id)",
    "CREATE UNIQUE INDEX ix_import_history_session_id ON public.import_history USING btree (session_id)",
    "CREATE INDEX ix_poll_definitions_owner_id ON public.poll_definitions USING btree (owner_id)",
    "CREATE INDEX ix_poll_import_batches_owner_id ON public.poll_import_batches USING btree (owner_id)",
    "CREATE INDEX ix_poll_participants_session_id ON public.poll_participants USING btree (session_id)",
    "CREATE INDEX ix_poll_sessions_poll_id ON public.poll_sessions USING btree (poll_id)",
    "CREATE INDEX ix_poll_votes_session_id ON public.poll_votes USING btree (session_id)",
    "CREATE INDEX ix_questions_id ON public.questions USING btree (id)",
    "CREATE INDEX ix_quiz_reports_expires_at ON public.quiz_reports USING btree (expires_at)",
    "CREATE INDEX ix_quiz_reports_host_email ON public.quiz_reports USING btree (host_email)",
    "CREATE INDEX ix_quiz_reports_instance_id ON public.quiz_reports USING btree (instance_id)",
    "CREATE INDEX ix_quizzes_id ON public.quizzes USING btree (id)",
    "CREATE INDEX ix_users_id ON public.users USING btree (id)",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("Baseline requires PostgreSQL.")

    # Refuse an existing application schema; never adopt or overwrite it.
    existing = bind.execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f', 'c')
              AND c.relname <> 'alembic_version'
        )
    """)).scalar_one()
    if existing:
        raise RuntimeError("Baseline requires an empty application schema.")

    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("Automatic baseline downgrade is prohibited.")
