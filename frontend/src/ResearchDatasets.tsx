import { useEffect, useState } from "react";
import { api, ApiError, Item } from "./api";

async function encodePdf(file: File): Promise<string> {
  if (file.size > 12_000_000) throw Error("公告 PDF 超过 12 MB");
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(Error("无法读取 PDF"));
    reader.readAsDataURL(file);
  });
}
export function ResearchDatasets({
  value,
  onChange,
  own,
  setOwn,
}: {
  value: string;
  own: boolean;
  setOwn: (value: boolean) => void;
  onChange: (id: string) => void;
}) {
  const [items, setItems] = useState<Item[]>([]),
    [manifest, setManifest] = useState<File>(),
    [document, setDocument] = useState<File>();
  const [issues, setIssues] = useState<{ field: string; reason: string }[]>([]);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/finance/quant/datasets")
      .then(setItems)
      .catch((e) => setError(e.message));
  }, []);
  async function upload() {
    if (!manifest || !document) return;
    setBusy(true);
    setError("");
    setIssues([]);
    try {
      if (manifest.size > 20_000_000) throw Error("研究数据文件超过 20 MB");
      let bundle;
      try {
        bundle = JSON.parse(await manifest.text());
      } catch {
        throw new ApiError("JSON 文件格式不正确", [
          { field: "bundle", reason: "请检查 JSON 文件格式" },
        ]);
      }
      const saved = await api("/finance/quant/datasets", {
        bundle,
        document_base64: await encodePdf(document),
      });
      setItems(await api("/finance/quant/datasets"));
      onChange(saved.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "数据包导入失败");
      if (e instanceof ApiError && Array.isArray(e.detail)) setIssues(e.detail);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section
      className="datasets"
      onDragOver={(e) => {
        if (own) e.preventDefault();
      }}
      onDrop={(e) => {
        if (!own) return;
        e.preventDefault();
        for (const file of Array.from(e.dataTransfer.files)) {
          if (file.name.toLowerCase().endsWith(".json")) setManifest(file);
          if (file.name.toLowerCase().endsWith(".pdf")) setDocument(file);
        }
      }}
    >
      <h3>研究数据</h3>
      <div className="toolbar">
        <button
          aria-pressed={!own}
          onClick={() => {
            setOwn(false);
            onChange("");
          }}
        >
          内置示例包（平安银行年报）
        </button>
        <button aria-pressed={own} onClick={() => setOwn(true)}>
          导入自有数据包
        </button>
      </div>
      {own && (
        <>
          <label>
            冻结数据包
            <select value={value} onChange={(e) => onChange(e.target.value)}>
              <option value="">选择已导入的数据包</option>
              {items.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title}
                </option>
              ))}
            </select>
          </label>
          <a href="/api/v1/finance/quant/template" download="研究数据模板.json">
            下载带有完整示例的 JSON 模板
          </a>
          <label>
            行情、公告字段与图谱关系（JSON）
            <input
              type="file"
              aria-invalid={issues.some((i) => i.field !== "announcement_pdf")}
              accept=".json"
              onChange={(e) => setManifest(e.target.files?.[0])}
            />
          </label>
          <label>
            公告原文（PDF）
            <input
              type="file"
              aria-invalid={issues.some((i) => i.field === "announcement_pdf")}
              accept=".pdf"
              onChange={(e) => setDocument(e.target.files?.[0])}
            />
          </label>
          <p>
            可拖入 JSON 与 PDF。{manifest?.name} {document?.name}
          </p>
          <button disabled={!document || !manifest || busy} onClick={upload}>
            校验并导入
          </button>
        </>
      )}
      <p>仅支持具有可比前后期营业收入的披露。</p>
      {error && (
        <div role="alert">
          {error}
          {issues.map((i, k) => (
            <p key={k}>
              {i.field} — {i.reason}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
