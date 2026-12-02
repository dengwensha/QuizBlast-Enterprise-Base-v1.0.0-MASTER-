"""SR03 F-13: actual PostgreSQL schema and injected drift assertions."""
import unittest
from unittest.mock import patch
from sqlalchemy import inspect

import app.main as main
from app.services.survey_schema_guard import (
    collect_survey_schema_issues, verify_survey_schema,
)


MODELS = (
    main.SurveyForm, main.SurveyQuestion, main.SurveySession,
    main.SurveyParticipant, main.SurveyAnswer,
    main.SurveyImportBatch, main.SurveySessionQuestion,
)


class MissingSchemaPart:
    """Delegate to the live inspector, altering exactly one observation."""
    def __init__(self, underlying, hide_table=None, hide_column=None, hide_constraint=None):
        self.underlying = underlying
        self.hide_table = hide_table
        self.hide_column = hide_column
        self.hide_constraint = hide_constraint

    def has_table(self, table):
        return table != self.hide_table and self.underlying.has_table(table)

    def get_columns(self, table):
        rows = self.underlying.get_columns(table)
        return [row for row in rows if (table, row['name']) != self.hide_column]

    def get_unique_constraints(self, table):
        rows = self.underlying.get_unique_constraints(table)
        return [row for row in rows if (table, row.get('name')) != self.hide_constraint]

    def get_foreign_keys(self, table):
        rows = self.underlying.get_foreign_keys(table)
        return [row for row in rows if (table, row.get('name')) != self.hide_constraint]

    def get_check_constraints(self, table):
        rows = self.underlying.get_check_constraints(table)
        return [row for row in rows if (table, row.get('name')) != self.hide_constraint]


class SurveySchemaGate(unittest.TestCase):
    def test_live_postgresql_schema_matches_contract_after_repeated_verification(self):
        verify_survey_schema(main.engine, MODELS)
        verify_survey_schema(main.engine, MODELS)
        self.assertEqual(collect_survey_schema_issues(inspect(main.engine), MODELS), [])

    def test_missing_table_column_and_constraint_fail_closed_without_writes(self):
        live = inspect(main.engine)
        fixtures = (
            (dict(hide_table='survey_answers'), 'table_missing:survey_answers'),
            (dict(hide_column=('survey_sessions', 'snapshot')),
             'column_missing:survey_sessions.snapshot'),
            (dict(hide_constraint=('survey_answers', 'fk_survey_answer_session_question')),
             'constraint_missing:survey_answers.fk_survey_answer_session_question'),
        )
        for kwargs, marker in fixtures:
            with self.subTest(marker=marker):
                fake = MissingSchemaPart(live, **kwargs)
                self.assertIn(marker, collect_survey_schema_issues(fake, MODELS))
                with patch('app.services.survey_schema_guard.inspect', return_value=fake):
                    with self.assertRaisesRegex(RuntimeError, 'survey_integrity_schema_drift'):
                        verify_survey_schema(main.engine, MODELS)
        self.assertEqual(collect_survey_schema_issues(inspect(main.engine), MODELS), [])


if __name__ == '__main__':
    unittest.main()
