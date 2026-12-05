"""Isolated parsers for Excel, CSV, JSON, PDF, DOCX, PPTX, images, and DB metadata."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import openpyxl
import pyarrow.parquet as pq
import xlrd
from docx import Document as DocxDocument
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

from sutradhar.models import (
    DatabaseSchemaProfile,
    DatasetProfile,
    ExcelSheetProfile,
)

logger = logging.getLogger(__name__)

MAX_SAMPLE_ROWS = 3
MAX_SCAN_ROWS = 2000


def _infer_type(values: list[Any]) -> str:
    non_null = [v for v in values if v is not None and str(v).strip() != ""]
    if not non_null:
        return "empty"
    if all(isinstance(v, bool) for v in non_null):
        return "boolean"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in non_null):
        return "integer"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        return "number"
    # Stringified numbers check (for CSV)
    int_like = True
    float_like = True
    for v in non_null[:50]:
        s = str(v).strip()
        try:
            int(s)
        except ValueError:
            int_like = False
        try:
            float(s)
        except ValueError:
            float_like = False
    if int_like:
        return "integer"
    if float_like:
        return "number"
    return "string"


def _profile_rows(
    sheet_name: str, headers: list[str], rows: list[list[Any]]
) -> ExcelSheetProfile:
    clean_headers = [
        str(h).strip() if h is not None and str(h).strip() else f"col_{idx + 1}"
        for idx, h in enumerate(headers)
    ]
    col_count = len(clean_headers)
    row_count = len(rows)

    col_values: dict[str, list[Any]] = {h: [] for h in clean_headers}
    missing: dict[str, int] = {h: 0 for h in clean_headers}
    row_tuples: list[tuple[str, ...]] = []

    for r in rows:
        padded = list(r[:col_count]) + [None] * max(0, col_count - len(r))
        row_tuples.append(tuple("" if v is None else str(v) for v in padded))
        for idx, h in enumerate(clean_headers):
            val = padded[idx]
            col_values[h].append(val)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                missing[h] += 1

    col_types = {h: _infer_type(vals) for h, vals in col_values.items()}
    dup_count = sum(c - 1 for c in Counter(row_tuples).values() if c > 1)

    candidate_pks: list[str] = []
    if row_count > 0:
        for h in clean_headers:
            vals = col_values[h]
            if missing[h] == 0 and len({str(v) for v in vals}) == row_count:
                lower = h.lower()
                if lower == "id" or lower.endswith("_id") or lower in ("sku", "code", "email"):
                    candidate_pks.append(h)
        if not candidate_pks:
            for h in clean_headers:
                if missing[h] == 0 and len({str(v) for v in col_values[h]}) == row_count:
                    candidate_pks.append(h)
                    break

    samples: list[dict[str, Any]] = []
    for r in rows[:MAX_SAMPLE_ROWS]:
        samples.append(
            {
                clean_headers[i]: (r[i] if i < len(r) else None)
                for i in range(col_count)
            }
        )

    return ExcelSheetProfile(
        sheet_name=sheet_name,
        row_count=row_count,
        column_count=col_count,
        columns=clean_headers,
        column_types=col_types,
        missing_values={k: v for k, v in missing.items() if v > 0},
        duplicate_rows=dup_count,
        candidate_primary_keys=candidate_pks,
        sample_rows=samples,
    )


def parse_excel_bytes(data: bytes) -> DatasetProfile:
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheets: list[ExcelSheetProfile] = []
    warnings: list[str] = []

    try:
        for name in wb.sheetnames:
            ws = wb[name]
            iter_rows = ws.iter_rows(values_only=True)
            first = next(iter_rows, None)
            if first is None:
                warnings.append(f"Sheet '{name}' is empty.")
                continue
            headers = list(first)
            rows: list[list[Any]] = []
            for idx, r in enumerate(iter_rows):
                if idx >= MAX_SCAN_ROWS:
                    warnings.append(
                        f"Sheet '{name}' truncated at {MAX_SCAN_ROWS} rows during profiling."
                    )
                    break
                if any(cell is not None for cell in r):
                    rows.append(list(r))
            prof = _profile_rows(name, headers, rows)
            if prof.missing_values:
                warnings.append(
                    f"Sheet '{name}' has missing values in: {list(prof.missing_values.keys())}"
                )
            if prof.duplicate_rows > 0:
                warnings.append(
                    f"Sheet '{name}' has {prof.duplicate_rows} duplicate row(s)."
                )
            sheets.append(prof)
    finally:
        wb.close()

    relationships: list[str] = []
    if len(sheets) > 1:
        for i, s1 in enumerate(sheets):
            for s2 in sheets[i + 1 :]:
                shared = sorted(
                    (set(s1.columns) & set(s2.columns))
                    - {"name", "status", "created_at", "updated_at", "notes"}
                )
                if shared:
                    relationships.append(
                        f"{s1.sheet_name} <-> {s2.sheet_name} via {shared}"
                    )

    return DatasetProfile(
        format="xlsx",
        sheets=sheets,
        cross_sheet_relationships=relationships,
        quality_warnings=warnings,
    )


def parse_xls_bytes(data: bytes) -> DatasetProfile:
    """Parse legacy .xls binary workbooks via xlrd."""
    book = xlrd.open_workbook(file_contents=data)
    sheets: list[ExcelSheetProfile] = []
    warnings: list[str] = []

    for name in book.sheet_names():
        sheet = book.sheet_by_name(name)
        if sheet.nrows == 0:
            warnings.append(f"Sheet '{name}' is empty.")
            continue
        headers = [str(sheet.cell_value(0, c)) for c in range(sheet.ncols)]
        rows: list[list[Any]] = []
        for r_idx in range(1, min(sheet.nrows, MAX_SCAN_ROWS + 1)):
            row_vals = [sheet.cell_value(r_idx, c) for c in range(sheet.ncols)]
            if any(v not in (None, "") for v in row_vals):
                rows.append(row_vals)
        if sheet.nrows - 1 > MAX_SCAN_ROWS:
            warnings.append(f"Sheet '{name}' truncated at {MAX_SCAN_ROWS} rows during profiling.")
        prof = _profile_rows(name, headers, rows)
        if prof.missing_values:
            warnings.append(f"Sheet '{name}' has missing values in: {list(prof.missing_values.keys())}")
        if prof.duplicate_rows > 0:
            warnings.append(f"Sheet '{name}' has {prof.duplicate_rows} duplicate row(s).")
        sheets.append(prof)

    return DatasetProfile(format="xls", sheets=sheets, quality_warnings=warnings)


def parse_parquet_bytes(data: bytes) -> DatasetProfile:
    """Profile Apache Parquet datasets via PyArrow."""
    table = pq.read_table(io.BytesIO(data))
    headers = list(table.column_names)
    sliced = table.slice(0, MAX_SCAN_ROWS)
    py_dict = sliced.to_pydict()
    num_rows = sliced.num_rows
    rows = [[py_dict[h][i] for h in headers] for i in range(num_rows)]
    warnings: list[str] = []
    if table.num_rows > MAX_SCAN_ROWS:
        warnings.append(f"Parquet truncated at {MAX_SCAN_ROWS} of {table.num_rows} rows during profiling.")
    prof = _profile_rows("parquet_data", headers, rows)
    prof.row_count = table.num_rows
    if prof.missing_values:
        warnings.append(f"Missing values in: {list(prof.missing_values.keys())}")
    return DatasetProfile(format="parquet", sheets=[prof], quality_warnings=warnings)


def parse_csv_bytes(data: bytes) -> DatasetProfile:
    text = data.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    headers = next(reader, None)
    if not headers:
        return DatasetProfile(format="csv", quality_warnings=["CSV file is empty."])
    rows: list[list[Any]] = []
    warnings: list[str] = []
    for idx, r in enumerate(reader):
        if idx >= MAX_SCAN_ROWS:
            warnings.append(f"CSV truncated at {MAX_SCAN_ROWS} rows during profiling.")
            break
        if any(cell.strip() for cell in r):
            rows.append(r)
    prof = _profile_rows("csv_data", headers, rows)
    if prof.missing_values:
        warnings.append(f"Missing values in: {list(prof.missing_values.keys())}")
    if prof.duplicate_rows:
        warnings.append(f"Detected {prof.duplicate_rows} duplicate row(s).")
    return DatasetProfile(format="csv", sheets=[prof], quality_warnings=warnings)


def parse_json_bytes(data: bytes) -> tuple[DatasetProfile, str]:
    text = data.decode("utf-8", errors="replace")
    parsed = json.loads(text)
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        headers = sorted({k for row in parsed[:50] if isinstance(row, dict) for k in row})
        rows = [[row.get(h) for h in headers] for row in parsed[:MAX_SCAN_ROWS] if isinstance(row, dict)]
        prof = _profile_rows("json_records", headers, rows)
        return DatasetProfile(format="json", sheets=[prof]), text[:1500]
    return (
        DatasetProfile(
            format="json",
            quality_warnings=["JSON is not a uniform record array; treated as structured config/object."],
        ),
        text[:1500],
    )


def parse_pdf_bytes(
    data: bytes,
    documentai_processor: str | None = None,
    gcp_region: str = "us",
) -> tuple[str, list[str]]:
    reader = PdfReader(io.BytesIO(data))
    pages_text: list[str] = []
    for idx, page in enumerate(reader.pages[:30], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages_text.append(f"[Page {idx}]\n{txt}")
    combined = "\n\n".join(pages_text)
    warnings: list[str] = []
    if not combined and documentai_processor:
        ocr_text = ocr_pdf_with_document_ai(
            data, processor_name=documentai_processor, location=gcp_region
        )
        if ocr_text:
            return ocr_text[:12000], ["Extracted via Google Cloud Document AI OCR."]
    if not combined:
        warnings.append(
            "PDF contains no extractable text (likely scanned image PDF; Document AI OCR needed)."
        )
    return combined[:12000], warnings


def ocr_pdf_with_document_ai(
    data: bytes,
    processor_name: str,
    location: str = "us",
) -> str:
    """Call Google Cloud Document AI REST API when processor_name and ADC are configured."""
    try:
        import base64

        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(GoogleAuthRequest())
        endpoint = (
            f"https://{location}-documentai.googleapis.com/v1/{processor_name}:process"
        )
        payload = {
            "rawDocument": {
                "content": base64.b64encode(data).decode("ascii"),
                "mimeType": "application/pdf",
            }
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {creds.token}"},
                json=payload,
            )
            resp.raise_for_status()
            doc = resp.json().get("document", {})
            return str(doc.get("text", "")).strip()
    except Exception as exc:
        logger.warning("Document AI OCR unavailable: %s", exc)
        return ""


def parse_docx_bytes(data: bytes) -> str:
    doc = DocxDocument(io.BytesIO(data))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables[:10]:
        for row in table.rows[:20]:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)[:12000]


def parse_pptx_bytes(data: bytes) -> str:
    prs = Presentation(io.BytesIO(data))
    slides_out: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        texts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    texts.append(txt)
        if texts:
            slides_out.append(f"[Slide {idx}]\n" + "\n".join(texts))
    return "\n\n".join(slides_out)[:12000]


def inspect_image_bytes(data: bytes) -> dict[str, Any]:
    with Image.open(io.BytesIO(data)) as img:
        return {
            "width": img.width,
            "height": img.height,
            "format": img.format or "unknown",
            "mode": img.mode,
        }


def sanitize_db_connection_string(dsn: str) -> str:
    """Strip passwords/tokens from database URIs before any storage, logging, or LLM call."""
    raw = dsn.strip()
    if "://" not in raw:
        return re.sub(r"(password|pwd|secret|token)\s*=\s*[^\s;]+", r"\1=[REDACTED]", raw, flags=re.I)
    parsed = urlparse(raw)
    netloc = parsed.netloc
    if "@" in netloc:
        userinfo, hostpart = netloc.rsplit("@", 1)
        user = userinfo.split(":", 1)[0]
        netloc = f"{user}:[REDACTED]@{hostpart}"
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, "")
    )


def inspect_database_connection(
    engine: str, connection_string: str
) -> DatabaseSchemaProfile:
    """Read-only database schema inspection for SQLite, PostgreSQL, MySQL, and BigQuery; never exposes credentials."""
    sanitized = sanitize_db_connection_string(connection_string)
    eng = engine.lower().strip()
    tables: list[dict[str, Any]] = []
    notes = "Read-only connection registered; credentials redacted and isolated from LLM context."

    if eng == "sqlite":
        path_part = connection_string.removeprefix("sqlite:///").strip()
        db_path = Path(path_part)
        if db_path.exists() and db_path.is_file():
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                cur = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
                for (table_name,) in cur.fetchall():
                    cols_cur = conn.execute(f'PRAGMA table_info("{table_name}")')
                    cols = [
                        {"name": r[1], "type": r[2], "pk": bool(r[5])}
                        for r in cols_cur.fetchall()
                    ]
                    tables.append({"table": table_name, "columns": cols})
                notes = f"Read-only SQLite schema inspection succeeded ({len(tables)} tables)."
            finally:
                conn.close()
        else:
            notes = "SQLite file path not accessible locally; manual schema confirmation needed."
    elif eng in ("postgresql", "postgres"):
        tables, notes = _inspect_postgres_readonly(connection_string)
    elif eng == "mysql":
        tables, notes = _inspect_mysql_readonly(connection_string)
    elif eng == "bigquery":
        tables, notes = _inspect_bigquery_readonly(connection_string)
    else:
        notes = (
            f"External {eng} connection registered in read-only mode. "
            "Confirm authorized tables and least-privilege Secret Manager scope before code generation."
        )

    return DatabaseSchemaProfile(
        engine=eng,
        display_target=sanitized,
        access_mode="read_only",
        tables=tables,
        notes=notes,
    )


def _inspect_postgres_readonly(dsn: str) -> tuple[list[dict[str, Any]], str]:
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=5) as conn:
            conn.read_only = True
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_name, column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    ORDER BY table_name, ordinal_position
                    LIMIT 300
                    """
                )
                by_table: dict[str, list[dict[str, str]]] = {}
                for tbl, col, dtype in cur.fetchall():
                    by_table.setdefault(tbl, []).append({"name": col, "type": dtype})
                tables = [{"table": k, "columns": v} for k, v in by_table.items()]
                return tables, f"Read-only PostgreSQL schema inspection succeeded ({len(tables)} tables)."
    except Exception as exc:
        return [], f"PostgreSQL live inspection deferred ({type(exc).__name__}); requires authorized cloud/network access."


