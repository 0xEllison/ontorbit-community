"""MinerU structured result normalization shared with Ontorbit. Evidence retains physical page indices."""

def _span_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_span_text(item) for item in value)
    if isinstance(value, dict):
        direct = value.get("content")
        if isinstance(direct, str):
            return direct
        return _span_text(value.get("children", []))
    return ""


def _structured_content_list(value):
    """Project both MinerU 4 structured schemas into the ingestion list shape."""
    pages = value.get("pages") if isinstance(value, dict) else value
    if not isinstance(pages, list):
        return []
    entries = []
    text_keys = (
        "text",
        "paragraph_content",
        "title_content",
        "page_header_content",
        "page_footer_content",
        "page_number_content",
        "page_aside_text_content",
        "page_footnote_content",
        "math_content",
        "code_body",
        "algorithm_content",
        "list_items",
        "content",
    )
    for page in pages:
        if isinstance(page, dict):
            page_idx = page.get("page_idx")
            blocks = page.get("blocks", page.get("content", []))
        else:
            page_idx, blocks = None, page
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            item = dict(block)
            item.setdefault("page_idx", page_idx)
            kind = item.get("type")
            content = item.get("content")
            bbox = item.get("bbox")
            if (
                isinstance(bbox, list)
                and len(bbox) == 4
                and all(isinstance(n, (int, float)) for n in bbox)
                and max(bbox, default=0) <= 1
            ):
                item["bbox"] = [round(n * 1000) for n in bbox]
            if isinstance(content, dict):
                for key in text_keys:
                    text = _span_text(content.get(key))
                    if text:
                        item["text"] = text
                        break
                image_source = content.get("image_source")
                item["img_path"] = content.get("image_path") or content.get("img_path")
                if not item["img_path"] and isinstance(image_source, dict):
                    item["img_path"] = image_source.get("path")
                for key in ("image_caption", "chart_caption", "table_caption", "code_caption"):
                    if key in content:
                        item[key] = [_span_text(content[key])] if _span_text(content[key]) else []
                for key in ("image_footnote", "chart_footnote", "table_footnote", "code_footnote"):
                    if key in content:
                        item[key] = [_span_text(content[key])] if _span_text(content[key]) else []
                if isinstance(content.get("html"), str):
                    item["table_body"] = content["html"]
                if kind == "title" and isinstance(content.get("level"), int):
                    item["text_level"] = content["level"]
            elif isinstance(content, (str, list)):
                item["text"] = _span_text(content)
                if kind == "table" and isinstance(content, str) and content.lstrip().startswith("<table"):
                    item["table_body"] = content
            if kind in {"image", "chart"} and not item.get("img_path"):
                image_source = item.get("image_source")
                if isinstance(image_source, str):
                    item["img_path"] = image_source
            captions = item.get("captions")
            footnotes = item.get("footnotes")
            caption_key = {
                "image": "image_caption",
                "chart": "chart_caption",
                "table": "table_caption",
            }.get(kind)
            footnote_key = {
                "image": "image_footnote",
                "chart": "chart_footnote",
                "table": "table_footnote",
            }.get(kind)
            if caption_key and isinstance(captions, list):
                item[caption_key] = [text for value in captions if (text := _span_text(value))]
            if footnote_key and isinstance(footnotes, list):
                item[footnote_key] = [text for value in footnotes if (text := _span_text(value))]
            if kind in {"doc_title", "paragraph_title", "title"}:
                item["type"] = "text"
                item["text_level"] = item.get("level") or (1 if kind == "doc_title" else 2)
            elif kind in {"paragraph", "text"}:
                item["type"] = "text"
            entries.append(item)
    return entries
