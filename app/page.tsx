"use client";

import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Clipboard,
  Database,
  Download,
  FileJson,
  FileText,
  KeyRound,
  Loader2,
  Play,
  Server,
  ShieldCheck,
  UploadCloud
} from "lucide-react";
import { ChangeEvent, DragEvent, useMemo, useState } from "react";

type Freight = {
  raw?: string;
  currency?: string | null;
  "20gp"?: number;
  "40hq"?: number;
  amounts?: number[];
};

type RateRecord = {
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

type ParseResult = {
  source: {
    filename: string;
    file_type: string;
    metadata: {
      subject?: string;
      from?: string;
      to?: string;
      date?: string;
      attachments?: Array<{ filename: string; content_type: string; bytes: number }>;
    };
    tables_found: number;
    records_found: number;
    confidence: number;
  };
  records: RateRecord[];
  tables: unknown[];
  warnings: string[];
  ai_result: unknown | null;
  ai_error: string | null;
};

const tabs = [
  { id: "records", label: "Kayıtlar", icon: Database },
  { id: "json", label: "JSON", icon: FileJson },
  { id: "ai", label: "AI", icon: Brain }
] as const;

type TabId = (typeof tabs)[number]["id"];

function formatBytes(bytes: number) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / Math.pow(1024, index)).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function fileToBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result ?? "");
      resolve(value.includes(",") ? value.split(",")[1] : value);
    };
    reader.onerror = () => reject(reader.error ?? new Error("Dosya okunamadı."));
    reader.readAsDataURL(file);
  });
}

