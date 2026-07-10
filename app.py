from __future__ import annotations

import base64
import csv
import io
import json
import mimetypes
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

try:
    from lxml import html as lxml_html
except Exception:  # pragma: no cover - lxml is available on this machine.
    lxml_html = None


HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

CANONICAL_COLUMNS = {
    "route": {
        "route",
        "routing",
        "via",
        "service",
        "hat",
        "guzergah",
        "guzergah",
    },
    "pol": {
        "pol",
        "portofloading",
        "loadingport",
        "origin",
        "from",
        "departure",
        "cikislimani",
        "yuklemelimani",
    },
    "pod": {
        "pod",
        "portofdischarge",
        "dischargeport",
        "destination",
        "to",
        "arrival",
        "varislimani",
        "bosaltmalimani",
    },
    "carrier": {"carrier", "line", "shippingline", "vesseloperator", "tasiyici"},
    "space_situation": {
        "spacesituation",
        "space",
        "status",
        "availability",
        "allocation",
        "durum",
        "yer",
    },
    "etd": {
        "etd",
        "eta",
        "vessel",
        "schedule",
        "departuredate",
        "validity",
        "valid",
        "till",
        "cutoff",
    },
    "ocean_freight": {
        "of",
        "oceanfreight",
        "freight",
        "rate",
        "price",
        "amount",
        "navlun",
        "of20gp40hq",
        "20gp40hq",
        "20gp40hc",
    },
    "free_time": {
        "freetime",
        "freedays",
        "detention",
        "demurrage",
        "free",
        "sure",
    },
    "remarks": {
        "remark",
        "remarks",
        "note",
        "notes",
        "condition",
        "conditions",
        "aciklama",
        "not",
    },
}

HEADER_WORDS = {word for values in CANONICAL_COLUMNS.values() for word in values}
SIGNATURE_MARKERS = (
    "best regards",
    "kind regards",
    "thanks & regards",
    "from:",
    "sent:",
    "date:",
    "发件人",
    "_____",
)

HTML_REPLY_MARKERS = (
    "best regards",
    "kind regards",
    "thanks &amp; regards",
    "thanks & regards",
    ">from:",
    "from:&nbsp;",
    "发件人",
    "_____",
)


@dataclass
class ExtractedContent:
    file_type: str
    metadata: dict[str, Any]
    text_parts: list[str]
    html_parts: list[str]
    tables: list[list[list[str]]]
    warnings: list[str]


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t\r\f\v]+", " ", value)
    value = re.sub(r"\n\s*", "\n", value)
    return value.strip()


def normalize_key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    replacements = {
        "ı": "i",
        "İ": "i",
        "ş": "s",
        "ğ": "g",
        "ü": "u",
        "ö": "o",
        "ç": "c",
    }
    value = "".join(replacements.get(ch, ch) for ch in value)
    return re.sub(r"[^a-z0-9]+", "", value)


def canonicalize_header(header: str) -> str | None:
    key = normalize_key(header)
    if not key:
        return None
    for canonical, synonyms in CANONICAL_COLUMNS.items():
        if key in synonyms:
            return canonical
        for word in synonyms:
            if not word:
                continue
            # Header cells often add units, e.g. "Ocean Freight 20GP/40HQ".
            # Short aliases such as "via" or "etd" must stay exact or they
            # turn normal data cells into false header matches.
            if len(word) >= 5 and len(key) >= len(word) + 3 and word in key:
                return canonical
    return None


def split_remarks(value: str) -> list[str]:
    value = clean_text(value)
    if not value:
        return []
    value = re.sub(r"(?m)^(\d+\.)\s*\n\s*", r"\1 ", value)
    pieces = re.split(r"(?:\n+|(?=\b\d+\.\s))", value)
    return [clean_text(piece) for piece in pieces if clean_text(piece)]


def parse_freight(value: str) -> dict[str, Any]:
    raw = clean_text(value)
    result: dict[str, Any] = {"raw": raw}
    if not raw:
        return result

    result["currency"] = "USD" if re.search(r"\bUSD\b|\$", raw, re.I) or re.search(r"\d", raw) else None
    numbers = [float(n.replace(",", "")) for n in re.findall(r"(?<![A-Za-z])\d{2,6}(?:,\d{3})?(?:\.\d+)?", raw)]
    slash_pair = re.search(r"(\d{3,6}(?:\.\d+)?)\s*/\s*(\d{3,6}(?:\.\d+)?)", raw)
    if slash_pair:
        result["20gp"] = float(slash_pair.group(1))
        result["40hq"] = float(slash_pair.group(2))
    elif "40" in raw and numbers:
        result["40hq"] = numbers[0]
    elif numbers:
        result["amounts"] = numbers
    return result


