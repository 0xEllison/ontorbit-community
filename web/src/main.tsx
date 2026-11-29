import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BookOpenText, Boxes, ListChecks, Network, MessagesSquare, Settings2 } from "lucide-react";
import { BrandLockup } from "./Brand";
import { Ask } from "./Ask";
import { Facts } from "./Facts";
import { Graph } from "./Graph";
import { Library } from "./Library";
import { Ontology } from "./Ontology";
import { Reader } from "./Reader";
import { Settings } from "./Settings";
import type { Ref } from "./api";
import "./style.css";

const pages = [
  { id: "library", name: "知识库", icon: BookOpenText },
  { id: "ontology", name: "本体模型", icon: Boxes },
  { id: "graph", name: "知识图谱", icon: Network },
  { id: "facts", name: "事实账本", icon: ListChecks },
  { id: "ask", name: "智能问答", icon: MessagesSquare },
  { id: "settings", name: "设置", icon: Settings2 },
];
function route() {
  const key = location.hash.slice(2).split("?")[0];
  return pages.some((p) => p.id === key) ? key : "library";
}
function Workbench() {
  const [page, setPage] = useState(route),
    [reading, setReading] = useState<Ref>();
  useEffect(() => {
    const change = () => {
      setPage(route());
      setReading(undefined);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    document.title = (pages.find((p) => p.id === page)?.name || "") + " · Ontorbit Community";
  }, [page]);
  return (
    <div className={page === "ask" ? "shell ask-shell" : "shell"}>
      <aside className="rail">
        <a className="brand" href="#/library" aria-label="Ontorbit 个人知识库">
          <BrandLockup />
        </a>
        <nav aria-label="工作台">
          {pages.map((p) => (
            <a key={p.id} href={"#/" + p.id} aria-current={page === p.id ? "page" : undefined}>
              <p.icon size={19} />
              <span>{p.name}</span>
            </a>
          ))}
        </nav>
        <div className="edition">Community</div>
      </aside>
      <main className={page === "ask" ? "workarea ask-area" : "workarea"}>
        {page === "library" && <Library read={setReading} />} {page === "ontology" && <Ontology read={setReading} />}{" "}
        {page === "graph" && <Graph read={setReading} />}
        {page === "facts" && <Facts read={setReading} />}
        {page === "ask" && <Ask read={setReading} />} {page === "settings" && <Settings />}
      </main>
      {reading && <Reader item={reading} close={() => setReading(undefined)} />}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Workbench />
  </React.StrictMode>,
);
