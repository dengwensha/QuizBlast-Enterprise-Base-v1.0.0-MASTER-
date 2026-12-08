# R03-F02 — Controlled English pilot publication

The existing four general sets remain unchanged. This opt-in publishes only the two English education sets (20 questions), with grade, stage, subject and topic metadata.

## Gate and local publication

Only after CI PASS, in the existing local test Compose project, with no active games:

```powershell
docker compose -p quizblast-sr05-test exec -T backend python -c "from app.services.content_seed import load_initial_sets, EDUCATION_FILE, validate_education_sets; print(validate_education_sets(load_initial_sets(EDUCATION_FILE)))"
docker compose -p quizblast-sr05-test exec -T backend python -c "import app.main as m; from app.services.content_deploy import publish_if_requested; exec('with m.db_session() as db:\\n print(publish_if_requested(db,m.Quiz,m.Question,m.PublishedQuizSet,flag=\'publish-education-v1\'))\\n db.commit()')"
```

The first command is read-only. Expected 2 sets, 20 questions. The second stages and commits only these slugs; repeat returns already_published. Stop if partial/inconsistent catalog is reported. No overwrite or deletion.

Verify GET /api/content/sets, four general sets plus two education sets when initial collection already exists. Open Education Quizleri, filter grade 3 / 5, inspect 10 questions and start a test game. Confirm no duplicate on repeat.

For live deployment only after explicit approval: use the same temporary startup flag QB_PUBLISH_INITIAL_CONTENT=publish-education-v1, after verifying existing catalog and backing up database. Remove flag after verification. Never restart during an active event. Existing publish-v1 behavior is unchanged.
