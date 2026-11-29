"""Actual PDF/image recognition with per-revision immutable results and resumable Tianshu tasks."""

import json
import mimetypes
import re
import time
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import httpx
from lxml import html
from psycopg.types.json import Jsonb
from pypdf import PdfReader, PdfWriter

from ..contracts.common import fingerprint
from ..db import connect
from ..errors import DomainError
from ..model_service import api_key
from . import objects
from .rag.ingestion.mineru_content import _structured_content_list


def service(settings):
    cfg = (settings.get("services") or {}).get("ocr", {})
    if cfg.get("protocol", "bundled") == "bundled":
        return "bundled", "http://ocr:8081", {}
    key = api_key(cfg)
    return "tianshu-v2", cfg["base_url"], {"X-API-Key": key} if key else {}


def tianshu_pages(data, count):
    content = data.get("json_content")
    if isinstance(content, str):
        content = json.loads(content)
    if isinstance(content, dict) or (
        isinstance(content, list) and content and isinstance(content[0], list)
    ):
        content = _structured_content_list(content)
    if not isinstance(content, list) or not content:
        raise ValueError
    pages = [[] for _ in range(count)]
    for item in content:
        pos = item.get("page_idx")
        if type(pos) is not int or not 0 <= pos < count:
            raise ValueError
        if item.get("type") in {"header", "footer", "page_header", "page_footer", "page_number"}:
            continue
        text = item.get("text")
        if item.get("table_body"):
            text = html.fromstring(item["table_body"]).text_content()
        if isinstance(text, str) and text.strip():
            pages[pos].append(text.strip())
    return ["\n".join(lines) for lines in pages]


def recognize(revision, settings, name, content, count, progress):
    protocol, base, headers = service(settings)
    key = fingerprint([protocol, base, sha256(content).hexdigest()])

    def cache(value):
        with connect() as db:
            db.execute(
                "UPDATE revisions SET ocr_cache=ocr_cache || %s WHERE id=%s",
                (Jsonb({key: value}), revision),
            )

    with connect() as db:
        entry = (
            db.execute("SELECT ocr_cache FROM revisions WHERE id=%s", (revision,))
            .fetchone()["ocr_cache"]
            .get(key, {})
        )
    if entry.get("result"):
        return json.loads(objects.get(entry["result"]))
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    progress("ocr", f"正在通过 {protocol} 识别 {count} 页")
    try:
        with httpx.Client(
            timeout=httpx.Timeout(240, connect=8), trust_env=False, headers=headers
        ) as client:
            if protocol == "bundled":
                response = client.post(base + "/recognize", content=content, headers={"Content-Type": mime})
                response.raise_for_status()
                pages = response.json()["pages"]
            else:
                task = entry.get("task")
                if not task:
                    response = client.post(
                        base + "/api/v1/tasks/submit",
                        files={"file": (name, content, mime)},
                        data={
                            "backend": "auto",
                            "lang": "auto",
                            "method": "auto",
                            "dump_markdown": "true",
                            "dump_content_list": "true",
                            "table_enable": "true",
                            "formula_enable": "true",
                        },
                    )
                    response.raise_for_status()
                    task = response.json().get("task_id")
                    if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task):
                        raise ValueError
                    cache({"task": task})
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    response = client.get(base + "/api/v1/tasks/" + task, params={"format": "both"})
                    response.raise_for_status()
                    result = response.json()
                    state = result.get("status")
                    if state == "completed":
                        pages = tianshu_pages(result["data"], count)
                        break
                    if state in {"failed", "partial", "cancelled", "canceled"}:
                        cache({})
                        raise DomainError("ocr_failed", "Tianshu 未完整识别此文件，可检查服务后重试。", 502)
                    time.sleep(2)
                else:
                    raise DomainError("ocr_timeout", "OCR 仍在处理，重试可继续查询原任务。", 504)
        if not isinstance(pages, list) or len(pages) != count or not all(isinstance(p, str) for p in pages):
            raise ValueError
    except httpx.HTTPStatusError as exc:
        raise DomainError(
            "ocr_http", f"OCR 返回 HTTP {exc.response.status_code}，请检查 OCR 设置。", 502
        ) from None
    except httpx.RequestError:
        raise DomainError("ocr_offline", "无法连接 OCR 服务，扫描页尚未处理完成。", 502) from None
    except (TypeError, KeyError, ValueError, AttributeError):
        raise DomainError("ocr_result", "OCR 返回的正文与输入页数不匹配，无法建立引文。", 502) from None
    cache(
        {
            "result": objects.put(
                "ocr", revision, json.dumps(pages, ensure_ascii=False).encode(), "application/json"
            )
        }
    )
    return pages


def fill_pdf(revision, settings, filename, content, rows, progress, preserved=()):
    # Low-text image pages include scans with a page number or a small native header.
    with PdfReader(BytesIO(content)) as pdf:
        indexes = [
            i
            for i, row in enumerate(rows)
            if i + 1 not in preserved
            and len(row["markdown"].strip()) < 100
            and len(pdf.pages[i].images.keys()) > 0
        ]
        for offset in range(0, len(indexes), 4):
            selected = indexes[offset : offset + 4]
            out = BytesIO()
            with PdfWriter() as writer:
                for i in selected:
                    writer.add_page(pdf.pages[i])
                writer.write(out)
            result = recognize(
                revision, settings, Path(filename).stem + ".pdf", out.getvalue(), len(selected), progress
            )
            for i, text in zip(selected, result, strict=True):
                native = rows[i]["markdown"].strip()
                if not text.strip() and not native:
                    rows[i]["markdown"] = ""
                elif native and native not in text:
                    rows[i]["markdown"] = native + "\n" + text
                else:
                    rows[i]["markdown"] = text
        return len(indexes)
