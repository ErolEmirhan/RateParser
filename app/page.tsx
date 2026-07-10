"use client";

import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  Clipboard,
  Columns3,
  Database,
  Download,
  Eye,
  FileJson,
  FileSpreadsheet,
  FileText,
  Filter,
  Info,
  KeyRound,
  Loader2,
  Play,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Upload,
  UploadCloud,
  Workflow,
  X
} from "lucide-react";
import { ChangeEvent, DragEvent, useEffect, useMemo, useState } from "react";
import { parseClientFile, type ParseResult } from "./lib/client-parser";

const tabs = [
  { id: "preview", label: "Önizleme", icon: Workflow },
  { id: "records", label: "Kayıtlar", icon: Database },
  { id: "schema", label: "Şema", icon: SlidersHorizontal },
  { id: "json", label: "Ham JSON", icon: FileJson },
  { id: "ai", label: "AI İncelemesi", icon: Brain }
] as const;

type TabId = (typeof tabs)[number]["id"];

function formatBytes(bytes: number) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / Math.pow(1024, index)).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function formatDate(value?: string) {
  if (!value) return "-";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("tr-TR", { day: "2-digit", month: "2-digit", year: "numeric" });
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
  const [activeTab, setActiveTab] = useState<TabId>("preview");
  const [result, setResult] = useState<ParseResult | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [search, setSearch] = useState("");
  const [showSplash, setShowSplash] = useState(true);

  const records = result?.records ?? [];
  const selectedRecord = records[selectedIndex] ?? records[0] ?? null;
  const resultJson = useMemo(() => (result ? JSON.stringify(result, null, 2) : ""), [result]);
  const aiJson = useMemo(() => {
    if (!result?.ai_result) return "";
    return JSON.stringify(result.ai_result, null, 2);
  }, [result]);
  const filteredRecords = useMemo(() => {
    const query = search.trim().toLocaleLowerCase("tr-TR");
    if (!query) return records;
    return records.filter((record) =>
      [record.route, record.pol, record.pod, record.carrier, record.etd, record.ocean_freight.raw, record.free_time]
        .join(" ")
        .toLocaleLowerCase("tr-TR")
        .includes(query)
    );
  }, [records, search]);

  useEffect(() => {
    const timer = window.setTimeout(() => setShowSplash(false), 2000);
    return () => window.clearTimeout(timer);
  }, []);

  function selectFile(nextFile: File | null) {
    setFile(nextFile);
    setResult(null);
    setError("");
    setSelectedIndex(0);
    setCopied(false);
    setSearch("");
    setActiveTab("preview");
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
      const payload = await parseClientFile(file, geminiKey);
      setResult(payload);
      setSelectedIndex(0);
      setActiveTab("preview");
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

  const steps = [
    { label: "Dosya Yükle", help: "Dosyanızı yükleyin", done: Boolean(file) },
    { label: "Ayrıştır", help: result ? "Veriler ayrıştırıldı" : "Veriler ayrıştırılıyor", done: Boolean(result?.source.tables_found) },
    { label: "İncele", help: "Sonuçları kontrol edin", done: Boolean(result?.source.records_found) },
    { label: "Dışa Aktar", help: "İndirin veya dışa aktarın", done: Boolean(result) }
  ];

  const hasResult = Boolean(result);
  const completionText = hasResult ? "İşlem tamamlandı" : file ? "Dosya hazır" : "Dosya bekleniyor";

  return (
    <main className="workbench">
      {showSplash && (
        <div className="splashScreen" aria-label="Açılış ekranı">
          <div className="splashShell">
            <div className="splashMark">MSA</div>
            <div className="splashText">
              <span>Rate Parser Workbench</span>
              <strong>Mert Sıraç Akkuş</strong>
              <p>Akıllı veri ayrıştırma ve dönüştürme platformu</p>
            </div>
            <div className="splashProgress">
              <i />
            </div>
          </div>
        </div>
      )}
      <header className="topbar">
        <div className="brand">
          <div className="brandMark">MSA</div>
          <div>
            <h1>Mert Sıraç Akkuş</h1>
            <p>Rate Parser Workbench</p>
          </div>
        </div>

        <div className="topStatus">
          <span className="engineBadge">
            <span />
            Engine hazır
          </span>
          <button className="aiToggle" type="button" aria-label="AI durumu">
            <span>AI</span>
            <i className={geminiKey ? "on" : ""} />
          </button>
          <button className="iconButton" type="button" aria-label="Ayarlar">
            <Settings size={19} />
          </button>
          <button className="iconButton" type="button" aria-label="Tema">
            <Sun size={20} />
          </button>
        </div>
      </header>

      <section className="layout">
        <aside className="intakePanel">
          <div className="panelTitle">
            <FileText size={21} />
            <h2>Yeni İşlem</h2>
          </div>

          <label
            className={`dropzone ${isDragging ? "isDragging" : ""}`}
            onDragOver={handleDrag}
            onDragEnter={handleDrag}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <input type="file" onChange={handleFileChange} />
            <UploadCloud size={44} />
            <strong>{file ? file.name : "Dosyayı buraya sürükleyin"}</strong>
            <span>{file ? `${formatBytes(file.size)} · ${file.type || "Bilinmeyen tür"}` : "veya bilgisayarınızdan seçin"}</span>
            <small>EML, HTML, CSV, TSV, TXT</small>
          </label>

          <label className="selectButton">
            <input type="file" onChange={handleFileChange} />
            <Upload size={18} />
            Dosya seç
          </label>

          <div className="optionsCard">
            <button className="optionHeader" type="button">
              <span>Gelişmiş seçenekler</span>
              <ChevronDown size={17} />
            </button>
            <div className="fieldGroup">
              <label htmlFor="gemini">
                Gemini API Key
                <Info size={15} />
              </label>
              <div className="secretInput">
                <input
                  id="gemini"
                  type="password"
                  value={geminiKey}
                  onChange={(event) => setGeminiKey(event.target.value)}
                  placeholder="Opsiyonel"
                />
                <Eye size={17} />
              </div>
            </div>
            <button className="optionRow" type="button">
              <span>AI seçenekleri</span>
              <ChevronDown size={17} />
            </button>
          </div>

          <button className="processButton" type="button" onClick={parseFile} disabled={isParsing || !file}>
            {isParsing ? <Loader2 className="spin" size={18} /> : <Play size={18} />}
            Dosyayı İşle
          </button>

          <div className="privacyNote">
            <ShieldCheck size={20} />
            <p>
              Dosyalarınız güvenli şekilde işlenir.
              <span>Hiçbir veri kalıcı olarak saklanmaz.</span>
            </p>
          </div>
        </aside>

        <section className="workspace">
          <div className="stepperCard">
            {steps.map((step, index) => (
              <div className={`stepItem ${step.done ? "done" : ""} ${index === 0 && !result ? "active" : ""}`} key={step.label}>
                <div className="stepCircle">{index + 1}</div>
                <div>
                  <strong>{step.label}</strong>
                  <span>{step.help}</span>
                </div>
              </div>
            ))}
          </div>

          <div className="resultCard">
            <div className="fileHeader">
              <div className="fileIdentity">
                <div className="fileIcon">
                  <FileSpreadsheet size={28} />
                </div>
                <div>
                  <div className="fileNameRow">
                    <h2>{result?.source.filename ?? file?.name ?? "Dosya bekleniyor"}</h2>
                    <span>{result?.source.file_type?.toUpperCase() ?? file?.name.split(".").pop()?.toUpperCase() ?? "FORMAT"}</span>
                  </div>
                  <p>
                    {file ? formatBytes(file.size) : "-"} · {formatDate(result?.source.metadata.date)} ·
                    <CheckCircle2 size={15} /> {completionText}
                  </p>
                </div>
              </div>

              <div className="fileActions">
                <button className="outlineButton" type="button" onClick={parseFile} disabled={!file || isParsing}>
                  <RefreshCw size={18} />
                  Yeniden İşle
                </button>
                <button className="outlineButton" type="button" disabled={!result} onClick={copyJson}>
                  <Clipboard size={18} />
                  {copied ? "Kopyalandı" : "JSON Kopyala"}
                </button>
                <button className="exportButton" type="button" disabled={!result} onClick={() => result && exportJson("parsed-output.json", result)}>
                  <Download size={18} />
                  Dışa Aktar
                  <ChevronDown size={17} />
                </button>
              </div>
            </div>

            <div className="metricGrid">
              <Metric icon={<CheckCircle2 size={24} />} label="Kayıt" value={result?.source.records_found ?? 0} help="Toplam kayıt sayısı" tone="green" />
              <Metric icon={<Database size={24} />} label="Tablo" value={result?.source.tables_found ?? 0} help="Ayrıştırılan tablo sayısı" tone="blue" />
              <Metric icon={<SlidersHorizontal size={24} />} label="Güven Skoru" value={`%${Math.round((result?.source.confidence ?? 0) * 100)}`} help="Ortalama güven oranı" tone="purple" />
              <Metric icon={<FileJson size={24} />} label="Format" value={result?.source.file_type?.toUpperCase() ?? "-"} help="Çıktı dosya formatı" tone="cyan" />
            </div>

            <div className="tabs">
              {tabs.map((tab) => {
                const Icon = tab.icon;
                return (
                  <button className={activeTab === tab.id ? "active" : ""} type="button" key={tab.id} onClick={() => setActiveTab(tab.id)}>
                    <Icon size={17} />
                    {tab.label}
                    {tab.id === "ai" && <em>Beta</em>}
                    {tab.id === "records" && result?.source.records_found ? <span>({result.source.records_found})</span> : null}
                  </button>
                );
              })}
            </div>

            {(error || Boolean(result?.warnings.length)) && (
              <div className="notice">
                <AlertTriangle size={18} />
                <span>{error || result?.warnings.join(" · ")}</span>
              </div>
            )}

            {(activeTab === "preview" || activeTab === "records") && (
              <div className="tableStage">
                <div className="tableArea">
                  <div className="tableToolbar">
                    <div className="searchBox">
                      <Search size={18} />
                      <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Kayıtlarda ara..." />
                    </div>
                    <button className="outlineButton compact" type="button">
                      <Filter size={17} />
                      Filtrele
                      <ChevronDown size={15} />
                    </button>
                    <button className="outlineButton compact" type="button">
                      <Columns3 size={17} />
                      Sütunlar
                    </button>
                    <span className="recordCount">{filteredRecords.length} kayıt</span>
                  </div>

                  <div className="recordsSurface">
                    {filteredRecords.length ? (
                      <table>
                        <thead>
                          <tr>
                            <th>ID</th>
                            <th>Route</th>
                            <th>POL</th>
                            <th>POD</th>
                            <th>Carrier</th>
                            <th>Freight</th>
                            <th>Güven</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredRecords.map((record, index) => {
                            const realIndex = records.indexOf(record);
                            return (
                              <tr className={realIndex === selectedIndex ? "selected" : ""} key={`${record.pol}-${record.pod}-${index}`} onClick={() => setSelectedIndex(realIndex)}>
                                <td>{realIndex + 1}</td>
                                <td>{record.route || "-"}</td>
                                <td>{record.pol}</td>
                                <td>{record.pod}</td>
                                <td>{record.carrier}</td>
                                <td className="money">{record.ocean_freight.raw}</td>
                                <td>
                                  <span className={record.confidence >= 0.9 ? "quality high" : "quality mid"}>
                                    {record.confidence >= 0.9 ? "Yüksek" : "Orta"}
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    ) : (
                      <div className="emptyState">
                        <FileText size={36} />
                        <strong>Henüz kayıt yok</strong>
                        <span>Dosya işlendiğinde kayıtlar burada görüntülenir.</span>
                      </div>
                    )}
                  </div>

                  <div className="paginationBar">
                    <div>
                      <button type="button" disabled>
                        ‹
                      </button>
                      <button className="active" type="button">
                        1
                      </button>
                      <button type="button" disabled>
                        2
                      </button>
                      <button type="button" disabled>
                        3
                      </button>
                    </div>
                    <button className="outlineButton compact" type="button">
                      20 / sayfa
                      <ChevronDown size={15} />
                    </button>
                  </div>
                </div>

                <DetailPanel record={selectedRecord} index={selectedIndex} />
              </div>
            )}

            {activeTab === "schema" && <pre className="jsonPane">{result ? JSON.stringify(result.tables, null, 2) : "{\n  \"status\": \"waiting\"\n}"}</pre>}
            {activeTab === "json" && <pre className="jsonPane">{resultJson || "{\n  \"status\": \"waiting\"\n}"}</pre>}
            {activeTab === "ai" && (
              <pre className="jsonPane">{aiJson || JSON.stringify({ status: result?.ai_error ?? "Gemini backend bağlanmadı" }, null, 2)}</pre>
            )}
          </div>
        </section>
      </section>
    </main>
  );
}

function Metric({
  icon,
  label,
  value,
  help,
  tone
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
  help: string;
  tone: "green" | "blue" | "purple" | "cyan";
}) {
  return (
    <div className="metricCard">
      <div className={`metricIcon ${tone}`}>{icon}</div>
      <div>
        <strong>{value}</strong>
        <span>{label}</span>
        <p>{help}</p>
      </div>
    </div>
  );
}

function DetailPanel({ record, index }: { record: ParseResult["records"][number] | null; index: number }) {
  if (!record) {
    return (
      <aside className="detailPanel">
        <div className="detailHeader">
          <strong>Kayıt Detayı</strong>
          <X size={18} />
        </div>
        <div className="emptyDetail">Kayıt seçilmedi</div>
      </aside>
    );
  }

  const confidence = Math.round((record.confidence || 0) * 100);

  return (
    <aside className="detailPanel">
      <div className="detailHeader">
        <strong>Kayıt Detayı</strong>
        <X size={18} />
      </div>
      <dl>
        <div>
          <dt>ID</dt>
          <dd>{index + 1}</dd>
        </div>
        <div>
          <dt>Route</dt>
          <dd>{record.route || "-"}</dd>
        </div>
        <div>
          <dt>POL</dt>
          <dd>{record.pol || "-"}</dd>
        </div>
        <div>
          <dt>POD</dt>
          <dd>{record.pod || "-"}</dd>
        </div>
        <div>
          <dt>Carrier</dt>
          <dd>{record.carrier || "-"}</dd>
        </div>
        <div>
          <dt>Freight</dt>
          <dd>{record.ocean_freight.raw || "-"}</dd>
        </div>
        <div>
          <dt>Güven Skoru</dt>
          <dd className="confidenceLine">
            <span>
              <i style={{ width: `${confidence}%` }} />
            </span>
            %{confidence}
          </dd>
        </div>
        <div>
          <dt>Notlar</dt>
          <dd>{record.remarks.join("\n") || "-"}</dd>
        </div>
      </dl>
    </aside>
  );
}