def infer_file_type(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix:
        return suffix.lstrip(".")
    if data.startswith(b"PK\x03\x04"):
        return "zip-office"
    if data.lstrip().startswith(b"<"):
        return "html"
    if b"Content-Type:" in data[:5000] and b"Subject:" in data[:5000]:
        return "eml"
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "text"


def extract_eml(data: bytes) -> ExtractedContent:
    msg = BytesParser(policy=policy.default).parsebytes(data)
    text_parts: list[str] = []
    html_parts: list[str] = []
    warnings: list[str] = []
    attachments: list[dict[str, Any]] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if content_type == "text/plain":
            text_parts.append(part.get_content())
        elif content_type == "text/html":
            html_parts.append(part.get_content())
        elif filename:
            attachments.append(
                {
                    "filename": filename,
                    "content_type": content_type,
                    "bytes": len(payload),
                }
            )

    tables: list[list[list[str]]] = []
    for html in html_parts:
        tables.extend(extract_html_tables(latest_html_fragment(html)))
    if not tables:
        for text in text_parts:
            tables.extend(extract_text_tables(text))

    if not tables:
        warnings.append("Mail içinde tablo algılanamadı; ham metin AI katmanına gönderilebilir.")

    return ExtractedContent(
        file_type="eml",
        metadata={
            "subject": str(msg.get("subject") or ""),
            "from": str(msg.get("from") or ""),
            "to": str(msg.get("to") or ""),
            "date": str(msg.get("date") or ""),
            "attachments": attachments,
        },
        text_parts=text_parts,
        html_parts=html_parts,
        tables=tables,
        warnings=warnings,
    )


def latest_html_fragment(html: str) -> str:
    low = html.casefold()
    first_table = low.find("<table")
    search_from = max(0, first_table)
    indexes = [low.find(marker, search_from) for marker in HTML_REPLY_MARKERS]
    indexes = [index for index in indexes if index != -1]
    if indexes:
        return html[: min(indexes)]
    return html


def table_to_grid(table: Any) -> list[list[str]]:
    rows: list[list[str]] = []
    spans: dict[int, tuple[str, int]] = {}

    for tr in table.xpath(".//tr"):
        row: list[str] = []
        col = 0

        def fill_spans() -> None:
            nonlocal col
            while col in spans:
                value, remaining = spans[col]
                row.append(value)
                if remaining <= 1:
                    del spans[col]
                else:
                    spans[col] = (value, remaining - 1)
                col += 1

        for cell in tr.xpath("./th|./td"):
            fill_spans()
            text = clean_text(cell.text_content())
            try:
                rowspan = max(1, int(cell.get("rowspan") or "1"))
            except ValueError:
                rowspan = 1
            try:
                colspan = max(1, int(cell.get("colspan") or "1"))
            except ValueError:
                colspan = 1

            for _ in range(colspan):
                row.append(text)
                if rowspan > 1:
                    spans[col] = (text, rowspan - 1)
                col += 1

        fill_spans()
        if any(row):
            rows.append(row)
    return rows


def extract_html_tables(html: str) -> list[list[list[str]]]:
    if not html or lxml_html is None:
        return []
    try:
        doc = lxml_html.fromstring(html)
    except Exception:
        return []
    tables: list[list[list[str]]] = []
    for table in doc.xpath("//table"):
        grid = table_to_grid(table)
        if len(grid) >= 2 and max(len(row) for row in grid) >= 2:
            tables.append(grid)
    return tables


def latest_visible_text(text: str) -> str:
    lines = text.splitlines()
    kept: list[str] = []
    seen_table = False
    for line in lines:
        low = line.strip().casefold()
        if "\t" in line:
            seen_table = True
        if seen_table and any(low.startswith(marker) or low == marker for marker in SIGNATURE_MARKERS):
            break
        kept.append(line)
    return "\n".join(kept)


def extract_text_tables(text: str) -> list[list[list[str]]]:
    text = latest_visible_text(text)
    lines = [line.rstrip() for line in text.splitlines()]
    tables: list[list[list[str]]] = []
    current: list[list[str]] = []
    expected_cols = 0

    for line in lines:
        if "\t" not in line:
            if current and line.strip():
                current[-1][-1] = clean_text(current[-1][-1] + "\n" + line.strip())
            continue
        cells = [clean_text(cell) for cell in line.split("\t")]
        cells = [cell for cell in cells if cell]
        if not cells:
            continue
        if not current:
            expected_cols = len(cells)
        elif expected_cols and len(cells) < max(2, expected_cols // 2):
            current[-1][-1] = clean_text(current[-1][-1] + "\n" + " ".join(cells))
            continue
        current.append(cells)

    if len(current) >= 2:
        tables.append(current)
    return tables


def extract_csv_table(data: bytes, delimiter: str | None = None) -> list[list[str]]:
    text = decode_text(data)
    sample = text[:4096]
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(sample).delimiter
        except Exception:
            delimiter = "\t" if "\t" in sample else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[clean_text(cell) for cell in row] for row in reader if any(clean_text(cell) for cell in row)]


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_xlsx_tables(data: bytes) -> list[list[list[str]]]:
    warnings: list[str] = []
    del warnings
    ns = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    tables: list[list[list[str]]] = []

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(".//main:si", ns):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//main:t", ns)))

        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}

        for sheet in workbook.findall(".//main:sheet", ns):
            rid = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            target = rel_map.get(rid or "")
            if not target:
                continue
            path = "xl/" + target.lstrip("/")
            root = ET.fromstring(zf.read(path))
            rows: list[list[str]] = []
            for row in root.findall(".//main:sheetData/main:row", ns):
                values: list[str] = []
                for cell in row.findall("main:c", ns):
                    cell_type = cell.attrib.get("t")
                    value_node = cell.find("main:v", ns)
                    inline = cell.find("main:is", ns)
                    value = ""
                    if cell_type == "s" and value_node is not None:
                        value = shared_strings[int(value_node.text or "0")]
                    elif inline is not None:
                        value = "".join(t.text or "" for t in inline.findall(".//main:t", ns))
                    elif value_node is not None:
                        value = value_node.text or ""
                    values.append(clean_text(value))
                if any(values):
                    rows.append(values)
            if rows:
                tables.append(rows)
    return tables


