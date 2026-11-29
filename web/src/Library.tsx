import { useRef, useState } from "react";
import { Archive, BookOpen, FileText, History, RefreshCw, Search, Upload } from "lucide-react";
import { api, statusNames, useResource, type Doc, type Ref, type Source } from "./api";
import { Dialog, ErrorLine, Size } from "./ui";

export function Library({ read }: { read: (ref: Ref) => void }) {
  const [tick, setTick] = useState(0),
    [query, setQuery] = useState(""),
    [submitted, setSubmitted] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [archive, setArchive] = useState<Doc | null>(null);
  const docs = useResource<Doc[]>("/documents", tick, 2500);
  const results = useResource<Source[]>(
    submitted ? "/search?q=" + encodeURIComponent(submitted) : null,
    tick,
  );
  const picker = useRef<HTMLInputElement>(null),
    replacing = useRef<string | null>(null);
  function choose(id: string | null) {
    replacing.current = id;
    if (picker.current) {
      picker.current.multiple = !id;
      picker.current.click();
    }
  }
  async function upload(list: FileList | null) {
    if (!list?.length) return;
    const target = replacing.current,
      files = Array.from(list),
      errors = [];
    setBusy(true);
    setError("");
    for (const file of files) {
      const body = new FormData();
      body.append("file", file);
      try {
        await api(target ? "/documents/" + target + "/versions" : "/documents", "POST", body);
      } catch (e) {
        errors.push(file.name + " · " + (e as Error).message);
      }
    }
    if (picker.current) picker.current.value = "";
    setBusy(false);
    setTick((x) => x + 1);
    setError(errors.join("\n"));
  }
  return (
    <>
      <header className="pagehead">
        <div>
          <h1>知识库</h1>
          <p>保存资料，按原文核对每一次引用。</p>
        </div>
        <button className="primary" disabled={busy} onClick={() => choose(null)}>
          <Upload size={16} />
          {busy ? "正在上传…" : "上传资料"}
        </button>
      </header>
      <input
        hidden
        ref={picker}
        type="file"
        accept=".md,.txt,.docx,.pdf,.png,.jpg,.jpeg"
        onChange={(e) => void upload(e.target.files)}
      />
      <form
        className="searchbar"
        onSubmit={(e) => {
          e.preventDefault();
          setSubmitted(query.trim());
        }}
      >
        <Search size={19} />
        <input
          aria-label="检索原文"
          placeholder="检索文件名、章节或正文"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            if (!e.target.value) setSubmitted("");
          }}
        />
        <button>检索原文</button>
      </form>
      <ErrorLine text={error || docs.error || results.error} />
      {submitted ? (
        <section>
          <div className="sectionhead">
            <h2>原文检索结果</h2>
            <button
              onClick={() => {
                setQuery("");
                setSubmitted("");
              }}
            >
              返回全部资料
            </button>
          </div>
          {results.data?.length === 0 && (
            <p className="empty">没有找到匹配的原文。可以试试资料里出现过的词。</p>
          )}
          {results.data?.map((s) => (
            <button
              className="excerpt"
              key={s.id}
              onClick={() => read({ revision: s.revision_id, unit: s.id })}
            >
              <strong>
                {s.filename}{" "}
                <small>
                  v{s.number} · {s.label}
                </small>
              </strong>
              <span>{(s.excerpt || s.body).slice(0, 420)}</span>
            </button>
          ))}
        </section>
      ) : (
        <section>
          <div className="sectionhead">
            <h2>全部资料 {docs.data && <small>{docs.data.length}</small>}</h2>
            <small>PDF / DOCX / MD / TXT / PNG / JPEG · 每份最多 24 MiB</small>
          </div>
          {docs.data?.length === 0 && (
            <div className="empty library-empty">
              <BookOpen size={38} strokeWidth={1.3} />
              <h3>从一份资料开始</h3>
              <p>上传后即可检索正文、打开引用和核对候选事实。</p>
              <button onClick={() => choose(null)}>选择第一份文件</button>
            </div>
          )}
          {docs.data?.map((d) => (
            <article key={d.id} className="file-row">
              <FileText className="file-icon" size={22} />
              <div className="grow">
                <button className="text-title" onClick={() => read({ revision: d.active || d.latest })}>
                  {d.name}
                </button>
                <small>
                  {d.active_number && d.active_number !== d.number
                    ? "当前 v" + d.active_number + " · 新版 "
                    : ""}
                  v{d.number} · <Size value={d.size} /> · {d.passages} 处可读原文 · {statusNames[d.status]}
                </small>
                {d.processing.vectors !== undefined && (
                  <small>
                    OCR {d.processing.ocr_pages || 0} 页/图 · {d.processing.vectors} 个向量 · {d.fact_count}{" "}
                    条候选或已采用事实
                  </small>
                )}
                {d.status !== "done" && (
                  <small className={d.status === "failed" ? "error" : ""}>
                    {d.detail} <a href="#/settings">查看任务</a>
                  </small>
                )}
              </div>
              <div className="actions">
                {d.active && <a href={"#/ontology?document=" + encodeURIComponent(d.id)}>从资料构建本体</a>}
                <button
                  title="上传新版本"
                  aria-label={"为" + d.name + "上传新版本"}
                  disabled={busy}
                  onClick={() => choose(d.id)}
                >
                  <History size={16} />
                  换版
                </button>
                <button
                  className="icon"
                  title="重建最新版本索引"
                  aria-label={"重建" + d.name + "的索引"}
                  disabled={d.status === "running" || d.status === "queued"}
                  onClick={async () => {
                    try {
                      await api("/documents/" + d.id + "/reindex", "POST");
                      setTick((t) => t + 1);
                      setError("");
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  }}
                >
                  <RefreshCw size={15} />
                </button>
                <button
                  className="icon"
                  title="归档"
                  aria-label={"归档" + d.name}
                  onClick={() => setArchive(d)}
                >
                  <Archive size={16} />
                </button>
              </div>
            </article>
          ))}
        </section>
      )}
      {archive && (
        <Dialog title="归档资料" close={() => setArchive(null)}>
          <p>归档《{archive.name}》会将它移出当前检索，并撤下由该版本支持的当前事实。历史引用仍可打开。</p>
          <div className="actions">
            <button onClick={() => setArchive(null)}>取消</button>
            <button
              className="primary"
              onClick={async () => {
                try {
                  await api("/documents/" + archive.id, "DELETE");
                  setArchive(null);
                  setTick((x) => x + 1);
                } catch (e) {
                  setError((e as Error).message);
                  setArchive(null);
                }
              }}
            >
              归档资料
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}
