import { useEffect, useState } from "react";

export async function api<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const form = body instanceof FormData;
  const response = await fetch("/api" + path, {
    method,
    signal,
    headers: body && !form ? { "Content-Type": "application/json" } : undefined,
    body: form ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "请求失败，请重试。");
  return data as T;
}

export function useResource<T>(path: string | null, revision = 0, poll = 0): { data?: T; error?: string } {
  const [result, set] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer = 0;
    async function read() {
      try {
        const data = await api<T>(path!, "GET", undefined, controller.signal);
        if (!controller.signal.aborted) set({ path: path!, data });
      } catch (e) {
        if (!controller.signal.aborted) set({ path: path!, error: (e as Error).message });
      } finally {
        if (poll && !controller.signal.aborted) timer = window.setTimeout(read, poll);
      }
    }
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, revision, poll]);
  return result && result.path === path ? result : {};
}

export type Doc = {
  id: string;
  name: string;
  active: string | null;
  latest: string;
  number: number;
  active_number: number | null;
  index_status: string;
  facts_status: string | null;
  fact_count: number;
  processing: { stage?: string; ocr_pages?: number; vectors?: number; directory_model?: string };
  filename: string;
  size: number;
  passages: number;
  status: string;
  detail: string;
  created_at: string;
};
export type Ref = { revision: string; unit?: string };
export type Source = {
  id: string;
  revision_id: string;
  document_id: string;
  filename: string;
  number: number;
  label: string;
  page: number;
  section: string;
  body: string;
  excerpt?: string;
  current: boolean;
};
export type Property = {
  id: string;
  name: string;
  type?: string;
  description?: string;
};
export type ObjectType = {
  id: string;
  name: string;
  identity?: string;
  definition?: string;
  properties?: Property[];
  category?: "object" | "event";
  lifecycle?: Lifecycle | null;
  event_spec?: EventSpec | null;
};
export type Transition = {
  id: string;
  name: string;
  from_state: string;
  to_state: string;
  rule_ids?: string[];
  required_event_type_ids?: string[];
  requires_confirmation?: boolean;
};
export type Lifecycle = {
  states: string[];
  state_names?: Record<string, string>;
  initial_state: string;
  transitions?: Transition[];
  source_policy?: { authority?: "user" | "system" | "either" };
};
export type EventSpec = {
  event_key_field: string;
  subject_type_id: string;
  subject_key_field: string;
  occurred_at_field: string;
  state_id?: string | null;
  transition_id?: string | null;
};
export type Condition = {
  field_id: string;
  operator: string;
  value?: string | number | boolean | null;
};
export type Rule = {
  id: string;
  name: string;
  object_type_id: string;
  mode?: "automatic" | "manual";
  match?: "all" | "any";
  conditions?: Condition[];
  explanation?: string;
};
export type Relation = {
  id: string;
  name: string;
  source: string;
  target: string;
  cardinality?: string;
};
export type Definition = {
  objects?: ObjectType[];
  relations?: Relation[];
  rules?: Rule[];
};
export type Snapshot = { version: number; definition: Definition };
export type Fact = {
  id: string;
  subject: string;
  field_name: string;
  type_name: string;
  value: string | number | boolean;
  status: string;
  kind: string;
  version: number;
  quote: string;
  filename: string;
  label: string;
  number: number;
  revision_id: string;
  unit_id: string;
  origin: string;
};
export type Cite = {
  key: string;
  kind: string;
  unit_id: string;
  revision_id: string;
  filename: string;
  number: number;
  label: string;
  quote: string;
  record?: string;
};
export type Answer = {
  text: string;
  mode: string;
  citations: Cite[];
  steps?: { tool: string; count?: number; model?: string }[];
};
export type Channel = { base_url: string; model: string; has_key: boolean };
export type Turn = { question: string; answer: Answer };
export type SettingsData = {
  base_url: string;
  model: string;
  has_key: boolean;
  auto_extract: boolean;
  embedding: Channel & { dimensions: number | null };
  ocr: { protocol: string; base_url: string; has_key: boolean };
  routes: Record<string, Channel>;
  maintenance: {
    auto_on_reversion: boolean;
    event_cascade_enabled: boolean;
    auto_fill_gaps: boolean;
    schedule_enabled: boolean;
    schedule_interval_seconds: number;
  };
};
export type Job = {
  id: number;
  kind: string;
  version: number;
  detail: string;
  status: string;
  filename: string;
  number: number;
};
export const jobNames: Record<string, string> = {
  index: "原文索引",
  facts: "事实抽取",
  cleanup: "清理旧索引",
};
export const statusNames: Record<string, string> = {
  queued: "等待处理",
  running: "处理中",
  done: "已就绪",
  failed: "处理失败",
  partial: "部分完成",
  needs_ontology: "待匹配本体",
  candidate: "待核对",
  accepted: "已采用",
  rejected: "已忽略",
  superseded: "已被新值替代",
  withdrawn: "来源已换版或归档",
  obsolete: "本体已更新",
};
export const typeNames: Record<string, string> = {
  text: "文本",
  decimal: "数值",
  integer: "整数",
  boolean: "布尔值",
  date: "日期",
  datetime: "日期时间",
};
export const cardinalities: Record<string, string> = {
  one_one: "一对一",
  one_many: "一对多",
  many_one: "多对一",
  many_many: "多对多",
};