def extract_docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for para in root.findall(".//w:p", ns):
        texts = [node.text or "" for node in para.findall(".//w:t", ns)]
        if texts:
            paragraphs.append(clean_text("".join(texts)))
    return "\n".join(paragraphs)


def extract_content(filename: str, data: bytes) -> ExtractedContent:
    file_type = infer_file_type(filename, data)
    warnings: list[str] = []
    text_parts: list[str] = []
    html_parts: list[str] = []
    tables: list[list[list[str]]] = []

    try:
        if file_type == "eml":
            return extract_eml(data)
        if file_type in {"html", "htm"}:
            html = decode_text(data)
            html_parts.append(html)
            tables.extend(extract_html_tables(html))
            text_parts.append(clean_text(re.sub(r"<[^>]+>", " ", html)))
        elif file_type in {"csv", "tsv"}:
            tables.append(extract_csv_table(data, "\t" if file_type == "tsv" else None))
        elif file_type == "xlsx":
            tables.extend(extract_xlsx_tables(data))
        elif file_type == "docx":
            text = extract_docx_text(data)
            text_parts.append(text)
            tables.extend(extract_text_tables(text))
        else:
            text = decode_text(data)
            text_parts.append(text)
            tables.extend(extract_text_tables(text))
    except Exception as exc:
        warnings.append(f"Dosya açılırken hata: {exc}")

    if not tables:
        warnings.append("Tablo bulunamadı; ham metin üzerinden AI destekli çıkarım gerekebilir.")

    return ExtractedContent(
        file_type=file_type,
        metadata={},
        text_parts=text_parts,
        html_parts=html_parts,
        tables=tables,
        warnings=warnings,
    )


def header_score(row: list[str]) -> int:
    return sum(1 for cell in row if canonicalize_header(cell) or normalize_key(cell) in HEADER_WORDS)


def find_header_row(table: list[list[str]]) -> int:
    best_index = 0
    best_score = -1
    for index, row in enumerate(table[:10]):
        score = header_score(row)
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def normalize_table(table: list[list[str]], table_index: int) -> dict[str, Any]:
    normalized_rows = [[clean_text(cell) for cell in row] for row in table if any(clean_text(cell) for cell in row)]
    if len(normalized_rows) < 2:
        return {"table_index": table_index, "headers": [], "records": [], "confidence": 0.0}

    header_index = find_header_row(normalized_rows)
    headers = normalized_rows[header_index]
    mapping: dict[int, str] = {}
    used: set[str] = set()
    for index, header in enumerate(headers):
        canonical = canonicalize_header(header)
        if canonical and canonical not in used:
            mapping[index] = canonical
            used.add(canonical)

    records: list[dict[str, Any]] = []
    last_values: dict[str, str] = {}
    for row in normalized_rows[header_index + 1 :]:
        if header_score(row) >= 3:
            continue
        raw = {headers[i] if i < len(headers) else f"column_{i+1}": row[i] for i in range(len(row))}
        record: dict[str, Any] = {
            "route": "",
            "pol": "",
            "pod": "",
            "carrier": "",
            "space_situation": "",
            "etd": "",
            "ocean_freight": {"raw": ""},
            "free_time": "",
            "remarks": [],
            "raw": raw,
            "confidence": 0.0,
        }
        mapped_count = 0
        for index, canonical in mapping.items():
            value = row[index] if index < len(row) else ""
            if not value and canonical in {"route", "pol", "pod"}:
                value = last_values.get(canonical, "")
            if value:
                last_values[canonical] = value
            if canonical == "ocean_freight":
                record[canonical] = parse_freight(value)
            elif canonical == "remarks":
                record[canonical] = split_remarks(value)
            else:
                record[canonical] = value
            if value:
                mapped_count += 1

        if not (
            record.get("pol")
            or record.get("pod")
            or record.get("carrier")
            or record.get("ocean_freight", {}).get("raw")
        ):
            continue
        record["confidence"] = round(min(0.99, mapped_count / max(1, len(mapping))), 2)
        records.append(record)

    confidence = 0.0
    if headers:
        confidence = round(min(0.99, len(mapping) / max(1, len(headers)) + (0.15 if records else 0)), 2)

    return {
        "table_index": table_index,
        "headers": headers,
        "mapped_columns": mapping,
        "records": records,
        "confidence": confidence,
    }


