"""SR03 F-13: fail-closed schema contract for additive Survey migrations.

create_all creates absent tables but does not upgrade existing columns or
constraints. Inspect the live PostgreSQL schema after the vetted F-04 upgrade.
Never auto-drop or rewrite user data to satisfy an unexpected schema drift.
"""
from sqlalchemy import inspect

SURVEY_TABLES = (
    'survey_forms', 'survey_questions', 'survey_sessions',
    'survey_session_questions', 'survey_participants',
    'survey_answers', 'survey_import_batches',
)

# Explicit cross-row guarantees must not silently disappear on a restored DB.
REQUIRED_CONSTRAINTS = {
    'survey_questions': {'uq_survey_question_position'},
    'survey_session_questions': {
        'uq_survey_session_question', 'ck_survey_session_question_option_count'},
    'survey_participants': {
        'uq_survey_participant_join', 'uq_survey_participant_id_session'},
    'survey_answers': {
        'uq_survey_answer_once', 'fk_survey_answer_participant_session',
        'fk_survey_answer_session_question', 'ck_survey_answer_option_index'},
    'survey_import_batches': {'uq_survey_import_owner_file_mode'},
}


def collect_survey_schema_issues(inspector, models):
    """Pure snapshot comparison; safe to exercise with synthetic drift in CI."""
    issues = []
    model_map = {model.__tablename__: model for model in models}
    for table in SURVEY_TABLES:
        if table not in model_map:
            issues.append(f'model_missing:{table}')
            continue
        if not inspector.has_table(table):
            issues.append(f'table_missing:{table}')
            continue
        actual = {column['name']: column for column in inspector.get_columns(table)}
        expected = model_map[table].__table__.columns
        for column in expected:
            found = actual.get(column.name)
            if found is None:
                issues.append(f'column_missing:{table}.{column.name}')
                continue
            if not column.nullable and found.get('nullable', True):
                issues.append(f'nullability_weak:{table}.{column.name}')
        # Deterministic explicit names only; default system-generated primary
        # keys and unnamed FKs are not portable across database restores.
        constraints = set()
        for entry in inspector.get_unique_constraints(table):
            if entry.get('name'):
                constraints.add(entry['name'])
        for entry in inspector.get_foreign_keys(table):
            if entry.get('name'):
                constraints.add(entry['name'])
        for entry in inspector.get_check_constraints(table):
            if entry.get('name'):
                constraints.add(entry['name'])
        for required in sorted(REQUIRED_CONSTRAINTS.get(table, ())):
            if required not in constraints:
                issues.append(f'constraint_missing:{table}.{required}')
    return issues


def verify_survey_schema(engine, models):
    if engine.dialect.name != 'postgresql':
        return  # Production is PostgreSQL; SQLite is not a supported migration target.
    findings = collect_survey_schema_issues(inspect(engine), models)
    if findings:
        # No PII or SQL connection secrets in the error detail.
        raise RuntimeError('survey_integrity_schema_drift:' + ','.join(findings))
