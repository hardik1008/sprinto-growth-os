import io

import pytest
from openpyxl import Workbook

from app.services.intake_parsing import (
    IntakeParseError,
    parse_csv,
    parse_text,
    parse_xlsx,
)


def test_parse_text_splits_lines_commas_and_tracks_lines():
    rows = parse_text("a.io, b.io\n\nc.io;d.io\nnot valid")
    assert [(r.value, r.row) for r in rows] == [("a.io", 1), ("b.io", 1), ("c.io", 3), ("d.io", 3), ("not valid", 4)]


def test_csv_with_named_header_column():
    rows = parse_csv(b"Name,Website\nAlpha,alpha.io\nBeta,https://beta.com\n")
    assert [(r.value, r.row) for r in rows] == [("alpha.io", 2), ("https://beta.com", 3)]


def test_csv_without_header_detects_column():
    rows = parse_csv(b"alpha.io\nbeta.com\n")
    assert [r.value for r in rows] == ["alpha.io", "beta.com"]


def test_csv_without_website_column_errors():
    with pytest.raises(IntakeParseError):
        parse_csv(b"name,city\nAlpha,Pune\n")


def test_xlsx_first_sheet():
    wb = Workbook()
    ws = wb.active
    ws.title = "Monday"
    ws.append(["Company", "URL"])
    ws.append(["Alpha", "alpha.io"])
    ws.append([None, None])
    ws.append(["Gamma", "gamma.dev"])
    buf = io.BytesIO()
    wb.save(buf)
    rows = parse_xlsx(buf.getvalue())
    assert [(r.value, r.sheet) for r in rows] == [("alpha.io", "Monday"), ("gamma.dev", "Monday")]


def test_corrupt_xlsx():
    with pytest.raises(IntakeParseError):
        parse_xlsx(b"definitely not a zip")
