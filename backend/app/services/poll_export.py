"""Bounded, aggregate-only reports for a completed owner poll session."""
import csv
import io
import unicodedata
from datetime import timezone

from openpyxl import Workbook
from openpyxl.utils import get_column_letter


CSV_MEDIA = 'text/csv'
XLSX_MEDIA = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
HEADERS = (
    'session_id', 'status', 'definition_revision', 'started_at_utc', 'question',
    'registered_participants', 'total_votes', 'response_rate_percent',
    'option_index', 'option_label', 'option_votes', 'option_share_percent',
)


COMPARISON_HEADERS = (
    'session_a_id', 'session_b_id', 'started_a_utc', 'started_b_utc',
    'definition_revision', 'question',
    'registered_a', 'registered_b', 'registered_delta_b_minus_a',
    'total_votes_a', 'total_votes_b', 'total_votes_delta_b_minus_a',
    'response_rate_a_percent', 'response_rate_b_percent', 'response_rate_delta_pp',
    'option_index', 'option_label', 'option_votes_a', 'option_votes_b',
    'option_votes_delta_b_minus_a', 'option_share_a_percent',
    'option_share_b_percent', 'option_share_delta_pp',
)


class PollExportError(ValueError):
    """An aggregate or source text cannot be safely exported."""


def validate_aggregate(result):
    total = result['total_votes']
    registered = result['registered_participants']
    options = result['options']
    if (result['status'] != 'closed' or not 2 <= len(options) <= 6
            or not 0 <= total <= registered
            or any(option['index'] != index or not 0 <= option['votes'] <= total
                   for index, option in enumerate(options))
            or sum(option['votes'] for option in options) != total):
        raise PollExportError('poll_export_invalid_aggregate')


def utc_stamp(created_at):
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(timezone.utc).isoformat() if created_at else ''


def report_rows(result, created_at):
    validate_aggregate(result)
    total = result['total_votes']
    registered = result['registered_participants']
    options = result['options']
    started = utc_stamp(created_at)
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


def rounded_percent(numerator, denominator):
    """Round an exact ratio to two percentage decimals, half away from zero."""
    if denominator == 0:
        return None
    magnitude = (abs(numerator) * 20000 + denominator) // (2 * denominator)
    return (-magnitude if numerator < 0 else magnitude) / 100


def percent_delta(a_part, a_total, b_part, b_total):
    if not a_total or not b_total:
        return None
    return rounded_percent(b_part * a_total - a_part * b_total, a_total * b_total)


def comparison_rows(a, started_a, b, started_b):
    validate_aggregate(a)
    validate_aggregate(b)
    if (a['session_id'] == b['session_id']
            or a['definition_revision'] != b['definition_revision']
            or a['question'] != b['question']
            or [(o['index'], o['label']) for o in a['options']]
            != [(o['index'], o['label']) for o in b['options']]):
        raise PollExportError('poll_export_incompatible_sessions')
    ra, rb = a['registered_participants'], b['registered_participants']
    va, vb = a['total_votes'], b['total_votes']
    return [
        (
            a['session_id'], b['session_id'], utc_stamp(started_a), utc_stamp(started_b),
            a['definition_revision'], a['question'],
            ra, rb, rb - ra, va, vb, vb - va,
            rounded_percent(va, ra), rounded_percent(vb, rb), percent_delta(va, ra, vb, rb),
            left['index'], left['label'], left['votes'], right['votes'], right['votes'] - left['votes'],
            rounded_percent(left['votes'], va), rounded_percent(right['votes'], vb),
            percent_delta(left['votes'], va, right['votes'], vb),
        )
        for left, right in zip(a['options'], b['options'])
    ]


def csv_text(value):
    # CSV consumers may evaluate leading formula/control characters even in
    # quoted fields. Neutralize user-controlled text only, not numeric cells.
    if value and (value[0] in '=+-@＝＋－＠' or value[0].isspace()
                  or unicodedata.category(value[0]) in ('Cc', 'Cf')):
        return "'" + value
    return value


def render_csv(rows, headers=HEADERS, text_columns=(4, 9)):
    output = io.StringIO(newline='')
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    for row in rows:
        safe = list(row)
        for index in text_columns:
            safe[index] = csv_text(safe[index])
        writer.writerow(safe)
    return output.getvalue().encode('utf-8-sig')


def xml_text(value):
    return all(
        char in '\t\n\r' or 0x20 <= ord(char) <= 0xD7FF
        or 0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF
        for char in value
    )


def render_xlsx(rows, headers=HEADERS, text_columns=(4, 9), sheet_title='Poll results'):
    # Reject rather than silently alter valid database text unsupported by XML.
    if any(not xml_text(row[index]) for row in rows for index in text_columns):
        raise PollExportError('poll_export_unsupported_text')
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_title
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
        for index in text_columns:
            cell = sheet.cell(row=sheet.max_row, column=index + 1)
            # openpyxl recognizes leading '=' and error literals automatically.
            # Force a real text cell; no formula, hyperlink or executable content.
            cell.data_type = 's'
            cell.number_format = '@'
    sheet.freeze_panes = 'A2'
    widths = {'A': 36, 'B': 12, 'C': 20, 'D': 30, 'E': 48,
              'F': 24, 'G': 15, 'H': 23, 'I': 16, 'J': 35, 'K': 15, 'L': 23}
    if headers == COMPARISON_HEADERS:
        widths = {get_column_letter(index + 1): max(18, len(header) + 2)
                  for index, header in enumerate(headers)}
        widths.update({'A': 36, 'B': 36, 'C': 30, 'D': 30, 'F': 48, 'Q': 35})
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
