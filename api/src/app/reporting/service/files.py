# ruff: noqa: E501  (fixed OOXML package boilerplate strings read best unwrapped)
"""Export writers (WP-11): CSV, JSON, XLSX and the Claude-ready bundle (REQ-152). Pure
stdlib. Money is written from Decimal as 4-dp text (CSV / JSON) or exact numeric cells
(XLSX); null stays empty / null, never 0. The bundle is a ZIP with the data as CSV, a JSON
schema and a data dictionary so a model or an analyst can read it without guessing."""

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Decimal
from xml.sax.saxutils import escape

Q4 = Decimal("0.0001")
TYPES = {"text", "integer", "money", "ratio", "date", "number"}
CONTENT = {
    "csv": ("text/csv; charset=utf-8", "csv"),
    "json": ("application/json", "json"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
    "bundle": ("application/zip", "zip"),
}


@dataclass
class Column:
    name: str
    type: str
    description: str

    def __post_init__(self):
        assert self.type in TYPES, self.type


@dataclass
class Table:
    code: str
    title: str
    description: str
    currency: str | None
    columns: list[Column]
    rows: list[list] = field(default_factory=list)
    calcs: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value.quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _csv(t: Table) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c.name for c in t.columns])
    for row in t.rows:
        w.writerow([text(v) for v in row])
    return buf.getvalue().encode("utf-8-sig")  # BOM: spreadsheet apps read UTF-8 correctly


def _json(t: Table, generated: datetime) -> bytes:
    body = {
        "report": t.code,
        "title": t.title,
        "generated_at": generated.isoformat(),
        "currency": t.currency,
        "params": t.params,
        "columns": [c.__dict__ for c in t.columns],
        "rows": [
            {
                c.name: (None if v is None else text(v) if not isinstance(v, int) else v)
                for c, v in zip(t.columns, row, strict=True)
            }
            for row in t.rows
        ],
        "notes": t.notes,
    }
    return json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")


def _col(i: int) -> str:
    s = ""
    n = i + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(value, ref: str) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text(value))}</t></is></c>'
    return f'<c r="{ref}"><v>{text(value) if isinstance(value, Decimal) else value}</v></c>'


def _xlsx(t: Table) -> bytes:
    rows = [[c.name for c in t.columns], *t.rows]
    sheet = "".join(
        f'<row r="{r + 1}">'
        + "".join(_cell(v, f"{_col(c)}{r + 1}") for c, v in enumerate(row))
        + "</row>"
        for r, row in enumerate(rows)
    )
    name = escape(t.title[:31].replace("/", " ").replace(":", " ") or "Report")
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{sheet}</sheetData></worksheet>",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, body in parts.items():
            z.writestr(path, body)
    return buf.getvalue()


def _bundle(t: Table, generated: datetime) -> bytes:
    schema = {
        "report": t.code,
        "title": t.title,
        "currency": t.currency,
        "params": t.params,
        "generated_at": generated.isoformat(),
        "calculations": t.calcs,
        "columns": [c.__dict__ for c in t.columns],
        "conventions": {
            "money": "decimal text with 4 places in the stated currency; empty = unknown",
            "ratio": "decimal fraction (0.25 = 25 %); empty = denominator zero or unknown",
            "null": "unknown, never zero (missing COGS, FX rate or source data)",
            "dates": "store-local business days (YYYY-MM-DD)",
        },
    }
    lines = [
        f"# {t.title}",
        "",
        t.description,
        "",
        f"Generated {generated.isoformat()}.",
        f"Currency: {t.currency or 'n/a'}. Filters: {json.dumps(t.params, default=str)}.",
        "",
        "## Columns",
        "",
        "| Column | Type | Meaning |",
        "|---|---|---|",
    ]
    lines += [f"| {c.name} | {c.type} | {c.description} |" for c in t.columns]
    if t.calcs:
        lines += ["", "## Calculations", "", ", ".join(t.calcs)]
    lines += ["", "## Notes", ""] + [f"- {n}" for n in (t.notes or ["None."])]
    lines += [
        "",
        "Empty cells mean unknown, never zero. Ratios are ratios of totals, not averages.",
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.csv", _csv(t))
        z.writestr("schema.json", json.dumps(schema, indent=1, ensure_ascii=False, default=str))
        z.writestr("README.md", "\n".join(lines) + "\n")
    return buf.getvalue()


def render(t: Table, fmt: str, generated: datetime) -> tuple[bytes, str, str]:
    """(content, content type, file extension)."""
    body = {
        "csv": lambda: _csv(t),
        "json": lambda: _json(t, generated),
        "xlsx": lambda: _xlsx(t),
        "bundle": lambda: _bundle(t, generated),
    }[fmt]()
    content_type, ext = CONTENT[fmt]
    return body, content_type, ext
