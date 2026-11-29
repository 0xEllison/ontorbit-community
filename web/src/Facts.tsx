import { useState } from "react";
import { ArrowRight, FileText, ListChecks } from "lucide-react";
import { api, statusNames, useResource, type Fact, type Ref } from "./api";
import { Dialog, ErrorLine } from "./ui";

export function Facts({ read }: { read: (r: Ref) => void }) {
  const [filter, setFilter] = useState("candidate"),
    [tick, setTick] = useState(0),
    [review, setReview] = useState<Fact>();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const all = useResource<Fact[]>("/facts", tick, 3000);
  const preview = useResource<{ candidate: Fact; replaces: Fact[] }>(
    review ? "/facts/" + review.id + "/preview" : null,
    tick,
  );
  const visible = (all.data || []).filter((f) =>
    filter === "history" ? !["candidate", "accepted"].includes(f.status) : f.status === filter,
  );
  async function decide(action: string) {
    if (!review || !preview.data) return;
    setError("");
    setBusy(true);
    try {
      await api("/facts/" + review.id + "/decision", "POST", {
        action,
        expected_current_ids: preview.data.replaces.map((r) => r.id),
      });
      setReview(undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTick((t) => t + 1);
      setBusy(false);
    }
  }
  return (
    <>
      <header className="pagehead">
        <div>
          <h1>事实账本</h1>
          <p>核对候选的原文依据，决定哪些记录代表当前值。</p>
        </div>
      </header>
      <div className="tabs">
        {[
          ["candidate", "待核对"],
          ["accepted", "已采用"],
          ["history", "历史记录"],
        ].map(([key, name]) => (
          <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
            {name}
          </button>
        ))}
      </div>
      <ErrorLine text={all.error} />
      {!visible.length && all.data && (
        <div className="empty">
          <ListChecks size={29} />
          <p>这里暂无{filter === "history" ? "历史记录" : statusNames[filter] + "的事实"}。</p>
          {filter === "candidate" && <a href="#/library">打开资料并查看原文</a>}
        </div>
      )}
      {visible.map((f) => (
        <article className="fact-card" key={f.id}>
          <div className="row">
            <strong>{f.subject}</strong>
            <small>
              {f.type_name} · 本体 v{f.version}
            </small>
            <small>{statusNames[f.status]}</small>
          </div>
          <div className="fact-value">
            {f.field_name}
            <ArrowRight size={15} />
            <b>{String(f.value)}</b>
          </div>
          <blockquote>{f.quote}</blockquote>
          <div className="actions">
            <button onClick={() => read({ revision: f.revision_id, unit: f.unit_id })}>
              <FileText size={14} />
              {f.filename} · v{f.number} · {f.label}
            </button>
            {f.status === "candidate" && (
              <button
                className="primary"
                onClick={() => {
                  setReview(f);
                  setError("");
                }}
              >
                核对变更
              </button>
            )}
          </div>
        </article>
      ))}
      {review && (
        <Dialog title="核对事实变更" close={() => setReview(undefined)}>
          <h3>
            {review.subject} · {review.field_name}
          </h3>
          {preview.data?.replaces.map((old) => (
            <p key={old.id} className="prior">
              此前采用 <strong>{String(old.value)}</strong>
              <br />
              {old.filename} · {old.label}
              <br />
              {old.quote}
            </p>
          ))}
          <p>
            拟采用 <strong>{String(review.value)}</strong>
          </p>
          <blockquote>{review.quote}</blockquote>
          <p>
            {review.filename} · v{review.number} · {review.label}
          </p>
          <ErrorLine text={error || preview.error} />
          <div className="actions">
            <button disabled={busy || !preview.data} onClick={() => decide("reject")}>
              忽略候选
            </button>
            <button
              className="primary"
              disabled={busy || !preview.data}
              onClick={() => decide("accept")}
            >
              确认采用
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}
