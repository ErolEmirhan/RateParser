import PostalMime from "postal-mime";

export type Freight = {
  raw?: string;
  currency?: string | null;
  "20gp"?: number;
  "40hq"?: number;
  amounts?: number[];
};

export type RateRecord = {
  route: string;
  pol: string;
  pod: string;
  carrier: string;
  space_situation: string;
  etd: string;
  ocean_freight: Freight;
  free_time: string;
  remarks: string[];
  confidence: number;
  raw?: Record<string, string>;
};

export type ParseResult = {
  source: {
    filename: string;
    file_type: string;
    metadata: {
      subject?: string;
      from?: string;
      to?: string;
      date?: string;
      attachments?: Array<{ filename: string | null; content_type: string; bytes: number }>;
    };
    tables_found: number;
    records_found: number;
    confidence: number;
  };
  records: RateRecord[];
  tables: Array<{
    table_index: number;
    headers: string[];
    mapped_columns: Record<number, string>;
    records: RateRecord[];
    confidence: number;
  }>;
  warnings: string[];
  ai_result: unknown | null;
  ai_error: string | null;
};

type ExtractedContent = {
  fileType: string;
  metadata: ParseResult["source"]["metadata"];
  textParts: string[];
  htmlParts: string[];
  tables: string[][][];
  warnings: string[];
};

const canonicalColumns: Record<string, string[]> = {
  route: ["route", "routing", "via", "service", "hat", "guzergah"],
  pol: ["pol", "portofloading", "loadingport", "origin", "from", "departure", "cikislimani", "yuklemelimani"],
  pod: ["pod", "portofdischarge", "dischargeport", "destination", "to", "arrival", "varislimani", "bosaltmalimani"],
  carrier: ["carrier", "line", "shippingline", "vesseloperator", "tasiyici"],
  space_situation: ["spacesituation", "space", "status", "availability", "allocation", "durum", "yer"],
  etd: ["etd", "eta", "vessel", "schedule", "departuredate", "validity", "valid", "till", "cutoff"],
  ocean_freight: ["of", "oceanfreight", "freight", "rate", "price", "amount", "navlun", "of20gp40hq", "20gp40hq", "20gp40hc"],
  free_time: ["freetime", "freedays", "detention", "demurrage", "free", "sure"],
  remarks: ["remark", "remarks", "note", "notes", "condition", "conditions", "aciklama", "not"]
};

const signatureMarkers = ["best regards", "kind regards", "thanks & regards", "from:", "sent:", "date:", "_____", "发件人"];
const htmlReplyMarkers = ["best regards", "kind regards", "thanks &amp; regards", "thanks & regards", ">from:", "from:&nbsp;", "发件人", "_____"];

function cleanText(value?: string | null) {
  if (!value) return "";
  return value
    .replace(/\u00a0/g, " ")
    .replace(/[ \t\r\f\v]+/g, " ")
    .replace(/\n\s*/g, "\n")
    .trim();
}

function normalizeKey(value: string) {
  return value
    .toLocaleLowerCase("tr-TR")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[ıİ]/g, "i")
    .replace(/[şŞ]/g, "s")
    .replace(/[ğĞ]/g, "g")
    .replace(/[üÜ]/g, "u")
    .replace(/[öÖ]/g, "o")
    .replace(/[çÇ]/g, "c")
    .replace(/[^a-z0-9]+/g, "");
}

function canonicalizeHeader(header: string) {
  const key = normalizeKey(header);
  if (!key) return null;
  for (const [canonical, synonyms] of Object.entries(canonicalColumns)) {
    if (synonyms.includes(key)) return canonical;
    for (const word of synonyms) {
      if (word.length >= 5 && key.length >= word.length + 3 && key.includes(word)) {
        return canonical;
      }
    }
  }
  return null;
}

function splitRemarks(value: string) {
  const cleaned = cleanText(value).replace(/^(\d+\.)\s*\n\s*/gm, "$1 ");
  if (!cleaned) return [];
  return cleaned
    .split(/\n+|(?=\b\d+\.\s)/g)
    .map(cleanText)
    .filter(Boolean);
}

function parseFreight(value: string): Freight {
  const raw = cleanText(value);
  const result: Freight = { raw };
  if (!raw) return result;
  result.currency = /\bUSD\b|\$/i.test(raw) || /\d/.test(raw) ? "USD" : null;
  const slashPair = raw.match(/(\d{3,6}(?:\.\d+)?)\s*\/\s*(\d{3,6}(?:\.\d+)?)/);
  if (slashPair) {
    result["20gp"] = Number(slashPair[1]);
    result["40hq"] = Number(slashPair[2]);
    return result;
  }
  const numbers = Array.from(raw.matchAll(/(?<![A-Za-z])\d{2,6}(?:,\d{3})?(?:\.\d+)?/g)).map((match) =>
    Number(match[0].replace(/,/g, ""))
  );
  if (raw.includes("40") && numbers.length) result["40hq"] = numbers[0];
  else if (numbers.length) result.amounts = numbers;
  return result;
}

