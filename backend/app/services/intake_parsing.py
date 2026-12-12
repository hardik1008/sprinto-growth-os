"""Parsing of intake inputs (pasted text, CSV, XLSX) into raw rows with provenance."""

import csv
import io
import re
from dataclasses import dataclass

from openpyxl import load_workbook

HEADER_NAMES = {"website", "url", "domain", "company website", "company url", "site", "homepage", "web"}
_SPLIT = re.compile(r"[,;\t]+")


class IntakeParseError(ValueError):
    pass


@dataclass(frozen=True)
class RawRow:
    value: str
    row: int | None  # 1-based row in source file / line in pasted text
    sheet: str | None = None


def parse_text(text: str) -> list[RawRow]:
    rows: list[RawRow] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for token in _SPLIT.split(line):
            if token.strip():
                rows.append(RawRow(value=token.strip(), row=line_no))
    return rows


def _looks_like_site(value: str) -> bool:
    v = value.strip().lower()
    return bool(v) and " " not in v and "." in v


def _pick_column(header: list[str], sample_rows: list[list[str]]) -> tuple[int, bool]:
    """Return (column index, has_header)."""
    normalized = [h.strip().lower() for h in header]
    for idx, name in enumerate(normalized):
        if name in HEADER_NAMES:
            return idx, True
    # No recognised header: choose the first column whose values look like websites.
    all_rows = [header, *sample_rows]
    width = max((len(r) for r in all_rows), default=0)
    for idx in range(width):
        values = [r[idx] for r in all_rows if idx < len(r) and r[idx].strip()]
        if values and sum(_looks_like_site(v) for v in values) / len(values) >= 0.6:
            has_header = not _looks_like_site(header[idx]) if idx < len(header) else False
            return idx, has_header
    raise IntakeParseError(
        "Could not find a website column. Add a header named 'website', 'url' or 'domain'."
    )


def _rows_from_table(table: list[list[str]], sheet: str | None) -> list[RawRow]:
    table = [r for r in table if any(c.strip() for c in r)]
    if not table:
        raise IntakeParseError("The file has no rows")
    col, has_header = _pick_column(table[0], table[1:20])
    out: list[RawRow] = []
    start = 1 if has_header else 0
    for i, r in enumerate(table[start:], start=start + 1):
        value = r[col].strip() if col < len(r) else ""
        out.append(RawRow(value=value, row=i, sheet=sheet))
    return out


def parse_csv(data: bytes) -> list[RawRow]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("latin-1")
        except UnicodeDecodeError as exc:  # pragma: no cover - latin-1 decodes everything
            raise IntakeParseError("File is not valid text") from exc
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    table = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
    return _rows_from_table(table, sheet=None)


def parse_xlsx(data: bytes) -> list[RawRow]:
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated types for corrupt files
        raise IntakeParseError("Could not read the Excel file. Save it as .xlsx and try again.") from exc
    try:
        ws = wb.worksheets[0]
        table = [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
        return _rows_from_table(table, sheet=ws.title)
    finally:
        wb.close()
