"""A small loss-aware representation mapped to the existing evidence store."""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path


def layout_heading(text):
    import re
    return bool(re.match(r'^\s*(?:第[零〇一二三四五六七八九十百千万\d]+[章节篇部]|[一二三四五六七八九十百]+、)', text))


@dataclass
class ParseResult:
    revision: str
    engine: str
    blocks: list[dict] = field(default_factory=list)
    assets: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    section: str = "文档起始"

    def add(self, kind, text, locator=None, *, origin="native"):
        text = str(text or "").strip()
        if not text and not (kind == "table_row" and (locator or {}).get("cells")):
            return
        loc = {"page": None, **(locator or {}), "origin": origin}
        loc.setdefault("label", f"内容 {len(self.blocks) + 1}")
        seq = len(self.blocks)
        self.blocks.append(
            {
                "id": hashlib.sha256(f"{self.revision}:{seq}".encode()).hexdigest()[:32],
                "seq": seq,
                "kind": kind,
                "section": self.section,
                "text": text,
                "locator": loc,
            }
        )

    def asset(self, data: bytes, media_type: str, output: Path, **metadata):
        digest = hashlib.sha256(data).hexdigest()
        suffix = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/tiff": ".tiff",
            "image/webp": ".webp",
            "image/bmp": ".bmp",
            "image/gif": ".gif",
            "image/svg+xml": ".svg",
        }.get(media_type, ".bin")
        name = digest + suffix
        output.mkdir(parents=True, exist_ok=True)
        (output / name).write_bytes(data)
        record = {
            "id": digest,
            "file": name,
            "media_type": media_type,
            "bytes": len(data),
            "status": "pending",
            "section": self.section,
            "context_text": "\n".join(
                b["text"] for b in self.blocks[-6:] if b["kind"] != "figure" and b["section"] == self.section
            )[:12000],
            **metadata,
        }
        self.assets.append(record)
        return record