def build_prompt(extracted: ExtractedContent, normalized: list[dict[str, Any]]) -> str:
    preview_text = "\n\n".join(extracted.text_parts)[:12000]
    table_preview = json.dumps(
        [{"headers": item.get("headers"), "sample_records": item.get("records", [])[:5]} for item in normalized],
        ensure_ascii=False,
        indent=2,
    )[:12000]
    return f"""
You extract logistics freight/rate offers into strict JSON.
Return only JSON with this shape:
{{
  "records": [
    {{
      "route": "",
      "pol": "",
      "pod": "",
      "carrier": "",
      "space_situation": "",
      "etd": "",
      "ocean_freight": {{"raw": "", "currency": "USD", "20gp": null, "40hq": null}},
      "free_time": "",
      "remarks": []
    }}
  ],
  "warnings": []
}}

Known deterministic extraction:
{table_preview}

Raw text preview:
{preview_text}
""".strip()


def call_gemini(api_key: str, extracted: ExtractedContent, normalized: list[dict[str, Any]]) -> dict[str, Any]:
    prompt = build_prompt(extracted, normalized)
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1, "response_mime_type": "application/json"},
    }
    data = json.dumps(body).encode("utf-8")
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key=" + api_key
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.loads(response.read().decode("utf-8"))
    text = payload["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


def parse_upload(filename: str, data: bytes, gemini_key: str = "") -> dict[str, Any]:
    extracted = extract_content(filename, data)
    normalized_tables = [normalize_table(table, i) for i, table in enumerate(extracted.tables)]
    records = [record for table in normalized_tables for record in table["records"]]
    avg_confidence = round(
        sum(table["confidence"] for table in normalized_tables) / max(1, len(normalized_tables)),
        2,
    )
    warnings = list(extracted.warnings)
    ai_result = None
    ai_error = None

    if gemini_key:
        try:
            ai_result = call_gemini(gemini_key, extracted, normalized_tables)
        except (urllib.error.URLError, KeyError, json.JSONDecodeError, TimeoutError, ValueError) as exc:
            ai_error = str(exc)
            warnings.append("Gemini çağrısı başarısız oldu; deterministic sonuç döndürüldü.")

    return {
        "source": {
            "filename": filename,
            "file_type": extracted.file_type,
            "metadata": extracted.metadata,
            "tables_found": len(extracted.tables),
            "records_found": len(records),
            "confidence": avg_confidence,
        },
        "records": records,
        "tables": normalized_tables,
        "warnings": warnings,
        "ai_result": ai_result,
        "ai_error": ai_error,
    }


INDEX_HTML = r"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Rate Parser Otomasyonu</title>
  <style>
    :root {
      color-scheme: light;
      --page: #eef1f5;
      --surface: #ffffff;
      --surface-soft: #f8fafc;
      --ink: #151922;
      --muted: #667085;
      --line: #d6dce6;
      --line-strong: #b8c1cf;
      --green: #0f766e;
      --green-dark: #115e59;
      --blue: #315f96;
      --amber: #b7791f;
      --red: #b42318;
      --code: #111827;
      --shadow: 0 18px 42px rgba(18, 28, 45, .09);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      color: var(--ink);
      background:
        linear-gradient(180deg, #f7f9fc 0, var(--page) 340px, #e8ecf2 100%);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      letter-spacing: 0;
    }
    button, input { font: inherit; }
    button {
      min-height: 40px;
      border: 1px solid transparent;
      border-radius: 7px;
      padding: 9px 13px;
      cursor: pointer;
      font-weight: 700;
      transition: transform .15s ease, border-color .15s ease, background .15s ease, box-shadow .15s ease;
    }
    button:hover:not(:disabled) { transform: translateY(-1px); }
    button:disabled { opacity: .52; cursor: wait; }
    .app-header {
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, .92);
      backdrop-filter: blur(12px);
      position: sticky;
      top: 0;
      z-index: 20;
    }
    .header-inner {
      max-width: 1440px;
      margin: 0 auto;
      padding: 16px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 260px;
    }
    .mark {
      width: 38px;
      height: 38px;
      border-radius: 8px;
      background: linear-gradient(135deg, #0f766e, #315f96);
      color: #fff;
      display: grid;
      place-items: center;
      font-weight: 800;
      box-shadow: 0 10px 24px rgba(15, 118, 110, .2);
    }
    h1 {
      margin: 0;
      font-size: 19px;
      line-height: 1.15;
    }
    .subtitle {
      margin-top: 3px;
      color: var(--muted);
      font-size: 12px;
    }
    .header-actions {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      justify-content: flex-end;
    }
    .pill {
      border: 1px solid var(--line);
      background: #fff;
      border-radius: 999px;
      color: #344054;
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 8px 11px;
      font-size: 12px;
      font-weight: 700;
      white-space: nowrap;
    }
    .pulse {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: #12b76a;
      box-shadow: 0 0 0 4px rgba(18, 183, 106, .14);
    }
    .shell {
      max-width: 1440px;
      margin: 0 auto;
      padding: 22px 24px 28px;
      display: grid;
      grid-template-columns: 360px minmax(0, 1fr);
      gap: 18px;
      align-items: start;
    }
    .sidebar, .workspace, .summary-card, .result-surface {
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
    }
    .sidebar {
      padding: 18px;
      position: sticky;
      top: 88px;
    }
    .stack { display: grid; gap: 14px; }
    .section-title {
      margin: 0 0 10px;
      font-size: 13px;
      font-weight: 800;
      color: #344054;
      text-transform: uppercase;
      letter-spacing: .08em;
    }
    .dropzone {
      border: 1px dashed var(--line-strong);
      background: var(--surface-soft);
      border-radius: 8px;
      min-height: 176px;
      padding: 18px;
      display: grid;
      place-items: center;
      text-align: center;
      transition: border-color .16s ease, background .16s ease, box-shadow .16s ease;
    }
    .dropzone.dragging {
      border-color: var(--green);
      background: #eef8f6;
      box-shadow: inset 0 0 0 1px rgba(15, 118, 110, .18);
    }
    .file-input { display: none; }
    .file-symbol {
      width: 52px;
      height: 64px;
      margin: 0 auto 13px;
      border: 1px solid #a9b5c7;
      border-radius: 7px;
      background: #fff;
      position: relative;
    }
    .file-symbol::before {
      content: "";
      position: absolute;
      right: -1px;
      top: -1px;
      width: 18px;
      height: 18px;
      background: #dbeafe;
      border-left: 1px solid #a9b5c7;
      border-bottom: 1px solid #a9b5c7;
      border-radius: 0 7px 0 5px;
    }
    .file-name {
      margin: 0;
      color: var(--ink);
      font-size: 14px;
      font-weight: 800;
      overflow-wrap: anywhere;
    }
    .file-meta {
      margin: 6px 0 0;
      color: var(--muted);
      font-size: 12px;
    }
    .link-button {
      margin-top: 14px;
      background: #fff;
      color: var(--green-dark);
      border-color: var(--line);
    }
    label {
      display: block;
      margin-bottom: 7px;
      color: #475467;
      font-size: 12px;
      font-weight: 800;
    }
    input[type="password"] {
      width: 100%;
      height: 42px;
      border: 1px solid var(--line);
      border-radius: 7px;
      background: #fff;
      color: var(--ink);
      padding: 0 12px;
      outline: none;
    }
    input[type="password"]:focus {
      border-color: var(--green);
      box-shadow: 0 0 0 4px rgba(15, 118, 110, .12);
    }
    .action-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .primary {
      background: var(--green);
      color: #fff;
      box-shadow: 0 12px 24px rgba(15, 118, 110, .18);
    }
    .primary:hover:not(:disabled) { background: var(--green-dark); }
    .secondary {
      background: #fff;
      color: #344054;
      border-color: var(--line);
    }
    .pipeline {
      border-top: 1px solid var(--line);
      padding-top: 15px;
      display: grid;
      gap: 10px;
    }
    .step {
      display: grid;
      grid-template-columns: 26px 1fr;
      gap: 10px;
      align-items: center;
      color: #475467;
      font-size: 13px;
      font-weight: 650;
    }
    .step-dot {
      width: 26px;
      height: 26px;
      border-radius: 50%;
      display: grid;
      place-items: center;
      background: #edf2f7;
      border: 1px solid var(--line);
      color: #667085;
      font-size: 12px;
      font-weight: 800;
    }
    .step.done .step-dot { background: #e7f6f3; color: var(--green-dark); border-color: #b7ded8; }
    .workspace {
      min-width: 0;
      overflow: hidden;
    }
    .workspace-top {
      padding: 18px;
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 14px;
    }
    .workspace-title h2 {
      margin: 0;
      font-size: 18px;
      line-height: 1.2;
    }
    .workspace-title p {
      margin: 5px 0 0;
      color: var(--muted);
      font-size: 13px;
    }
    .summary-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(130px, 1fr));
      gap: 12px;
      padding: 18px;
      background: #fbfcfe;
      border-bottom: 1px solid var(--line);
    }
    .summary-card {
      box-shadow: none;
      padding: 14px;
      min-height: 88px;
    }
    .summary-card span {
      display: block;
      color: var(--muted);
      font-size: 12px;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: .06em;
    }
    .summary-card strong {
      display: block;
      margin-top: 8px;
      font-size: 28px;
      line-height: 1;
    }
    .summary-card small {
      display: block;
      margin-top: 7px;
      color: #667085;
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    .tabs {
      display: flex;
      gap: 6px;
      padding: 12px 18px 0;
      background: #fff;
      border-bottom: 1px solid var(--line);
      overflow-x: auto;
    }
    .tab {
      border: 1px solid transparent;
      background: transparent;
      color: #667085;
      border-radius: 7px 7px 0 0;
      padding: 10px 13px;
      min-height: 38px;
      white-space: nowrap;
    }
    .tab.active {
      color: var(--green-dark);
      background: #f4fbf9;
      border-color: var(--line);
      border-bottom-color: #f4fbf9;
    }
    .content-pad { padding: 18px; }
    .result-surface {
      box-shadow: none;
      overflow: hidden;
    }
    .table-toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 12px 14px;
      border-bottom: 1px solid var(--line);
      background: #fff;
    }
    .table-toolbar strong { font-size: 13px; }
    .table-wrap {
      overflow: auto;
      max-height: 640px;
      background: #fff;
    }
    table {
      width: 100%;
      min-width: 1120px;
      border-collapse: separate;
      border-spacing: 0;
      font-size: 13px;
    }
    th, td {
      border-bottom: 1px solid var(--line);
      padding: 12px 13px;
      vertical-align: top;
      text-align: left;
    }
    th {
      position: sticky;
      top: 0;
      z-index: 2;
      background: #f5f7fb;
      color: #475467;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: .06em;
    }
    tbody tr:nth-child(even) td { background: #fbfcfe; }
    tbody tr:hover td { background: #f1f8f7; }
    .route-chip {
      display: inline-flex;
      align-items: center;
      min-height: 26px;
      border-radius: 999px;
      background: #eaf4f2;
      color: var(--green-dark);
      padding: 4px 9px;
      font-size: 12px;
      font-weight: 800;
      white-space: nowrap;
    }
    .money {
      color: #174d8c;
      font-weight: 800;
      white-space: pre-wrap;
    }
    .muted-cell {
      color: #475467;
      white-space: pre-wrap;
    }
    .remarks {
      color: #344054;
      white-space: pre-wrap;
      min-width: 240px;
    }
    .confidence {
      color: var(--green-dark);
      font-weight: 800;
      white-space: nowrap;
    }
    .jsonbox {
      background: var(--code);
      color: #f3f7ff;
      border-radius: 8px;
      border: 1px solid #263244;
      padding: 16px;
      overflow: auto;
      max-height: 680px;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.04);
    }
    .json, td pre {
      margin: 0;
      white-space: pre-wrap;
      word-break: break-word;
      font-family: "Cascadia Code", Consolas, monospace;
      font-size: 12px;
      line-height: 1.5;
    }
    .warning {
      margin: 0 18px 14px;
      border: 1px solid #f0c36d;
      background: #fff8e8;
      color: #7a4f00;
      border-radius: 8px;
      padding: 11px 12px;
      font-size: 13px;
    }
    .empty {
      min-height: 360px;
      display: grid;
      place-items: center;
      text-align: center;
      border: 1px dashed var(--line-strong);
      border-radius: 8px;
      background: #fff;
      color: var(--muted);
      padding: 28px;
    }
    .empty strong {
      display: block;
      color: #344054;
      font-size: 16px;
      margin-bottom: 6px;
    }
    @media (max-width: 1080px) {
      .shell { grid-template-columns: 1fr; }
      .sidebar { position: static; }
      .summary-grid { grid-template-columns: repeat(2, 1fr); }
    }
    @media (max-width: 680px) {
      .header-inner, .shell { padding-left: 14px; padding-right: 14px; }
      .header-inner, .workspace-top { flex-direction: column; align-items: stretch; }
      .header-actions { justify-content: flex-start; }
      .summary-grid { grid-template-columns: 1fr; }
      .action-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header class="app-header">
    <div class="header-inner">
      <div class="brand">
        <div class="mark">RP</div>
        <div>
          <h1>Rate Parser Otomasyonu</h1>
          <div class="subtitle">Operasyon Paneli</div>
        </div>
      </div>
      <div class="header-actions">
        <span class="pill"><span class="pulse"></span>Yerel sunucu aktif</span>
        <span class="pill">EML</span>
        <span class="pill">HTML</span>
        <span class="pill">CSV/XLSX</span>
        <span class="pill">DOCX/TXT</span>
      </div>
    </div>
  </header>

  <main class="shell">
    <aside class="sidebar">
      <div class="stack">
        <div>
          <h2 class="section-title">Girdi</h2>
          <label class="dropzone" id="dropzone" for="file">
            <input class="file-input" id="file" type="file">
            <div>
              <div class="file-symbol"></div>
              <p class="file-name" id="fileName">Dosya bekleniyor</p>
              <p class="file-meta" id="fileMeta">Hazır</p>
              <button type="button" class="link-button" id="selectBtn">Dosya Seç</button>
            </div>
          </label>
        </div>

        <div>
          <h2 class="section-title">AI Katmanı</h2>
          <label for="gemini">Gemini API key</label>
          <input id="gemini" type="password" placeholder="Opsiyonel">
        </div>

        <div class="action-grid">
          <button class="primary" id="parseBtn">Parse Et</button>
          <button class="secondary" id="downloadBtn" disabled>JSON İndir</button>
        </div>

        <div class="pipeline" aria-label="pipeline">
          <div class="step" id="stepFile"><span class="step-dot">1</span><span>Dosya</span></div>
          <div class="step" id="stepTable"><span class="step-dot">2</span><span>Tablo</span></div>
          <div class="step" id="stepMap"><span class="step-dot">3</span><span>Eşleme</span></div>
          <div class="step" id="stepJson"><span class="step-dot">4</span><span>JSON</span></div>
        </div>
      </div>
    </aside>

    <section class="workspace">
      <div class="workspace-top">
        <div class="workspace-title">
          <h2>İşleme Paneli</h2>
          <p id="sourceLine">Beklemede</p>
        </div>
        <span class="pill" id="aiStatus">AI pasif</span>
      </div>

      <div class="summary-grid">
        <div class="summary-card"><span>Kayıt</span><strong id="recordsMetric">0</strong><small>Satır</small></div>
        <div class="summary-card"><span>Tablo</span><strong id="tablesMetric">0</strong><small>Yapı</small></div>
        <div class="summary-card"><span>Güven</span><strong id="confidenceMetric">0%</strong><small>Skor</small></div>
        <div class="summary-card"><span>Format</span><strong id="formatMetric">-</strong><small id="dateMetric">Beklemede</small></div>
      </div>

      <div id="warnings"></div>

      <div class="tabs">
        <button class="tab active" data-tab="records">Kayıtlar</button>
        <button class="tab" data-tab="json">JSON</button>
        <button class="tab" data-tab="ai">AI Sonucu</button>
      </div>

      <div class="content-pad">
        <div id="recordsView"></div>
        <div id="jsonView" style="display:none;"></div>
        <div id="aiView" style="display:none;"></div>
      </div>
    </section>
  </main>

  <script>
    const fileInput = document.getElementById('file');
    const dropzone = document.getElementById('dropzone');
    const selectBtn = document.getElementById('selectBtn');
    const fileName = document.getElementById('fileName');
    const fileMeta = document.getElementById('fileMeta');
    const geminiInput = document.getElementById('gemini');
    const parseBtn = document.getElementById('parseBtn');
    const downloadBtn = document.getElementById('downloadBtn');
    const recordsView = document.getElementById('recordsView');
    const jsonView = document.getElementById('jsonView');
    const aiView = document.getElementById('aiView');
    const warnings = document.getElementById('warnings');
    const sourceLine = document.getElementById('sourceLine');
    const aiStatus = document.getElementById('aiStatus');
    let lastResult = null;
    let selectedFile = null;

    function escapeHtml(value) {
      return String(value ?? '').replace(/[&<>"']/g, char => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'
      }[char]));
    }

    function formatBytes(bytes) {
      if (!bytes) return '0 B';
      const units = ['B', 'KB', 'MB', 'GB'];
      const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
      return `${(bytes / Math.pow(1024, index)).toFixed(index ? 1 : 0)} ${units[index]}`;
    }

    function arrayBufferToBase64(buffer) {
      const bytes = new Uint8Array(buffer);
      let binary = '';
      for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
      return btoa(binary);
    }

    function setStep(id, done) {
      document.getElementById(id).classList.toggle('done', Boolean(done));
    }

    function resetSteps() {
      ['stepFile', 'stepTable', 'stepMap', 'stepJson'].forEach(id => setStep(id, false));
    }

    function setLoading(isLoading) {
      parseBtn.disabled = isLoading;
      parseBtn.textContent = isLoading ? 'İşleniyor' : 'Parse Et';
    }

    function setFile(file) {
      selectedFile = file;
      fileName.textContent = file ? file.name : 'Dosya bekleniyor';
      fileMeta.textContent = file ? `${formatBytes(file.size)} · ${file.type || 'Bilinmeyen tür'}` : 'Hazır';
      resetSteps();
      if (file) setStep('stepFile', true);
    }

    function renderWarnings(items) {
      warnings.innerHTML = '';
      if (!items || !items.length) return;
      warnings.innerHTML = '<div class="warning">' + items.map(escapeHtml).join('<br>') + '</div>';
    }

    function renderMetrics(result) {
      const source = result.source || {};
      document.getElementById('recordsMetric').textContent = source.records_found || 0;
      document.getElementById('tablesMetric').textContent = source.tables_found || 0;
      document.getElementById('confidenceMetric').textContent = Math.round((source.confidence || 0) * 100) + '%';
      document.getElementById('formatMetric').textContent = String(source.file_type || '-').toUpperCase();
      document.getElementById('dateMetric').textContent = source.metadata?.date || 'Tarih yok';
      sourceLine.textContent = source.filename ? `${source.filename} · ${source.metadata?.subject || 'Konu yok'}` : 'Beklemede';
      aiStatus.textContent = result.ai_result ? 'AI sonucu hazır' : (result.ai_error ? 'AI hata verdi' : 'AI pasif');
    }

    function renderRecords(records) {
      if (!records || !records.length) {
        recordsView.innerHTML = '<div class="empty"><div><strong>Beklemede</strong><span>Kayıt yok</span></div></div>';
        return;
      }
      const rows = records.map((record, index) => `
        <tr>
          <td class="muted-cell">${index + 1}</td>
          <td><span class="route-chip">${escapeHtml(record.route || '-')}</span></td>
          <td class="muted-cell">${escapeHtml(record.pol)}</td>
          <td class="muted-cell">${escapeHtml(record.pod)}</td>
          <td class="muted-cell">${escapeHtml(record.carrier)}</td>
          <td class="muted-cell">${escapeHtml(record.space_situation)}</td>
          <td class="muted-cell">${escapeHtml(record.etd)}</td>
          <td class="money">${escapeHtml(record.ocean_freight?.raw || '')}</td>
          <td class="muted-cell">${escapeHtml(record.free_time)}</td>
          <td class="remarks">${escapeHtml((record.remarks || []).join('\n'))}</td>
          <td class="confidence">${escapeHtml(Math.round((record.confidence || 0) * 100))}%</td>
        </tr>`).join('');
      recordsView.innerHTML = `
        <div class="result-surface">
          <div class="table-toolbar">
            <strong>Normalize edilmiş kayıtlar</strong>
            <span class="pill">${records.length} satır</span>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr>
                <th>#</th><th>Route</th><th>POL</th><th>POD</th><th>Carrier</th><th>Space</th>
                <th>ETD / Validity</th><th>Freight</th><th>Free Time</th><th>Remarks</th><th>Güven</th>
              </tr></thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>`;
    }

    function renderJson(result) {
      jsonView.innerHTML = '<div class="jsonbox"><pre class="json">' + escapeHtml(JSON.stringify(result, null, 2)) + '</pre></div>';
      aiView.innerHTML = result.ai_result
        ? '<div class="jsonbox"><pre class="json">' + escapeHtml(JSON.stringify(result.ai_result, null, 2)) + '</pre></div>'
        : '<div class="empty"><div><strong>AI sonucu yok</strong><span>' + escapeHtml(result.ai_error || 'Gemini API key girilmedi.') + '</span></div></div>';
    }

    async function parseFile() {
      const file = selectedFile || fileInput.files[0];
      if (!file) {
        renderWarnings(['Önce bir dosya seç.']);
        return;
      }
      setLoading(true);
      renderWarnings([]);
      try {
        const buffer = await file.arrayBuffer();
        const response = await fetch('/api/parse', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            filename: file.name,
            content_base64: arrayBufferToBase64(buffer),
            gemini_key: geminiInput.value.trim()
          })
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Parse başarısız');
        lastResult = result;
        renderWarnings(result.warnings);
        renderMetrics(result);
        renderRecords(result.records);
        renderJson(result);
        downloadBtn.disabled = false;
        setStep('stepTable', result.source.tables_found > 0);
        setStep('stepMap', result.source.records_found > 0);
        setStep('stepJson', true);
      } catch (error) {
        renderWarnings([error.message]);
      } finally {
        setLoading(false);
      }
    }

    function downloadJson() {
      if (!lastResult) return;
      const blob = new Blob([JSON.stringify(lastResult, null, 2)], {type: 'application/json'});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'parsed-output.json';
      a.click();
      URL.revokeObjectURL(url);
    }

    document.querySelectorAll('.tab').forEach(tab => {
      tab.addEventListener('click', () => {
        document.querySelectorAll('.tab').forEach(item => item.classList.remove('active'));
        tab.classList.add('active');
        recordsView.style.display = tab.dataset.tab === 'records' ? '' : 'none';
        jsonView.style.display = tab.dataset.tab === 'json' ? '' : 'none';
        aiView.style.display = tab.dataset.tab === 'ai' ? '' : 'none';
      });
    });

    selectBtn.addEventListener('click', event => {
      event.preventDefault();
      fileInput.click();
    });
    fileInput.addEventListener('change', () => setFile(fileInput.files[0] || null));
    ['dragenter', 'dragover'].forEach(name => {
      dropzone.addEventListener(name, event => {
        event.preventDefault();
        dropzone.classList.add('dragging');
      });
    });
    ['dragleave', 'drop'].forEach(name => {
      dropzone.addEventListener(name, event => {
        event.preventDefault();
        dropzone.classList.remove('dragging');
      });
    });
    dropzone.addEventListener('drop', event => {
      const file = event.dataTransfer.files[0];
      if (!file) return;
      fileInput.files = event.dataTransfer.files;
      setFile(file);
    });

    parseBtn.addEventListener('click', parseFile);
    downloadBtn.addEventListener('click', downloadJson);
    renderRecords([]);
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "RateParser/0.1"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), format % args))

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path not in {"/", "/index.html"}:
            self.send_error(404)
            return
        body = INDEX_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/api/parse":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_UPLOAD_BYTES:
                self.send_json(413, {"error": "Dosya boyutu geçersiz veya çok büyük."})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            filename = clean_text(payload.get("filename") or "upload")
            content_b64 = payload.get("content_base64") or ""
            gemini_key = clean_text(payload.get("gemini_key") or "")
            data = base64.b64decode(content_b64)
            result = parse_upload(filename, data, gemini_key)
            self.send_json(200, result)
        except Exception as exc:
            self.send_json(400, {"error": str(exc)})


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Rate Parser Otomasyonu: http://{HOST}:{PORT}")
    print("Kapatmak için Ctrl+C")
    server.serve_forever()


if __name__ == "__main__":
    main()