function exportJson(filename: string, payload: unknown) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export default function Home() {
  const [file, setFile] = useState<File | null>(null);
  const [geminiKey, setGeminiKey] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  const [activeTab, setActiveTab] = useState<TabId>("records");
  const [result, setResult] = useState<ParseResult | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(0);

  const selectedRecord = result?.records[selectedIndex] ?? result?.records[0] ?? null;
  const resultJson = useMemo(() => (result ? JSON.stringify(result, null, 2) : ""), [result]);
  const aiJson = useMemo(() => {
    if (!result?.ai_result) return "";
    return JSON.stringify(result.ai_result, null, 2);
  }, [result]);

  function selectFile(nextFile: File | null) {
    setFile(nextFile);
    setResult(null);
    setError("");
    setSelectedIndex(0);
    setCopied(false);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    selectFile(event.target.files?.[0] ?? null);
  }

  function handleDrag(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(true);
  }

  function handleDragLeave(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
  }

  function handleDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setIsDragging(false);
    selectFile(event.dataTransfer.files?.[0] ?? null);
  }

  async function parseFile() {
    if (!file) {
      setError("Dosya seçilmedi.");
      return;
    }

    setIsParsing(true);
    setError("");
    setCopied(false);

    try {
      const contentBase64 = await fileToBase64(file);
      const response = await fetch("/api/parse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          filename: file.name,
          content_base64: contentBase64,
          gemini_key: geminiKey.trim()
        })
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail || payload.error || "Parse işlemi başarısız.");
      }
      setResult(payload);
      setSelectedIndex(0);
      setActiveTab("records");
    } catch (parseError) {
      setError(parseError instanceof Error ? parseError.message : "Beklenmeyen hata.");
    } finally {
      setIsParsing(false);
    }
  }

  async function copyJson() {
    if (!resultJson) return;
    await navigator.clipboard.writeText(resultJson);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1400);
  }

  const pipeline = [
    { label: "Dosya", done: Boolean(file), icon: FileText },
    { label: "Tablo", done: Boolean(result?.source.tables_found), icon: Database },
    { label: "Şema", done: Boolean(result?.source.records_found), icon: ShieldCheck },
    { label: "JSON", done: Boolean(result), icon: FileJson }
  ];

  return (
    <main className="workbench">
      <header className="topbar">
        <div className="brand">
          <div className="brandMark">RP</div>
          <div>
            <h1>Rate Parser Workbench</h1>
            <p>Operasyon Paneli</p>
          </div>
        </div>
        <div className="topStatus">
          <span className="statusPill ok">
            <Server size={15} />
            Python Engine
          </span>
          <span className="statusPill">
            <Brain size={15} />
            {geminiKey ? "Gemini hazır" : "AI opsiyonel"}
          </span>
        </div>
      </header>

      <section className="layout">
        <aside className="intakePanel">
          <div className="panelHeader">
            <span>Intake</span>
            <strong>{file ? "Hazır" : "Bekliyor"}</strong>
          </div>

          <label
            className={`dropzone ${isDragging ? "isDragging" : ""}`}
            onDragOver={handleDrag}
            onDragEnter={handleDrag}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <input type="file" onChange={handleFileChange} />
            <UploadCloud size={34} />
            <strong>{file ? file.name : "Dosya seç"}</strong>
            <span>{file ? `${formatBytes(file.size)} · ${file.type || "Bilinmeyen tür"}` : "EML, HTML, CSV, XLSX, DOCX, TXT"}</span>
          </label>

          <div className="fieldGroup">
            <label htmlFor="gemini">
              <KeyRound size={15} />
              Gemini API Key
            </label>
            <input
              id="gemini"
              type="password"
              value={geminiKey}
              onChange={(event) => setGeminiKey(event.target.value)}
              placeholder="Opsiyonel"
            />
          </div>

          <div className="actions">
            <button className="primaryButton" type="button" onClick={parseFile} disabled={isParsing || !file}>
              {isParsing ? <Loader2 className="spin" size={17} /> : <Play size={17} />}
              Parse Et
            </button>
            <button
              className="ghostButton"
              type="button"
              disabled={!result}
              onClick={() => result && exportJson("parsed-output.json", result)}
            >
              <Download size={17} />
              İndir
            </button>
          </div>

          <div className="pipeline">
            {pipeline.map((step) => {
              const Icon = step.icon;
              return (
                <div className={`pipelineStep ${step.done ? "done" : ""}`} key={step.label}>
                  <span>
                    {step.done ? <CheckCircle2 size={16} /> : <Icon size={16} />}
                  </span>
                  <strong>{step.label}</strong>
                </div>
              );
            })}
          </div>
        </aside>

        <section className="mainPanel">
          <div className="summaryStrip">
            <div>
              <span>Kayıt</span>
              <strong>{result?.source.records_found ?? 0}</strong>
            </div>
            <div>
              <span>Tablo</span>
              <strong>{result?.source.tables_found ?? 0}</strong>
            </div>
            <div>
              <span>Güven</span>
              <strong>{Math.round((result?.source.confidence ?? 0) * 100)}%</strong>
            </div>
            <div>
              <span>Format</span>
              <strong>{result?.source.file_type?.toUpperCase() ?? "-"}</strong>
            </div>
          </div>

          <div className="contextBar">
            <div>
              <strong>{result?.source.filename ?? "Dosya bekleniyor"}</strong>
              <span>{result?.source.metadata.subject ?? "Beklemede"}</span>
            </div>
            <button className="copyButton" type="button" disabled={!result} onClick={copyJson}>
              <Clipboard size={16} />
              {copied ? "Kopyalandı" : "JSON Kopyala"}
            </button>
          </div>

          {(error || Boolean(result?.warnings.length)) && (
            <div className="notice">
              <AlertTriangle size={17} />
              <span>{error || result?.warnings.join(" · ")}</span>
            </div>
          )}

          <div className="tabs">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  className={activeTab === tab.id ? "active" : ""}
                  type="button"
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id)}
                >
                  <Icon size={16} />
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="contentGrid">
            {activeTab === "records" && (
              <>
                <div className="recordsSurface">
                  {result?.records.length ? (
                    <table>
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>Route</th>
                          <th>POL</th>
                          <th>POD</th>
                          <th>Carrier</th>
                          <th>Freight</th>
                          <th>Free</th>
                          <th>Güven</th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.records.map((record, index) => (
                          <tr
                            className={index === selectedIndex ? "selected" : ""}
                            key={`${record.pol}-${record.pod}-${index}`}
                            onClick={() => setSelectedIndex(index)}
                          >
                            <td>{index + 1}</td>
                            <td>
                              <span className="routeChip">{record.route || "-"}</span>
                            </td>
                            <td>{record.pol}</td>
                            <td>{record.pod}</td>
                            <td>{record.carrier}</td>
                            <td className="money">{record.ocean_freight.raw}</td>
                            <td>{record.free_time}</td>
                            <td className="score">{Math.round((record.confidence || 0) * 100)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <div className="emptyState">
                      <FileText size={34} />
                      <strong>Beklemede</strong>
                      <span>Kayıt yok</span>
                    </div>
                  )}
                </div>

                <aside className="detailPanel">
                  {selectedRecord ? (
                    <>
                      <div className="detailHeader">
                        <span>Seçili Kayıt</span>
                        <strong>{selectedIndex + 1}</strong>
                      </div>
                      <dl>
                        <div>
                          <dt>POL</dt>
                          <dd>{selectedRecord.pol}</dd>
                        </div>
                        <div>
                          <dt>POD</dt>
                          <dd>{selectedRecord.pod}</dd>
                        </div>
                        <div>
                          <dt>Carrier</dt>
                          <dd>{selectedRecord.carrier}</dd>
                        </div>
                        <div>
                          <dt>ETD / Validity</dt>
                          <dd>{selectedRecord.etd}</dd>
                        </div>
                        <div>
                          <dt>Space</dt>
                          <dd>{selectedRecord.space_situation}</dd>
                        </div>
                        <div>
                          <dt>Remarks</dt>
                          <dd>{selectedRecord.remarks.join("\n") || "-"}</dd>
                        </div>
                      </dl>
                    </>
                  ) : (
                    <div className="emptyState compact">
                      <Database size={28} />
                      <strong>Kayıt yok</strong>
                    </div>
                  )}
                </aside>
              </>
            )}

            {activeTab === "json" && (
              <pre className="jsonPane">{resultJson || "{\n  \"status\": \"waiting\"\n}"}</pre>
            )}

            {activeTab === "ai" && (
              <pre className="jsonPane">
                {aiJson || JSON.stringify({ status: result?.ai_error ?? "Gemini key girilmedi" }, null, 2)}
              </pre>
            )}
          </div>
        </section>
      </section>
    </main>
  );
}
