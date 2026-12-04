import asyncio
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from openpyxl import Workbook

import app.main as main_app


def build_workbook(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append([
        "Question",
        "OptionA",
        "OptionB",
        "OptionC",
        "OptionD",
        "Correct",
        "Time",
    ])

    for row in rows:
        worksheet.append(row)

    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def create_upload(content: bytes, filename: str = "questions.xlsx") -> UploadFile:
    return UploadFile(
        filename=filename,
        file=BytesIO(content),
    )


def commit(
    quiz_id: int,
    token: str,
    content: bytes,
    filename: str = "questions.xlsx",
):
    return asyncio.run(
        main_app.commit_quiz_import(
            quiz_id,
            create_upload(content, filename),
            authorization=f"Bearer {token}",
        )
    )


def question_count(quiz_id: int) -> int:
    with main_app.db_session() as db:
        return db.query(main_app.Question).filter(
            main_app.Question.quiz_id == quiz_id,
        ).count()


def expect_http_error(expected_status: int, expected_detail: str, action) -> None:
    try:
        action()
    except HTTPException as exc:
        assert exc.status_code == expected_status
        assert exc.detail == expected_detail
        return

    raise AssertionError(
        f"Expected HTTP {expected_status} with detail {expected_detail!r}."
    )


def main() -> None:
    unique = uuid4().hex
    owner_email = f"sr03-{unique}@example.com"
    quiz_id = None
    collision_session_id = f"QB-IMP-SR03-{unique.upper()}"

    try:
        with main_app.db_session() as db:
            quiz = main_app.Quiz(
                title=f"SR-03 trust boundary {unique}",
                owner_email=owner_email,
            )
            db.add(quiz)
            db.commit()
            db.refresh(quiz)
            quiz_id = quiz.id

        token = main_app.create_access_token({"sub": owner_email})

        mixed_workbook = build_workbook([
            ["Valid question", "A", "B", "C", "D", "A", 15],
            ["", "A", "B", "C", "D", "A", 15],
        ])
        mixed_result = commit(quiz_id, token, mixed_workbook)

        assert mixed_result["success"] is True
        assert mixed_result["imported"] == 1
        assert mixed_result["failed"] == 1
        assert mixed_result["session_id"].startswith("QB-IMP-")
        assert question_count(quiz_id) == 1

        invalid_workbook = build_workbook([
            ["", "A", "B", "C", "D", "A", 15],
            ["Invalid time", "A", "B", "C", "D", "A", 1],
        ])
        expect_http_error(
            422,
            "no_importable_rows",
            lambda: commit(quiz_id, token, invalid_workbook),
        )
        assert question_count(quiz_id) == 1

        expect_http_error(
            415,
            "invalid_import_file_type",
            lambda: commit(
                quiz_id,
                token,
                mixed_workbook,
                filename="questions.json",
            ),
        )
        assert question_count(quiz_id) == 1

        # Both endpoints must reject unsafe workbooks before pipeline/DB writes.
        from zipfile import ZipFile, ZIP_DEFLATED
        from unittest.mock import patch
        from app.services.excel_reader import read_excel_rows_from_bytes, MAX_BYTES

        def with_member(name, value):
            stream = BytesIO()
            with ZipFile(BytesIO(mixed_workbook)) as source, ZipFile(stream, 'w', ZIP_DEFLATED) as target:
                for item in source.infolist():
                    target.writestr(item, source.read(item))
                target.writestr(name, value)
            return stream.getvalue()

        sparse = Workbook()
        sparse.active['A1'] = 'Question'
        sparse.active['A503'] = 'Sparse overflow'
        stream = BytesIO()
        sparse.save(stream)
        wide = Workbook()
        wide.active['AG1'] = 'Overflow'
        wide_stream = BytesIO()
        wide.save(wide_stream)
        boundary = build_workbook([[f'Question {i}', 'A', 'B', 'C', 'D', 'A', 15]
                                   for i in range(500)])
        assert len(read_excel_rows_from_bytes(boundary)) == 500
        cases = [
            (b'x' * (MAX_BYTES + 1), 413, 'import_file_size_limit'),
            (build_workbook([['Q', 'A', 'B', 'C', 'D', 'A', 15]] * 501), 422, 'import_sheet_limit'),
            (stream.getvalue(), 422, 'import_sheet_limit'),
            (wide_stream.getvalue(), 422, 'import_sheet_limit'),
            (with_member('xl/media/image1.tiff', b'not an image'), 422, 'import_embedded_content_unsupported'),
            (with_member('extra.xml', b'<!DOCTYPE x [<!ENTITY y "test">]><x>&y;</x>'), 422, 'import_xml_unsafe'),
            (with_member('large.bin', b'x' * (4 * 1024 * 1024 + 1)), 422, 'import_archive_limit'),
            (b'not a workbook', 422, 'invalid_import_file'),
        ]
        for payload, status, detail in cases:
            with patch.object(main_app, 'run_qbds_import_pipeline', side_effect=AssertionError('unsafe workbook reached pipeline')) as pipeline:
                preview = asyncio.run(main_app.preview_quiz_import(
                    quiz_id, create_upload(payload), authorization=f'Bearer {token}'))
                assert preview['error'] == detail, preview
                expect_http_error(status, detail, lambda: commit(quiz_id, token, payload))
                pipeline.assert_not_called()
            assert question_count(quiz_id) == 1
        print('PASS — Quiz import file/archive/row/column boundaries on preview and commit.')

        # Exercise the real worker with a bounded workbook and a concurrent
        # event-loop heartbeat. Hold the worker at a known point to prove
        # cross-endpoint admission and cancellation lifetime deterministically.
        import threading
        import time
        async def isolation_probe():
            started = threading.Event()
            release = threading.Event()
            original = main_app.run_qbds_import_pipeline
            worker_ids = []
            def controlled(*args, **kwargs):
                worker_ids.append(threading.get_ident())
                started.set()
                if not release.wait(5):
                    raise RuntimeError('test worker release timeout')
                return original(*args, **kwargs)
            with patch.object(main_app, 'run_qbds_import_pipeline', side_effect=controlled):
                task = asyncio.create_task(main_app.preview_quiz_import(
                    quiz_id, create_upload(boundary), authorization=f'Bearer {token}'))
                try:
                    async with asyncio.timeout(4):
                        while not started.is_set():
                            await asyncio.sleep(0.01)
                    assert worker_ids != [threading.get_ident()]
                    before = time.monotonic()
                    await asyncio.sleep(0.05)
                    assert time.monotonic() - before < 1
                    for endpoint in (main_app.preview_quiz_import, main_app.commit_quiz_import):
                        try:
                            await endpoint(quiz_id, create_upload(mixed_workbook),
                                           authorization=f'Bearer {token}')
                        except HTTPException as exc:
                            assert (exc.status_code, exc.detail) == (429, 'quiz_import_busy')
                        else:
                            raise AssertionError('concurrent import admitted')
                    task.cancel()
                    await asyncio.sleep(0.05)
                    assert not task.done(), 'cancelled request released running worker'
                    assert not main_app.QUIZ_IMPORT_SLOT.acquire(blocking=False)
                finally:
                    release.set()
                    await asyncio.gather(task, return_exceptions=True)
            assert task.cancelled()
            result = await main_app.preview_quiz_import(
                quiz_id, create_upload(mixed_workbook), authorization=f'Bearer {token}')
            assert result['mode'] == 'preview_only'
        asyncio.run(isolation_probe())
        assert question_count(quiz_id) == 1
        print('PASS — Quiz import worker isolation, shared admission and cancellation lifetime.')


        with main_app.db_session() as db:
            db.add(main_app.ImportHistory(
                session_id=collision_session_id,
                filename="collision.xlsx",
                owner_email=owner_email,
                quiz_id=quiz_id,
                status="TEST_COLLISION",
            ))
            db.commit()

        original_generator = main_app.generate_import_session_id
        main_app.generate_import_session_id = lambda: collision_session_id

        try:
            rollback_workbook = build_workbook([
                ["Rollback question", "A", "B", "C", "D", "B", 20],
            ])
            rollback_result = commit(quiz_id, token, rollback_workbook)
        finally:
            main_app.generate_import_session_id = original_generator

        assert rollback_result["error"] == "commit_failed"
        assert rollback_result["imported"] == 0
        assert question_count(quiz_id) == 1

        print(
            "PASS — import commit revalidation, invalid-file rejection, "
            "server-owned session identity, and transaction rollback verified."
        )
    finally:
        if quiz_id is not None:
            with main_app.db_session() as db:
                db.query(main_app.ImportHistory).filter(
                    main_app.ImportHistory.owner_email == owner_email,
                ).delete(synchronize_session=False)
                quiz = db.query(main_app.Quiz).filter(
                    main_app.Quiz.id == quiz_id,
                ).first()
                if quiz:
                    db.delete(quiz)
                db.commit()


if __name__ == "__main__":
    main()
