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
            <dt>原文全文索引</dt>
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
function SettingsForm({ initial }: { initial: SettingsData }) {
  const [form, setForm] = useState(initial),
    [secret, setSecret] = useState(""),
    [clear, setClear] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [note, setNote] = useState("");
  return (
    <form
      className="settings-block stack"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError("");
        setNote("");
        try {
          const next = await api<SettingsData>("/settings", "PUT", {
            base_url: form.base_url,
            model: form.model,
            api_key: secret || null,
            clear_key: clear,
            auto_extract: form.auto_extract,
          });
          setForm(next);
          setSecret("");
          setClear(false);
          setNote("设置已保存。");
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <h2>模型渠道</h2>
      <p>AI 构建、自由文本抽取和问答会将所需内容发往此接口。留空时可以检索原文、手动建模和登记事实。</p>
      <div className="pair">
        <label>
          接口根地址
          <input
            type="url"
            value={form.base_url}
            placeholder="http://host.docker.internal:11434/v1"
            onChange={(e) => setForm({ ...form, base_url: e.target.value })}
          />
        </label>
        <label>
          模型名称
          <input
            value={form.model}
            placeholder="服务端提供的模型标识"
            onChange={(e) => setForm({ ...form, model: e.target.value })}
          />
        </label>
      </div>
      <label>
        API Key
        <input
          autoComplete="new-password"
          type="password"
          value={secret}
          placeholder={form.has_key ? "已保存，留空以保留" : "本机免密模型可留空"}
          onChange={(e) => setSecret(e.target.value)}
        />
      </label>
      {form.has_key && (
        <label className="check">
          <input type="checkbox" checked={clear} onChange={(e) => setClear(e.target.checked)} />
          移除已保存的密钥
        </label>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={form.auto_extract}
          onChange={(e) => setForm({ ...form, auto_extract: e.target.checked })}
        />
        上传、换版或发布本体后，自动提取待核对事实
      </label>
      <small>启用自动抽取或切换模型渠道时，已有资料也会按当前本体处理。</small>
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
