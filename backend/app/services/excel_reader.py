"""Bounded Quiz workbook reader shared by preview and commit."""
from io import BytesIO
from typing import Any
from zipfile import ZipFile, BadZipFile
from xml.parsers import expat
from openpyxl import load_workbook

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_COLUMNS = 32
MAX_MEMBERS = 128
MAX_EXPANDED = 8 * 1024 * 1024
MAX_MEMBER = 4 * 1024 * 1024
MAX_CELL_CHARS = 4096
MAX_TEXT_CHARS = 250_000


class QuizWorkbookError(ValueError):
    pass


def inspect_archive(content):
    """Reject archive ambiguity and unsupported embedded content before parsing."""
    if not content or len(content) > MAX_BYTES:
        raise QuizWorkbookError('import_file_size_limit')
    with ZipFile(BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > MAX_MEMBERS:
            raise QuizWorkbookError('import_archive_limit')
        total = 0
        names = set()
        for member in members:
            name = member.filename.lower()
            if (name in names or '\\' in name or name.startswith('/')
                    or '..' in name.split('/') or member.flag_bits & 1):
                raise QuizWorkbookError('import_archive_invalid')
            names.add(name)
            if member.is_dir():
                continue
            total += member.file_size
            if (total > MAX_EXPANDED or member.file_size > MAX_MEMBER
                    or member.file_size > 200 * max(1, member.compress_size)):
                raise QuizWorkbookError('import_archive_limit')
            if (name.startswith(('xl/media/', 'xl/drawings/', 'xl/embeddings/'))
                    or name.startswith('xl/activex/')):
                raise QuizWorkbookError('import_embedded_content_unsupported')
            # Reject DTD/entity declarations before openpyxl sees XML, including
            # UTF-16 XML. Expat parses without constructing an in-memory tree.
            if name.endswith(('.xml', '.rels')):
                parser = expat.ParserCreate()
                def reject(*args):
                    raise QuizWorkbookError('import_xml_unsafe')
                parser.StartDoctypeDeclHandler = reject
                parser.EntityDeclHandler = reject
                parser.ExternalEntityRefHandler = reject
                with archive.open(member) as stream:
                    while chunk := stream.read(65536):
                        parser.Parse(chunk, False)
                    parser.Parse(b'', True)


def read_excel_rows_from_bytes(content: bytes) -> list[dict[str, Any]]:
    workbook = None
    try:
        inspect_archive(content)
        workbook = load_workbook(BytesIO(content), data_only=True,
                                 read_only=True, keep_links=False)
        sheet = workbook.active
        # Never trust producer-supplied dimensions: reject actual overflow,
        # including sparse rows/columns, rather than silently truncating.
        sheet.reset_dimensions()
        rows = sheet.iter_rows(values_only=True)
        header = None
        result = []
        text_total = 0
        for row_no, cells in enumerate(rows, 1):
            if row_no > MAX_ROWS + 1 or len(cells) > MAX_COLUMNS:
                raise QuizWorkbookError('import_sheet_limit')
            for cell in cells:
                if isinstance(cell, str):
                    text_total += len(cell)
                    if len(cell) > MAX_CELL_CHARS or text_total > MAX_TEXT_CHARS:
                        raise QuizWorkbookError('import_text_limit')
            if header is None:
                header = [str(c).strip() if c is not None else '' for c in cells]
                continue
            row = {key: cells[i] if i < len(cells) else None
                   for i, key in enumerate(header) if key}
            if any(v is not None and str(v).strip() for v in row.values()):
                result.append(row)
        return result
    except QuizWorkbookError:
        raise
    except Exception:
        raise QuizWorkbookError('invalid_import_file') from None
    finally:
        if workbook is not None:
            workbook.close()
