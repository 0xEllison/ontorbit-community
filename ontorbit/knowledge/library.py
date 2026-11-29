"""Build a revision-scoped PageIndex store. A logical reading unit never claims a PDF page."""

import gzip
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from lxml import etree
from pageindex import PageIndexAPIError, PageIndexLocalClient
from pageindex.local_store import DocStore

from ..db import connect, data_dir
from ..errors import DomainError
from ..model_service import complete, route
from . import objects, ocr
from .directed_store import (
    INGESTION_MAX_PAGES,
    INGESTION_MAX_TEXT,
    _layout_tree,
    _window_tree,
    pdf_pages,
)
from .rag.ingestion.native import markdown_parse
from .rag.ingestion.ooxml import MAX_EXPANDED, W, text_of

FORMATS = {".txt", ".md", ".docx", ".pdf", ".png", ".jpg", ".jpeg"}
UPLOAD_LIMIT = 24 * 1024 * 1024


@dataclass
class Page:
    text: str
    label: str
    section: str = ""
    level: int = 0


def _word_pages(content):
    with ZipFile(BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_EXPANDED:
            raise DomainError("docx_size", "Word 文档解压后过大。", 422)
        root = etree.fromstring(
            archive.read("word/document.xml"),
            parser=etree.XMLParser(resolve_entities=False, no_network=True),
        )
    pages, section = [], ""
    for pos, el in enumerate(root.iter(W + "p"), 1):
        txt = text_of(el)
        if not txt:
            continue
        style = el.find("./" + W + "pPr/" + W + "pStyle")
        match = re.match(
            r"(?:heading|标题)\s*([1-6])", style.get(W + "val", "") if style is not None else "", re.I
        )
        if match:
            section = txt
        pages.append(Page(txt, f"第 {pos} 段", section, int(match[1]) if match else 0))
    return pages


def word_sections(content, recognize):
    """Keep neighbouring paragraphs together and preserve Word table rows with their headers."""
    with ZipFile(BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_EXPANDED:
            raise DomainError("docx_size", "Word 文档解压后过大。", 422)
        doc = etree.fromstring(
            archive.read("word/document.xml"),
            parser=etree.XMLParser(resolve_entities=False, no_network=True),
        )
        rels = {}
        if "word/_rels/document.xml.rels" in archive.namelist():
            for r in etree.fromstring(
                archive.read("word/_rels/document.xml.rels"),
                parser=etree.XMLParser(resolve_entities=False, no_network=True),
            ):
                path = PurePosixPath(r.get("Target", ""))
                member = str(PurePosixPath("word") / path)
                if (
                    r.get("Type", "").endswith("/image")
                    and not r.get("TargetMode")
                    and ".." not in path.parts
                    and path.suffix.lower() in {".png", ".jpg", ".jpeg"}
                    and member in archive.namelist()
                ):
                    rels[r.get("Id")] = member
        pages, lines = [], []
        section, start, last, level = "", 1, 0, 0

        def flush():
            if lines:
                label = f"第 {start} 段" if start == last else f"第 {start}–{last} 段"
                pages.append(Page("\n".join(lines), label, section, level))
                lines.clear()

        def paragraph(el):
            text = text_of(el)
            for rid in el.xpath(".//*[local-name()='blip']/@*[local-name()='embed']"):
                if rid in rels:
                    name = rels[rid]
                    text = (text + "\n" + recognize(PurePosixPath(name).name, archive.read(name))).strip()
            return text

        number = 0
        for el in doc.find(W + "body"):
            if el.tag == W + "p":
                number += 1
                text = paragraph(el)
                if not text:
                    continue
                style = el.find("./" + W + "pPr/" + W + "pStyle")
                heading = re.match(
                    r"(?:heading|标题)\s*([1-6])",
                    style.get(W + "val", "") if style is not None else "",
                    re.I,
                )
                if heading or (lines and sum(map(len, lines)) + len(text) > 1400):
                    flush()
                    level = 0
                if heading:
                    section, level = text, int(heading[1])
                if not lines:
                    start = number
                lines.append(text)
                last = number
            elif el.tag == W + "tbl":
                flush()
                level = 0
                rows = [
                    " | ".join(
                        " ".join(filter(None, (paragraph(p) for p in cell.iter(W + "p"))))
                        for cell in row.findall(W + "tc")
                    )
                    for row in el.findall(W + "tr")
                ]
                if rows:
                    title = f"表格 {len([p for p in pages if p.label.startswith('表格')]) + 1}"
                    batch = [rows[0]]
                    for row in rows[1:]:
                        if len(batch) > 1 and sum(map(len, batch)) + len(row) > 2500:
                            pages.append(Page("\n".join(batch), title, section))
                            batch = [rows[0]]
                        batch.append(row)
                    pages.append(Page("\n".join(batch), title, section))
        flush()
        return pages


def _text_pages(content, suffix, revision):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("gb18030")
    if suffix == ".txt":
        return [Page(line, f"第 {i} 行") for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    rows = markdown_parse(text, revision).blocks
    return [
        Page(row["text"], row["locator"]["label"], row["section"], row["locator"].get("heading_level", 0))
        for row in rows
        if row["kind"] != "figure"
    ]


def _section_tree(pages):
    roots, stack = [], []
    for number, page in enumerate(pages, 1):
        if page.level:
            while stack and stack[-1][0] >= page.level:
                stack.pop()[1]["end_index"] = number - 1
            node = {"title": page.section, "start_index": number, "end_index": len(pages)}
            (stack[-1][1].setdefault("nodes", []) if stack else roots).append(node)
            stack.append((page.level, node))
    # Keep preface text and plain documents navigable in bounded reading windows.
    prefix = roots[0]["start_index"] - 1 if roots else len(pages)
    return [
        {"title": pages[i].label, "start_index": i + 1, "end_index": min(i + 20, prefix)}
        for i in range(0, prefix, 20)
    ] + roots


def save_index(revision, meta, tree, pages):
    payload = json.dumps([meta, tree, pages], ensure_ascii=False, separators=(",", ":")).encode()
    return objects.put(
        "pageindex", revision, gzip.compress(payload, compresslevel=4, mtime=0), "application/gzip"
    )


def build_store(
    revision,
    filename,
    content,
    expected=None,
    created_at=None,
    *,
    settings=None,
    progress=None,
    metrics=None,
):
    progress = progress or (lambda stage, detail: None)
    metrics = metrics if metrics is not None else {}
    metrics["ocr_pages"] = 0

    def picture(name, data):
        metrics["ocr_pages"] += 1
        return ocr.recognize(revision, settings or {}, name, data, 1, progress)[0]

    suffix = Path(filename).suffix.lower()
    tree = []
    try:
        if suffix == ".pdf":
            with TemporaryDirectory() as tmp:
                pdf = Path(tmp) / "input.pdf"
                pdf.write_bytes(content)
                rows = pdf_pages(
                    pdf, max_pages=INGESTION_MAX_PAGES, max_text=INGESTION_MAX_TEXT, allow_empty=True
                )
                if settings is not None:
                    metrics["ocr_pages"] = ocr.fill_pdf(
                        revision,
                        settings,
                        filename,
                        content,
                        rows,
                        progress,
                        {r["page"] for r in expected or []},
                    )
                pages = [Page(row["markdown"], f"第 {row['page_index']} 页") for row in rows]
                if not metrics["ocr_pages"]:
                    tree = (
                        _window_tree(pdf, len(pages)) if len(pages) > 200 else _layout_tree(pdf, len(pages))
                    )
                _assign_pdf_sections(tree, pages)
        elif suffix == ".docx":
            pages = (
                word_sections(content, picture)
                if settings is not None and not expected
                else _word_pages(content)
            )
        elif suffix in {".png", ".jpg", ".jpeg"}:
            pages = [Page(picture(filename, content), "第 1 页")]
        elif suffix in {".md", ".txt"}:
            pages = _text_pages(content, suffix, revision)
        else:
            raise DomainError("unsupported", "支持 PDF、DOCX、Markdown、TXT、PNG 和 JPEG。", 415)
    except (ValueError, KeyError, BadZipFile, etree.XMLSyntaxError, UnicodeError) as exc:
        if isinstance(exc, DomainError):
            raise
        raise DomainError("parse_failed", "解析失败，请检查文件格式和文字编码。", 422) from None
    if not pages or not any(p.text.strip() for p in pages):
        raise DomainError("no_text", "解析和识别后未发现可检索正文，请核对原件清晰度。", 422)
    if len(pages) > 20000 or sum(len(p.text) for p in pages) > INGESTION_MAX_TEXT:
        raise DomainError("document_size", "文档超出单次处理范围，请按章节拆分。", 422)
    tree = tree or _section_tree(pages)
    if settings is not None and route(settings, "pageindex_index")["model"]:
        progress("pageindex", "正在用目录模型提取章节标题与内容提要")
        describe_tree(settings, filename, tree, pages)
        metrics["directory_model"] = route(settings, "pageindex_index")["model"]
    from pageindex.utils import write_node_id

    write_node_id(tree)
    units = [
        {
            "id": f"{revision}-{n}",
            "page": n,
            "section": p.section,
            "label": p.label,
            "body": p.text,
            "sha256": sha256(p.text.encode()).hexdigest(),
        }
        for n, p in enumerate(pages, 1)
        if p.text.strip()
    ]
    if expected and not {(r["page"], r["sha256"], r["label"]) for r in expected}.issubset(
        {(u["page"], u["sha256"], u["label"]) for u in units}
    ):
        raise DomainError("source_changed", "此次解析与已引用的原文版本不同，请上传新版本。", 409)
    meta = {
        "id": revision,
        "name": filename,
        "status": "completed",
        "description": None,
        "createdAt": (created_at or datetime.now(timezone.utc)).isoformat(),
        "pageNum": len(pages),
    }
    pages_data = [{"page_index": n, "markdown": p.text} for n, p in enumerate(pages, 1)]
    return units, save_index(revision, meta, tree, pages_data)


def describe_tree(settings, filename, tree, pages):
    stack = list(tree)
    nodes = []
    while stack:
        node = stack.pop(0)
        nodes.append(node)
        stack[0:0] = node.get("nodes") or []
    for offset in range(0, len(nodes), 16):
        group = nodes[offset : offset + 16]
        entries = []
        for i, n in enumerate(group):
            start, end = n["start_index"] - 1, n["end_index"]
            sample = sorted({start, (start + end - 1) // 2, end - 1})
            entries.append(
                {"id": i, "title": n["title"], "text": "\n".join(pages[p].text[:260] for p in sample)}
            )
        result = complete(
            settings,
            "请为每个目录项生成简短准确的中文标题和一句内容摘要。保留所有整数 id。"
            '返回 {"nodes":[{"id":0,"title":"…","summary":"…"}]}。',
            {"file": filename, "nodes": entries},
            stage="pageindex_index",
            collection="nodes",
        )
        values = result.get("nodes")
        if not isinstance(values, list) or len(values) != len(group):
            raise DomainError("directory_model", "目录模型未覆盖全部章节，请重试。", 502)
        seen = set()
        for value in values:
            if not isinstance(value, dict):
                raise DomainError("directory_model", "目录模型返回了无效章节。", 502)
            i = value.get("id")
            if (
                type(i) is not int
                or not 0 <= i < len(group)
                or i in seen
                or not isinstance(value.get("title"), str)
                or not value["title"].strip()
            ):
                raise DomainError("directory_model", "目录模型返回了无效章节位置。", 502)
            seen.add(i)
            group[i]["summary"] = str(value.get("summary") or "")[:500]
            if re.match(r"^第 [0-9]+", group[i]["title"]):
                group[i]["title"] = value["title"].strip()[:100]


def refresh_directory(revision, key, filename, settings):
    """A new catalog model can describe the original ranges without changing cited text."""
    from copy import deepcopy

    saved = cached_reader(revision, key)
    tree = deepcopy(saved.ranges)
    if route(settings, "pageindex_index")["model"]:
        pages = [Page(row["markdown"], f"第 {row['page_index']} 页") for row in saved.pages_data]
        describe_tree(settings, filename, tree, pages)
    return save_index(revision, saved.meta, tree, saved.pages_data)


def _assign_pdf_sections(tree, pages):
    for node in tree:
        for i in range(node["start_index"] - 1, node["end_index"]):
            pages[i].section = node["title"]
        _assign_pdf_sections(node.get("nodes", []), pages)


class CachedReader(PageIndexLocalClient):
    def __init__(self, revision, key):
        meta, tree, pages = json.loads(gzip.decompress(objects.get(key)))
        if meta["id"] != revision:
            raise DomainError("index_mismatch", "目录与资料版本不匹配。", 503)
        self.meta, self.ranges, self.pages_data = meta, tree, pages
        self.directory = TemporaryDirectory(prefix="ontorbit-pageindex-")
        DocStore(self.directory.name).save_document(revision, meta, tree, pages)
        super().__init__(index={"storage_path": self.directory.name})


@lru_cache(maxsize=16)
def cached_reader(revision, key):
    return CachedReader(revision, key)


def reader(revision):
    with connect() as db:
        row = db.execute("SELECT index_key FROM revisions WHERE id=%s", (revision,)).fetchone()
    if not row or not row["index_key"]:
        raise DomainError("directory_missing", "此版本尚无已就绪的 PageIndex 目录。", 503)
    return cached_reader(revision, row["index_key"])


def migrate_revisions():
    """Upgrade one revision per commit; archived versions keep their original evidence locators."""
    with connect() as db:
        pending = db.execute("""SELECT r.id FROM revisions r WHERE object_key IS NULL OR
            (index_key IS NULL AND EXISTS (SELECT 1 FROM passages p WHERE p.revision_id=r.id))""").fetchall()
    for item in pending:
        rev = item["id"]
        with connect() as db:
            row = db.execute("SELECT * FROM revisions WHERE id=%s FOR UPDATE", (rev,)).fetchone()
            key, index_key = row["object_key"], row["index_key"]
            if not key:
                key = objects.put("originals", rev, bytes(row["original"]), "application/octet-stream")
                objects.get(key)  # Verify the stored copy before releasing the legacy blob.
            expected = db.execute(
                "SELECT page,sha256,label FROM passages WHERE revision_id=%s ORDER BY page", (rev,)
            ).fetchall()
            if expected and not index_key:
                legacy = DocStore(str(data_dir() / "pageindex" / rev))
                try:
                    meta, tree, pages = legacy.get_meta(rev), legacy.get_tree(rev), legacy.get_pages(rev)
                    values = {
                        p["page_index"]: sha256(p["markdown"].encode()).hexdigest() for p in (pages or [])
                    }
                except (OSError, ValueError, TypeError, KeyError):
                    meta, tree, pages, values = None, [], [], {}
                if meta and tree and all(values.get(p["page"]) == p["sha256"] for p in expected):
                    index_key = save_index(rev, meta, tree, pages)
                else:
                    _, index_key = build_store(
                        rev, row["filename"], objects.get(key), expected, row["created_at"]
                    )
                objects.get(index_key)
            db.execute(
                "UPDATE revisions SET object_key=%s,index_key=%s,original=NULL WHERE id=%s",
                (key, index_key, rev),
            )


def read_sources(rows):
    """Reopen the SDK pages identified by OpenSearch or the ledger and verify their original text."""
    groups = defaultdict(list)
    for row in rows:
        groups[row["revision_id"]].append(row)
    for rev, group in groups.items():
        spec = ",".join(str(n) for n in sorted({r["page"] for r in group}))
        try:
            pages = {p["page_index"]: p["markdown"] for p in reader(rev).get_page_content(rev, spec)}
        except (PageIndexAPIError, OSError, KeyError, ValueError):
            raise DomainError(
                "source_unreadable", "原文目录不可读，可下载原件或重建最新版本索引。", 503
            ) from None
        for row in group:
            text = pages.get(row["page"])
            if text is None or sha256(text.encode()).hexdigest() != row["sha256"]:
                raise DomainError("source_changed", "原文目录与该版本不一致，请重新索引。", 503)
            row["body"] = text
    return rows
