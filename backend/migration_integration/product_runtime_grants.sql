-- A04-S08 CI-only role grants on qb_product_fresh after target guard.
REVOKE ALL ON DATABASE qb_product_fresh FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE qb_product_fresh TO qb_test_product_runtime;
GRANT USAGE ON SCHEMA public, qb_migration TO qb_test_product_runtime;
GRANT SELECT, INSERT ON TABLE
 public.closed_room_retention, public.event_agendas, public.event_decks,
 public.event_drafts, public.event_game_sessions, public.event_presentation_retention,
 public.event_quiz_selections, public.event_reports, public.event_runs,
 public.event_step_reports, public.event_step_sessions, public.game_players,
 public.game_room_identities, public.game_rooms, public.import_history,
 public.poll_definitions, public.poll_import_batches, public.poll_participants,
 public.poll_sessions, public.poll_votes, public.published_quiz_sets, public.questions,
 public.quiz_reports, public.quizzes, public.users TO qb_test_product_runtime;
GRANT DELETE ON TABLE
 public.closed_room_retention, public.event_agendas, public.event_decks,
 public.event_drafts, public.event_presentation_retention, public.event_quiz_selections,
 public.event_reports, public.event_step_reports, public.game_players,
 public.game_room_identities, public.game_rooms, public.questions,
 public.quiz_reports, public.quizzes TO qb_test_product_runtime;
GRANT UPDATE (steps) ON public.event_agendas TO qb_test_product_runtime;
GRANT UPDATE (agenda_unlinked_since) ON public.event_decks TO qb_test_product_runtime;
GRANT UPDATE (title,organization,scheduled_at,revision,updated_at) ON public.event_drafts TO qb_test_product_runtime;
GRANT UPDATE (qb_lock_constant) ON public.event_game_sessions TO qb_test_product_runtime;
GRANT UPDATE (preference,program_completed_at) ON public.event_presentation_retention TO qb_test_product_runtime;
GRANT UPDATE (quiz_id) ON public.event_quiz_selections TO qb_test_product_runtime;
GRANT UPDATE (steps,cursor,view,revision) ON public.event_runs TO qb_test_product_runtime;
GRANT UPDATE (qb_lock_constant) ON public.event_step_sessions TO qb_test_product_runtime;
GRANT UPDATE (score,answered_question_index) ON public.game_players TO qb_test_product_runtime;
GRANT UPDATE (phase,question_index,answer_stats,remaining_seconds,deadline_epoch) ON public.game_rooms TO qb_test_product_runtime;
GRANT UPDATE (status) ON public.poll_sessions TO qb_test_product_runtime;
GRANT UPDATE (qb_lock_constant) ON public.published_quiz_sets TO qb_test_product_runtime;
GRANT UPDATE (question,image_url,image_alt_text,explanation,option1,option2,option3,option4,correct,time) ON public.questions TO qb_test_product_runtime;
GRANT UPDATE (qb_lock_constant) ON public.quizzes TO qb_test_product_runtime;
GRANT USAGE ON SEQUENCE public.import_history_id_seq,public.published_quiz_sets_id_seq,
 public.questions_id_seq,public.quizzes_id_seq,public.users_id_seq TO qb_test_product_runtime;
GRANT SELECT ON qb_migration.alembic_version TO qb_test_product_runtime;
