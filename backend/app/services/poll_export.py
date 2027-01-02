"""Bounded, aggregate-only reports for a completed owner poll session."""
import csv
import io
import unicodedata
from datetime import timezone

from openpyxl import Workbook


CSV_MEDIA = 'text/csv'
XLSX_MEDIA = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
HEADERS = (
    'session_id', 'status', 'definition_revision', 'started_at_utc', 'question',
    'registered_participants', 'total_votes', 'response_rate_percent',
    'option_index', 'option_label', 'option_votes', 'option_share_percent',
)


class PollExportError(ValueError):
    """An aggregate or source text cannot be safely exported."""


def report_rows(result, created_at):
    total = result['total_votes']
    registered = result['registered_participants']
    options = result['options']
    if (result['status'] != 'closed' or not 2 <= len(options) <= 6
            or not 0 <= total <= registered
            or any(option['index'] != index or not 0 <= option['votes'] <= total
                   for index, option in enumerate(options))
            or sum(option['votes'] for option in options) != total):
        raise PollExportError('poll_export_invalid_aggregate')
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    started = created_at.astimezone(timezone.utc).isoformat() if created_at else ''
    return [
        (
            result['session_id'], result['status'], result['definition_revision'],
            started, result['question'], registered, total,
            result['response_rate_percent'] if registered else None,
            option['index'], option['label'], option['votes'],
            option['percent'] if total else None,
        )
        for option in options
    ]


def csv_text(value):
    # CSV consumers may evaluate leading formula/control characters even in
    # quoted fields. Neutralize user-controlled text only, not numeric cells.
    if value and (value[0] in '=+-@＝＋－＠' or value[0].isspace()
                  or unicodedata.category(value[0]) in ('Cc', 'Cf')):
        return "'" + value
    return value


def render_csv(rows):
    output = io.StringIO(newline='')
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADERS)
    for row in rows:
        safe = list(row)
        for index in (4, 9):
            safe[index] = csv_text(safe[index])
        writer.writerow(safe)
    return output.getvalue().encode('utf-8-sig')


def xml_text(value):
    return all(
        char in '\t\n\r' or 0x20 <= ord(char) <= 0xD7FF
        or 0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF
        for char in value
    )


def render_xlsx(rows):
    # Reject rather than silently alter valid database text unsupported by XML.
    if any(not xml_text(row[index]) for row in rows for index in (4, 9)):
        raise PollExportError('poll_export_unsupported_text')
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Poll results'
    sheet.append(HEADERS)
    for row in rows:
        sheet.append(row)
        for index in (5, 10):
            cell = sheet.cell(row=sheet.max_row, column=index)
            # openpyxl recognizes leading '=' and error literals automatically.
            # Force a real text cell; no formula, hyperlink or executable content.
            cell.data_type = 's'
            cell.number_format = '@'
    sheet.freeze_panes = 'A2'
    for column, width in {'A': 36, 'B': 12, 'C': 20, 'D': 30, 'E': 48,
                          'F': 24, 'G': 15, 'H': 23, 'I': 16, 'J': 35,
                          'K': 15, 'L': 23}.items():
        sheet.column_dimensions[column].width = width
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
