import { useState } from "react";
import { Check, RefreshCw } from "lucide-react";
import { api, jobNames, statusNames, useResource, type SettingsData, type Job } from "./api";
import { ErrorLine } from "./ui";

export function Settings() {
  const settings = useResource<SettingsData>("/settings");
  const [tick, setTick] = useState(0),
    [error, setError] = useState("");
  const jobs = useResource<Job[]>("/jobs", tick, 2800);
  const storage = useResource<{ bucket: string }>("/health", tick);
  return (
    <>
      <header className="pagehead">
        <div>
          <h1>设置</h1>
          <p>配置个人模型渠道，查看资料处理进度。</p>
        </div>
      </header>
      <ErrorLine text={settings.error || jobs.error || error} />
      {settings.data && <SettingsForm initial={settings.data} />}
      <section className="settings-block">
        <h2>数据存储</h2>
        <ErrorLine text={storage.error} />
        {storage.data && (
          <dl className="storage-info">
            <dt>原件与 PageIndex 目录</dt>
            <dd>S3 · {storage.data.bucket}</dd>
            <dt>已采用事实与关系路径</dt>
            <dd>Neo4j</dd>
            <dt>版本、审核记录与会话</dt>
            <dd>PostgreSQL</dd>
            <dt>原文全文与向量索引</dt>
            <dd>OpenSearch</dd>
          </dl>
        )}
      </section>
      <section className="settings-block">
        <div className="sectionhead">
          <h2>处理记录</h2>
          <button onClick={() => setTick((t) => t + 1)}>
            <RefreshCw size={14} />
            刷新
          </button>
        </div>
        {!jobs.data?.length && <p className="empty">上传资料后可在这里查看处理结果。</p>}
        {jobs.data?.map((j) => (
          <article className="job" key={j.id}>
            <div className="grow">
              <strong>{j.filename}</strong>
              <small>
                {jobNames[j.kind]} · 资料 v{j.number}
                {j.version ? " · 本体 v" + j.version : ""}
              </small>
              {j.detail && <small>{j.detail}</small>}
            </div>
            <span>{statusNames[j.status]}</span>
            {j.status === "failed" && (
              <button
                onClick={async () => {
                  try {
                    await api("/jobs/" + j.id + "/retry", "POST");
                    setTick((t) => t + 1);
                    setError("");
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                重试
              </button>
            )}
          </article>
        ))}
      </section>
    </>
  );
}
const stages: Record<string, string> = {
  rerank: "检索结果重排（可选）",
  query_planner: "问答检索规划",
  answer: "回答生成",
  pageindex_index: "PageIndex 目录构建",
  pageindex_read: "PageIndex 深读",
  ontology_discovery: "本体构建",
  ontology_fact_extraction: "事实抽取",
};
const blank = { base_url: "", model: "", has_key: false };
function SettingsForm({ initial }: { initial: SettingsData }) {
  const [form, set] = useState(initial);
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [clears, setClears] = useState<Record<string, boolean>>({});
  const [stage, setStage] = useState("query_planner");
  const [probes, setProbes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [note, setNote] = useState("");
  const credentials = (id: string) => ({ api_key: secrets[id] || null, clear_key: !!clears[id] });
  const keyField = (id: string, present: boolean) => (
    <div>
      <label>
        API Key
        <input
          type="password"
          autoComplete="new-password"
          value={secrets[id] || ""}
          placeholder={present ? "已保存，留空保留" : "服务免密时可留空"}
          onChange={(e) => setSecrets({ ...secrets, [id]: e.target.value })}
        />
      </label>
      {present && (
        <label className="check">
          <input
            type="checkbox"
            checked={!!clears[id]}
            onChange={(e) => setClears({ ...clears, [id]: e.target.checked })}
          />
          移除密钥
        </label>
      )}
    </div>
  );
  const test = (id: string) => (
    <div className="actions">
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          setNote("");
          try {
            const result = await api<{ detail: string }>("/settings/test/" + id, "POST");
            setProbes((p) => ({ ...p, [id]: result.detail }));
          } catch (e) {
            setProbes((p) => ({ ...p, [id]: (e as Error).message }));
          } finally {
            setBusy(false);
          }
        }}
      >
        测试已保存的{id === "ocr" ? " OCR 服务" : id === "embedding" ? "嵌入模型" : "对话模型"}
      </button>
      <small role="status">{probes[id]}</small>
    </div>
  );
  function fields(id: string, c: typeof blank, update: (v: typeof blank) => void) {
    return (
      <>
        <div className="pair">
          <label>
            接口根地址
            <input
              type="url"
              value={c.base_url}
              placeholder={id === "chat" ? "https://…/v1" : "留空使用默认对话渠道"}
              onChange={(e) => update({ ...c, base_url: e.target.value })}
            />
          </label>
          <label>
            模型名称
            <input
              value={c.model}
              placeholder={id === "embedding" ? "嵌入服务的模型标识" : "服务端提供的模型标识"}
              onChange={(e) => update({ ...c, model: e.target.value })}
            />
          </label>
        </div>
        {keyField(id, c.has_key)}
      </>
    );
  }
  const selected = form.routes[stage] || blank;
  return (
    <form
      className="settings-block stack"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError("");
        setNote("");
        const channel = (id: string, v: typeof blank) => ({
          base_url: v.base_url,
          model: v.model,
          ...credentials(id),
        });
        try {
          const result = await api<SettingsData>("/settings", "PUT", {
            ...channel("chat", form),
            auto_extract: form.auto_extract,
            maintenance: form.maintenance,
            embedding: { ...channel("embedding", form.embedding), dimensions: form.embedding.dimensions },
            ocr: { protocol: form.ocr.protocol, base_url: form.ocr.base_url, ...credentials("ocr") },
            routes: Object.fromEntries(Object.entries(form.routes).map(([id, v]) => [id, channel(id, v)])),
          });
          set(result);
          setProbes({});
          setSecrets({});
          setClears({});
          setNote("设置已保存，受影响的资料会重新处理。");
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <h2>对话模型</h2>
      <p>本体构建、目录、问答规划与事实抽取共用此渠道。原文及事实将按需发送至所选服务。</p>
      {fields("chat", form, (v) => set({ ...form, ...v }))}
      {test("chat")}
      <h2>嵌入模型</h2>
      <p>为文档和查询生成向量，与 OpenSearch 全文结果合并检索。可单独设置服务地址。</p>
      {fields("embedding", form.embedding, (v) => set({ ...form, embedding: { ...form.embedding, ...v } }))}
      <label>
        向量维数
        <input
          type="number"
          min={1}
          max={16000}
          placeholder="留空使用模型默认维数"
          value={form.embedding.dimensions ?? ""}
          onChange={(e) =>
            set({
              ...form,
              embedding: { ...form.embedding, dimensions: e.target.value ? Number(e.target.value) : null },
            })
          }
        />
      </label>
      {test("embedding")}
      <h2>OCR 服务</h2>
      <label>
        识别方式
        <select
          value={form.ocr.protocol}
          onChange={(e) => set({ ...form, ocr: { ...form.ocr, protocol: e.target.value } })}
        >
          <option value="bundled">内置 Tesseract（简体中文和英文）</option>
          <option value="tianshu-v2">Tianshu / MinerU v2</option>
        </select>
      </label>
      {form.ocr.protocol === "tianshu-v2" && (
        <>
          <label>
            OCR 接口根地址
            <input
              type="url"
              required
              value={form.ocr.base_url}
              onChange={(e) => set({ ...form, ocr: { ...form.ocr, base_url: e.target.value } })}
            />
          </label>
          {keyField("ocr", form.ocr.has_key)}
        </>
      )}
      {test("ocr")}
      <details>
        <summary>按处理环节指定模型</summary>
        <label>
          处理环节
          <select value={stage} onChange={(e) => setStage(e.target.value)}>
            {Object.entries(stages).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {fields(stage, selected, (v) => set({ ...form, routes: { ...form.routes, [stage]: v } }))}
        <small>
          {stage === "rerank" ? "留空使用全文与向量的合并排名。" : "模型名称留空时使用默认对话模型。"}
        </small>
      </details>
      <h2>事实维护</h2>
      <label className="check">
        <input
          type="checkbox"
          checked={form.auto_extract}
          onChange={(e) => set({ ...form, auto_extract: e.target.checked })}
        />
        上传资料或发布本体后自动抽取候选
      </label>
      {(
        [
          ["auto_on_reversion", "资料换版后重新抽取"],
          ["event_cascade_enabled", "允许业务事件触发维护"],
          ["auto_fill_gaps", "允许从知识库补查缺失字段"],
          ["schedule_enabled", "定时检查日期和缺失字段"],
        ] as const
      ).map(([k, label]) => (
        <label key={k} className="check">
          <input
            type="checkbox"
            checked={form.maintenance[k]}
            onChange={(e) => set({ ...form, maintenance: { ...form.maintenance, [k]: e.target.checked } })}
          />
          {label}
        </label>
      ))}
      {form.maintenance.schedule_enabled && (
        <label>
          巡检间隔（秒）
          <input
            type="number"
            min={30}
            max={86400}
            value={form.maintenance.schedule_interval_seconds}
            onChange={(e) =>
              set({
                ...form,
                maintenance: { ...form.maintenance, schedule_interval_seconds: Number(e.target.value) },
              })
            }
          />
        </label>
      )}
      <ErrorLine text={error} />
      <div className="actions">
        <button disabled={busy} className="primary">
          <Check size={15} />
          保存设置
        </button>
        <small role="status">{note}</small>
      </div>
    </form>
  );
}
