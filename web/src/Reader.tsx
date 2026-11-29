import { useEffect, useState } from "react";
import { Download, ChevronLeft, ChevronRight } from "lucide-react";
import { api, useResource, type Ref, type Source } from "./api";
import { Dialog, ErrorLine } from "./ui";

type Tree = { title: string; page_index: number; nodes?: Tree[] };
type Detail = {
  id: string;
  filename: string;
  number: number;
  current: boolean;
  document_id: string;
  tree: Tree[];
  units: { id: string; page: number; label: string }[];
};
function Contents({ tree, jump }: { tree: Tree[]; jump: (page: number) => void }) {
  return (
    <ul className="contents">
      {tree.map((node, i) => (
        <li key={i}>
          <button onClick={() => jump(node.page_index)}>{node.title}</button>
          {!!node.nodes?.length && <Contents tree={node.nodes} jump={jump} />}
        </li>
      ))}
    </ul>
  );
}
export function Reader({ item, close }: { item: Ref; close: () => void }) {
  const [rev, setRev] = useState(item.revision);
  const [unit, setUnit] = useState(item.unit || "");
  const { data, error } = useResource<Detail>("/revisions/" + rev);
  const versions = useResource<{ id: string; number: number; status: string }[]>(
    data ? "/documents/" + data.document_id + "/versions" : null,
  );
  const picked = unit || data?.units[0]?.id || "";
  const result = useResource<Source>(picked ? "/sources/" + picked : null);
  const index = data?.units.findIndex((u) => u.id === picked) ?? -1;
  const [manual, setManual] = useState(false);
  useEffect(() => {
    setManual(false);
  }, [picked]);
  return (
    <Dialog title={data?.filename || "阅读原文"} close={close} wide>
      <ErrorLine text={error || result.error || versions.error} />
      {data && (
        <>
          <div className="reader-bar">
            <label>
              资料版本{" "}
              <select
                aria-label="资料版本"
                value={rev}
                onChange={(e) => {
                  setRev(e.target.value);
                  setUnit("");
                }}
              >
                {(versions.data || [{ id: rev, number: data.number, status: "done" }]).map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.number}
                  </option>
                ))}
              </select>
            </label>
            <small>{data.current ? "当前版本" : "历史或待处理版本"}</small>
            <a className="button" href={"/api/revisions/" + rev + "/original"}>
              <Download size={15} />
              下载原件
            </a>
          </div>
          <div className="reader-grid">
            <aside>
              <h3>原文目录</h3>
              <Contents
                tree={data.tree}
                jump={(page) => {
                  const u = data.units.find((x) => x.page >= page);
                  if (u) setUnit(u.id);
                }}
              />
            </aside>
            <article className="paper">
              <div className="row">
                <strong>{result.data?.label}</strong>
                <span>{result.data?.section}</span>
              </div>
              <p className="original">
                {result.data?.body || (data.units.length ? "正在读取原文…" : "此版本尚无可读原文。")}
              </p>
              <div className="actions">
                <button disabled={index <= 0} onClick={() => setUnit(data.units[index - 1].id)}>
                  <ChevronLeft size={15} />
                  上一处
                </button>
                <button
                  disabled={index < 0 || index + 1 >= data.units.length}
                  onClick={() => setUnit(data.units[index + 1].id)}
                >
                  下一处
                  <ChevronRight size={15} />
                </button>
                {data.current && result.data && (
                  <button onClick={() => setManual(!manual)}>从此处登记事实</button>
                )}
              </div>
              {manual && result.data && <ManualFact source={result.data} />}
            </article>
          </div>
        </>
      )}
    </Dialog>
  );
}

import { type Snapshot } from "./api";
function ManualFact({ source }: { source: Source }) {
  const model = useResource<Snapshot>("/ontology");
  const objects = model.data?.definition.objects || [];
  const [type, setType] = useState(""),
    [field, setField] = useState(""),
    [subject, setSubject] = useState(""),
    [value, setValue] = useState("");
  const [quote, setQuote] = useState(source.body.slice(0, 5000)),
    [error, setError] = useState(""),
    [done, setDone] = useState(false);
  const obj = objects.find((o) => o.id === type) || objects[0];
  const slots = [
    ...(obj?.properties || []).map((p) => ({ id: "p:" + p.id, name: p.name, type: p.type || "text" })),
    ...(model.data?.definition.relations || [])
      .filter((r) => r.source === obj?.id)
      .map((r) => ({ id: "r:" + r.id, name: r.name, type: "text" })),
  ];
  const slot = slots.find((s) => s.id === field) || slots[0];
  if (done) return <p role="status">候选已保存，可前往事实账本核对。</p>;
  return (
    <form
      className="stack inset"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!obj || !slot || !model.data) return;
        try {
          await api("/facts", "POST", {
            version: model.data.version,
            unit_id: source.id,
            object_type: obj.id,
            kind: slot.id.startsWith("r:") ? "relation" : "property",
            subject,
            field: slot.id.slice(2),
            value:
              slot.type === "integer"
                ? Number(value)
                : slot.type === "boolean"
                  ? value === "true"
                  : value,
            quote,
          });
          setDone(true);
        } catch (e) {
          setError((e as Error).message);
        }
      }}
    >
      <h3>登记候选事实</h3>
      <div className="pair">
        <label>
          对象类型
          <select
            value={obj?.id || ""}
            onChange={(e) => {
              setType(e.target.value);
              setField("");
            }}
          >
            {objects.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          属性或关系
          <select value={slot?.id || ""} onChange={(e) => setField(e.target.value)}>
            {slots.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="pair">
        <label>
          对象名称
          <input required value={subject} onChange={(e) => setSubject(e.target.value)} />
        </label>
        <label>
          值或目标对象
          {slot?.type === "boolean" ? (
            <select required value={value} onChange={(e) => setValue(e.target.value)}>
              <option value="">请选择</option>
              <option>true</option>
              <option>false</option>
            </select>
          ) : (
            <input required value={value} onChange={(e) => setValue(e.target.value)} />
          )}
        </label>
      </div>
      <label>
        逐字引文
        <textarea required value={quote} onChange={(e) => setQuote(e.target.value)} />
      </label>
      <ErrorLine text={error || model.error} />
      <button disabled={!slot}>保存候选</button>
    </form>
  );
}
