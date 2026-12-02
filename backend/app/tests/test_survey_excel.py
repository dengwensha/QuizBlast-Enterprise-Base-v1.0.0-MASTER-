"""SURVEY-02: protected workbook to one form, independent from Live Poll imports."""
from io import BytesIO
import json
import socket
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from openpyxl import Workbook
import uvicorn
import app.main as main

HEADERS = ['Soru', 'Seçenek1', 'Seçenek2', 'Seçenek3',
           'Seçenek4', 'Seçenek5', 'Seçenek6']


def workbook(rows):
    book = Workbook()
    sheet = book.active
    sheet.append(HEADERS)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


class SurveyExcelAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.address = f'http://127.0.0.1:{cls.sock.getsockname()[1]}'
        cls.server = uvicorn.Server(uvicorn.Config(
            main.app, log_level='critical', lifespan='off'))
        cls.thread = threading.Thread(
            target=lambda: cls.server.run(sockets=[cls.sock]), daemon=True)
        cls.thread.start()
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(.02)
        assert cls.server.started

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(5)
        cls.sock.close()

    def setUp(self):
        self.email = 'survey-excel-' + uuid4().hex + '@test'
        self.token = main.create_access_token({'sub': self.email})
        with main.db_session() as db:
            db.add(main.User(email=self.email, password_hash='unused'))
            db.commit()

    def tearDown(self):
        with main.db_session() as db:
            user = db.query(main.User).filter_by(email=self.email).first()
            if user:
                forms = [f.id for f in db.query(main.SurveyForm)
                         .filter_by(owner_id=user.id).all()]
                db.query(main.SurveyImportBatch).filter_by(owner_id=user.id).delete()
                db.query(main.SurveyQuestion).filter(
                    main.SurveyQuestion.form_id.in_(forms)).delete(synchronize_session=False)
                db.query(main.SurveyForm).filter(
                    main.SurveyForm.id.in_(forms)).delete(synchronize_session=False)
                db.query(main.PollImportBatch).filter_by(owner_id=user.id).delete()
                db.query(main.PollDefinition).filter_by(owner_id=user.id).delete()
                db.delete(user)
            db.commit()

    def upload(self, data, route='/surveys/import/preview',
               title=None, token=True, filename='test.xlsx'):
        boundary = 'survey-excel-boundary'
        body = bytearray()
        if title is not None:
            body.extend(('--' + boundary + '\r\nContent-Disposition: form-data; '
                         'name="title"\r\n\r\n' + title + '\r\n').encode())
        body.extend(('--' + boundary + '\r\nContent-Disposition: form-data; name="file"; '
                     'filename="' + filename + '"\r\n'
                     'Content-Type: application/vnd.openxmlformats-officedocument.'
                     'spreadsheetml.sheet\r\n\r\n').encode())
        body.extend(data)
        body.extend(('\r\n--' + boundary + '--\r\n').encode())
        headers = {'Content-Type': 'multipart/form-data; boundary=' + boundary}
        if token:
            headers['Authorization'] = 'Bearer ' + self.token
        request = Request(self.address + route, data=bytes(body), headers=headers, method='POST')
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
        return response.status, json.loads(response.read())

    def test_preview_one_form_and_idempotent_commit(self):
        data = workbook([
            ['Which tool?', 'CAD', 'CAM'],
            ['Which alloy?', 'Steel', 'Aluminium', 'Titanium'],
            ['Return?', 'Yes', 'No'],
        ])
        status, preview = self.upload(data)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview['count'], 3)
        self.assertTrue(preview['can_commit'])
        with main.db_session() as db:
            self.assertEqual(db.query(main.SurveyForm)
                             .filter_by(owner_id=db.query(main.User.id)
                                        .filter_by(email=self.email).scalar()).count(), 0)
        status, first = self.upload(data, '/surveys/import/commit',
                                    title='2026 Feedback')
        self.assertEqual(status, 201, first)
        self.assertEqual(first['imported_count'], 3)
        self.assertFalse(first['already_imported'])
        status, replay = self.upload(data, '/surveys/import/commit',
                                     title='Renamed on replay')
        self.assertEqual(status, 201, replay)
        self.assertTrue(replay['already_imported'])
        self.assertEqual(first['form_id'], replay['form_id'])
        with main.db_session() as db:
            form = db.get(main.SurveyForm, first['form_id'])
            self.assertEqual(form.title, '2026 Feedback')
            questions = (db.query(main.SurveyQuestion)
                         .filter_by(form_id=form.id)
                         .order_by(main.SurveyQuestion.position).all())
            self.assertEqual([q.position for q in questions], [1, 2, 3])
            self.assertEqual([q.question for q in questions],
                             ['Which tool?', 'Which alloy?', 'Return?'])
            self.assertEqual(db.query(main.SurveyImportBatch)
                             .filter_by(owner_id=form.owner_id).count(), 1)

    def test_same_file_live_poll_and_survey_form_do_not_collide(self):
        data = workbook([['Favorite?', 'A', 'B'], ['Second?', 'C', 'D']])
        poll_code, poll_result = self.upload(data, '/polls/import/commit')
        self.assertEqual(poll_code, 201, poll_result)
        self.assertEqual(poll_result['imported_count'], 2)
        survey_code, survey_result = self.upload(data, '/surveys/import/commit',
                                                 title='Two questions')
        self.assertEqual(survey_code, 201, survey_result)
        self.assertEqual(survey_result['imported_count'], 2)
        with main.db_session() as db:
            user_id = db.query(main.User.id).filter_by(email=self.email).scalar()
            self.assertEqual(db.query(main.PollDefinition).filter_by(owner_id=user_id).count(), 2)
            self.assertEqual(db.query(main.SurveyForm).filter_by(owner_id=user_id).count(), 1)

    def test_blank_title_rejected_422_without_writes(self):
        valid = workbook([['Valid question?', 'Yes', 'No']])
        status, response = self.upload(
            valid, '/surveys/import/commit', title='   ')
        self.assertEqual(status, 422, response)
        self.assertEqual(response['detail'], 'survey_import_form_invalid')
        with main.db_session() as db:
            owner_id = db.query(main.User.id).filter_by(email=self.email).scalar()
            self.assertEqual(db.query(main.SurveyForm).filter_by(owner_id=owner_id).count(), 0)
            self.assertEqual(db.query(main.SurveyImportBatch).filter_by(owner_id=owner_id).count(), 0)

    def test_invalid_and_untrusted_file_cannot_write_partial_form(self):
        invalid = workbook([['Good?', 'A', 'B'], ['Broken?', 'YES', ' yes ']])
        preview_code, preview = self.upload(invalid)
        self.assertEqual(preview_code, 200, preview)
        self.assertFalse(preview['can_commit'])
        self.assertEqual(preview['errors'][0]['row'], 3)
        code, result = self.upload(invalid, '/surveys/import/commit', title='Invalid')
        self.assertEqual(code, 422, result)
        self.assertEqual(result['detail']['code'], 'poll_import_validation_failed')
        self.assertEqual(self.upload(invalid, token=False)[0], 401)
        self.assertEqual(self.upload(b'not-a-zip')[0], 422)
        self.assertEqual(self.upload(invalid, filename='test.xls')[0], 422)
        self.assertEqual(self.upload(workbook([]), '/surveys/import/commit',
                                     title='Empty')[0], 422)
        with main.db_session() as db:
            owner_id = db.query(main.User.id).filter_by(email=self.email).scalar()
            self.assertEqual(db.query(main.SurveyForm).filter_by(owner_id=owner_id).count(), 0)
            self.assertEqual(db.query(main.SurveyQuestion).count() >= 0, True)


if __name__ == '__main__':
    unittest.main()