def _inspect_mysql_readonly(dsn: str) -> tuple[list[dict[str, Any]], str]:
    try:
        import pymysql

        parsed = urlparse(dsn)
        conn = pymysql.connect(
            host=parsed.hostname or "localhost",
            port=parsed.port or 3306,
            user=parsed.username or "",
            password=parsed.password or "",
            database=parsed.path.lstrip("/") or None,
            connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
                cur.execute(
                    """
                    SELECT table_name, column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = DATABASE()
                    ORDER BY table_name, ordinal_position
                    LIMIT 300
                    """
                )
                by_table: dict[str, list[dict[str, str]]] = {}
                for tbl, col, dtype in cur.fetchall():
                    by_table.setdefault(tbl, []).append({"name": col, "type": dtype})
                tables = [{"table": k, "columns": v} for k, v in by_table.items()]
                return tables, f"Read-only MySQL schema inspection succeeded ({len(tables)} tables)."
        finally:
            conn.close()
    except Exception as exc:
        return [], f"MySQL live inspection deferred ({type(exc).__name__}); requires authorized cloud/network access."


def _inspect_bigquery_readonly(target: str) -> tuple[list[dict[str, Any]], str]:
    try:
        from google.cloud import bigquery  # type: ignore[import-not-found]

        # target can be "project_id.dataset_id" or "project_id"
        parts = target.replace("bigquery://", "").strip("/").split(".")
        project_id = parts[0] if parts and parts[0] else None
        dataset_filter = parts[1] if len(parts) > 1 else None
        client = bigquery.Client(project=project_id)
        datasets = (
            [client.get_dataset(dataset_filter)]
            if dataset_filter
            else list(client.list_datasets(max_results=10))
        )
        tables: list[dict[str, Any]] = []
        for ds in datasets:
            for tbl_item in client.list_tables(ds.reference, max_results=30):
                tbl = client.get_table(tbl_item.reference)
                tables.append(
                    {
                        "table": f"{ds.dataset_id}.{tbl.table_id}",
                        "columns": [
                            {"name": f.name, "type": f.field_type} for f in tbl.schema
                        ],
                    }
                )
        return tables, f"Read-only BigQuery schema inspection succeeded ({len(tables)} tables)."
    except Exception as exc:
        return [], f"BigQuery live inspection deferred ({type(exc).__name__}); requires GCP credentials & bigquery extra."