function inferFileType(file: File) {
  const suffix = file.name.split(".").pop()?.toLowerCase();
  if (suffix) return suffix;
  if (file.type.includes("html")) return "html";
  if (file.type.includes("csv")) return "csv";
  return "text";
}

function latestHtmlFragment(html: string) {
  const lower = html.toLowerCase();
  const firstTable = lower.indexOf("<table");
  const searchFrom = Math.max(0, firstTable);
  const indexes = htmlReplyMarkers
    .map((marker) => lower.indexOf(marker, searchFrom))
    .filter((index) => index !== -1);
  return indexes.length ? html.slice(0, Math.min(...indexes)) : html;
}

function extractHtmlTables(html: string) {
  if (!html) return [];
  const doc = new DOMParser().parseFromString(html, "text/html");
  return Array.from(doc.querySelectorAll("table"))
    .map((table) => tableToGrid(table))
    .filter((grid) => grid.length >= 2 && Math.max(...grid.map((row) => row.length)) >= 2);
}

function tableToGrid(table: HTMLTableElement) {
  const rows: string[][] = [];
  const spans = new Map<number, { value: string; remaining: number }>();

  for (const tr of Array.from(table.querySelectorAll("tr"))) {
    const row: string[] = [];
    let col = 0;

    const fillSpans = () => {
      while (spans.has(col)) {
        const span = spans.get(col)!;
        row.push(span.value);
        if (span.remaining <= 1) spans.delete(col);
        else spans.set(col, { value: span.value, remaining: span.remaining - 1 });
        col += 1;
      }
    };

    for (const cell of Array.from(tr.querySelectorAll("th,td"))) {
      fillSpans();
      const text = cleanText(cell.textContent ?? "");
      const rowSpan = Math.max(1, Number(cell.getAttribute("rowspan") ?? "1") || 1);
      const colSpan = Math.max(1, Number(cell.getAttribute("colspan") ?? "1") || 1);
      for (let i = 0; i < colSpan; i += 1) {
        row.push(text);
        if (rowSpan > 1) spans.set(col, { value: text, remaining: rowSpan - 1 });
        col += 1;
      }
    }
    fillSpans();
    if (row.some(Boolean)) rows.push(row);
  }

  return rows;
}

function latestVisibleText(text: string) {
  const kept: string[] = [];
  let seenTable = false;
  for (const line of text.split(/\r?\n/)) {
    const lower = line.trim().toLowerCase();
    if (line.includes("\t")) seenTable = true;
    if (seenTable && signatureMarkers.some((marker) => lower.startsWith(marker) || lower === marker)) break;
    kept.push(line);
  }
  return kept.join("\n");
}

function extractTextTables(text: string) {
  const lines = latestVisibleText(text)
    .split(/\r?\n/)
    .map((line) => line.trimEnd());
  const tables: string[][][] = [];
  const current: string[][] = [];
  let expectedCols = 0;

  for (const line of lines) {
    if (!line.includes("\t")) {
      if (current.length && line.trim()) {
        current[current.length - 1][current[current.length - 1].length - 1] = cleanText(
          `${current[current.length - 1][current[current.length - 1].length - 1]}\n${line.trim()}`
        );
      }
      continue;
    }
    const cells = line
      .split("\t")
      .map(cleanText)
      .filter(Boolean);
    if (!cells.length) continue;
    if (!current.length) expectedCols = cells.length;
    else if (expectedCols && cells.length < Math.max(2, Math.floor(expectedCols / 2))) {
      current[current.length - 1][current[current.length - 1].length - 1] = cleanText(
        `${current[current.length - 1][current[current.length - 1].length - 1]}\n${cells.join(" ")}`
      );
      continue;
    }
    current.push(cells);
  }

  if (current.length >= 2) tables.push(current);
  return tables;
}

function extractCsvTable(text: string, delimiter?: string) {
  const resolvedDelimiter = delimiter ?? (text.includes("\t") ? "\t" : ",");
  return text
    .split(/\r?\n/)
    .map((line) => line.split(resolvedDelimiter).map(cleanText))
    .filter((row) => row.some(Boolean));
}

