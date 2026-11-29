import { useEffect, useRef, useState } from "react";
import { ArrowUp, BookOpen, FileText, History, Plus } from "lucide-react";
import { api, useResource, type Answer, type Ref, type SettingsData, type Turn } from "./api";
import { Dialog, ErrorLine } from "./ui";

function Reply({ answer, read }: { answer: Answer; read: (r: Ref) => void }) {
  return (
    <div className="reply">
      <small>
        {
          (
            {
              maintenance: "维护陈述已提交",
              model: "模型回答",
              ledger: "已采用事实",
              graph: "知识图谱 · 关系路径",
              evidence: "检索摘录",
              insufficient: "证据不足",
            } as Record<string, string>
          )[answer.mode]
        }
      </small>
      {!!answer.steps?.length && (
        <details>
          <summary>查看处理过程</summary>
          {answer.steps.map((s, i) => (
            <small key={i}>
              {
                (
                  {
                    query_planner: "问题规划",
                    search_files: "原文检索",
                    lookup_records: "事实账本",
                    query_graph: "图谱查询",
                    read_chapters: "PageIndex 深读",
                    answer: "回答生成",
                    propose_facts: "提交事实候选",
                  } as Record<string, string>
                )[s.tool]
              }
              {s.model ? " · " + s.model : " · " + s.count + " 项"}
            </small>
          ))}
        </details>
      )}
      {answer.mode === "maintenance" && <a href="#/facts">打开事实账本</a>}
      <div className="answer-text">{answer.text}</div>
      {answer.citations.length > 0 && (
        <div className="citations">
          {answer.citations.map((c) => (
            <button key={c.key} onClick={() => read({ revision: c.revision_id, unit: c.unit_id })}>
              <FileText size={13} />
              <b>{c.key}</b>
              {c.filename} · v{c.number} · {c.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
export function Ask({ read }: { read: (r: Ref) => void }) {
  const [id, setId] = useState(""),
    [question, setQuestion] = useState(""),
    [tick, setTick] = useState(0),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const chats = useResource<{ id: string; title: string }[]>("/conversations", tick);
  const turns = useResource<Turn[]>(id ? "/conversations/" + id : null, tick);
  const [pending, setPending] = useState("");
  const [deep, setDeep] = useState(false);
  const [maintain, setMaintain] = useState(false);
  const settings = useResource<SettingsData>("/settings");
  const [historyOpen, setHistoryOpen] = useState(false),
    [graphPaths, setGraphPaths] = useState(false);
  const transcript = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = transcript.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [id, turns.data?.length, busy]);
  return (
    <div className="ask-desk">
      <header className="ask-header">
        <div>
          <h1>智能问答</h1>
        </div>
        <div className="actions">
          <button disabled={busy} onClick={() => setHistoryOpen(true)}>
            <History size={16} />
            会话记录
          </button>
          <button
            disabled={busy}
            onClick={() => {
              setId("");
              setQuestion("");
              setError("");
            }}
          >
            <Plus size={16} />
            新会话
          </button>
        </div>
      </header>
      {historyOpen && (
        <Dialog title="会话记录" close={() => setHistoryOpen(false)}>
          <div className="chat-list">
            {!chats.data?.length && <small>尚无会话</small>}
            {chats.data?.map((c) => (
              <button
                key={c.id}
                className={c.id === id ? "selected" : ""}
                disabled={busy}
                onClick={() => {
                  setId(c.id);
                  setHistoryOpen(false);
                  setError("");
                }}
              >
                {c.title}
              </button>
            ))}
          </div>
        </Dialog>
      )}
      <section className="conversation">
        <div className="transcript" ref={transcript}>
          <div className="thread-body">
            {!id && !busy && (
              <div className="empty">
                <BookOpen size={32} />
                <h3>你想从资料里了解什么？</h3>
                <p>例如，星桥项目的交付日期有什么变化？</p>
              </div>
            )}
            {turns.data?.map((t, i) => (
              <article key={i}>
                <h3 className="question">{t.question}</h3>
                <Reply answer={t.answer} read={read} />
              </article>
            ))}
            {busy && (
              <article aria-live="polite">
                <h3 className="question">{pending}</h3>
                <small>正在核对知识库…</small>
              </article>
            )}
          </div>
        </div>
        <div className="composer-dock">
          <ErrorLine text={error || chats.error || turns.error} />
          <form
            className="composer"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!question.trim() || busy) return;
              setBusy(true);
              setPending(question.trim());
              setError("");
              try {
                const next = await api<{ conversation_id: string }>("/ask", "POST", {
                  question: question.trim(),
                  conversation_id: id || null,
                  deep: deep && !graphPaths,
                  graph_paths: graphPaths,
                  maintain,
                });
                setId(next.conversation_id);
                setTick((t) => t + 1);
                setQuestion("");
              } catch (e) {
                setError((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <textarea
              aria-label="问题"
              required
              maxLength={1000}
              placeholder="向知识库提问…"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) e.currentTarget.form?.requestSubmit();
              }}
            />
            <div className="composer-bar">
              <label className="query-mode">
                检索方式
                <select
                  value={maintain ? "maintain" : graphPaths ? "graph" : "all"}
                  onChange={(e) => {
                    setGraphPaths(e.target.value === "graph");
                    setMaintain(e.target.value === "maintain");
                  }}
                >
                  <option value="all">综合问答</option>
                  <option value="graph">图谱路径</option>
                  <option value="maintain">记录陈述并提取事实</option>
                </select>
              </label>
              {!graphPaths && !maintain && settings.data?.model && (
                <label className="check">
                  <input type="checkbox" checked={deep} onChange={(e) => setDeep(e.target.checked)} />
                  同时沿原文目录深读
                </label>
              )}
              <button className="primary" disabled={busy || !question.trim()}>
                <ArrowUp size={16} />
                提问
              </button>
            </div>
          </form>
        </div>
      </section>
    </div>
  );
}