async function extractContent(file: File): Promise<ExtractedContent> {
  const fileType = inferFileType(file);
  const warnings: string[] = [];
  const textParts: string[] = [];
  const htmlParts: string[] = [];
  let tables: string[][][] = [];
  let metadata: ParseResult["source"]["metadata"] = {};

  if (fileType === "eml") {
    const email = await PostalMime.parse(await file.arrayBuffer(), { attachmentEncoding: "arraybuffer" });
    metadata = {
      subject: email.subject ?? "",
      from: email.from ? `${email.from.name ? `${email.from.name} ` : ""}<${email.from.address ?? ""}>` : "",
      to: email.to?.map((item) => ("address" in item ? `${item.name ? `${item.name} ` : ""}<${item.address}>` : item.name)).join(", ") ?? "",
      date: email.date ?? "",
      attachments: email.attachments.map((attachment) => ({
        filename: attachment.filename,
        content_type: attachment.mimeType,
        bytes:
          typeof attachment.content === "string"
            ? attachment.content.length
            : attachment.content instanceof ArrayBuffer
              ? attachment.content.byteLength
              : attachment.content.byteLength
      }))
    };
    if (email.text) textParts.push(email.text);
    if (typeof email.html === "string") htmlParts.push(email.html);
    for (const html of htmlParts) tables.push(...extractHtmlTables(latestHtmlFragment(html)));
    if (!tables.length) {
      for (const text of textParts) tables.push(...extractTextTables(text));
    }
  } else {
    const text = await file.text();
    if (fileType === "html" || fileType === "htm") {
      htmlParts.push(text);
      tables.push(...extractHtmlTables(latestHtmlFragment(text)));
    } else if (fileType === "csv" || fileType === "tsv") {
      tables.push(extractCsvTable(text, fileType === "tsv" ? "\t" : undefined));
    } else {
      textParts.push(text);
      tables.push(...extractTextTables(text));
    }
  }

  if (!tables.length) {
    warnings.push("Tablo bulunamadı; bu format için backend/OCR katmanı gerekebilir.");
  }

  return { fileType, metadata, textParts, htmlParts, tables, warnings };
}

function headerScore(row: string[]) {
  return row.filter((cell) => canonicalizeHeader(cell)).length;
}

function findHeaderRow(table: string[][]) {
  let bestIndex = 0;
  let bestScore = -1;
  table.slice(0, 10).forEach((row, index) => {
    const score = headerScore(row);
    if (score > bestScore) {
      bestIndex = index;
      bestScore = score;
    }
  });
  return bestIndex;
}

function normalizeTable(table: string[][], tableIndex: number): ParseResult["tables"][number] {
  const rows = table.map((row) => row.map(cleanText)).filter((row) => row.some(Boolean));
  if (rows.length < 2) {
    return { table_index: tableIndex, headers: [], mapped_columns: {}, records: [], confidence: 0 };
  }

  const headerIndex = findHeaderRow(rows);
  const headers = rows[headerIndex];
  const mapping: Record<number, string> = {};
  const used = new Set<string>();
  headers.forEach((header, index) => {
    const canonical = canonicalizeHeader(header);
    if (canonical && !used.has(canonical)) {
      mapping[index] = canonical;
      used.add(canonical);
    }
  });

  const records: RateRecord[] = [];
  const lastValues: Record<string, string> = {};

  for (const row of rows.slice(headerIndex + 1)) {
    if (headerScore(row) >= 3) continue;

    const raw = Object.fromEntries(row.map((value, index) => [headers[index] ?? `column_${index + 1}`, value]));
    const record: RateRecord = {
      route: "",
      pol: "",
      pod: "",
      carrier: "",
      space_situation: "",
      etd: "",
      ocean_freight: { raw: "" },
      free_time: "",
      remarks: [],
      raw,
      confidence: 0
    };
    let mappedCount = 0;

    for (const [indexText, canonical] of Object.entries(mapping)) {
      const index = Number(indexText);
      let value = row[index] ?? "";
      if (!value && ["route", "pol", "pod"].includes(canonical)) value = lastValues[canonical] ?? "";
      if (value) lastValues[canonical] = value;

      if (canonical === "ocean_freight") record.ocean_freight = parseFreight(value);
      else if (canonical === "remarks") record.remarks = splitRemarks(value);
      else (record as unknown as Record<string, string>)[canonical] = value;

      if (value) mappedCount += 1;
    }

    if (!record.pol && !record.pod && !record.carrier && !record.ocean_freight.raw) continue;
    record.confidence = Math.round(Math.min(0.99, mappedCount / Math.max(1, Object.keys(mapping).length)) * 100) / 100;
    records.push(record);
  }

  const confidence = headers.length
    ? Math.round(Math.min(0.99, Object.keys(mapping).length / Math.max(1, headers.length) + (records.length ? 0.15 : 0)) * 100) / 100
    : 0;

  return { table_index: tableIndex, headers, mapped_columns: mapping, records, confidence };
}

export async function parseClientFile(file: File, geminiKey = ""): Promise<ParseResult> {
  const extracted = await extractContent(file);
  const normalizedTables = extracted.tables.map((table, index) => normalizeTable(table, index));
  const records = normalizedTables.flatMap((table) => table.records);
  const confidence =
    Math.round(
      (normalizedTables.reduce((total, table) => total + table.confidence, 0) / Math.max(1, normalizedTables.length)) * 100
    ) / 100;

  const warnings = [...extracted.warnings];
  if (geminiKey.trim()) {
    warnings.push("Vercel sürümünde güvenlik nedeniyle Gemini key tarayıcıdan kullanılmıyor; AI katmanı backend ile bağlanmalı.");
  }

  return {
    source: {
      filename: file.name,
      file_type: extracted.fileType,
      metadata: extracted.metadata,
      tables_found: extracted.tables.length,
      records_found: records.length,
      confidence
    },
    records,
    tables: normalizedTables,
    warnings,
    ai_result: null,
    ai_error: geminiKey.trim() ? "AI key tarayıcıda kullanılmadı." : null
  };
}
