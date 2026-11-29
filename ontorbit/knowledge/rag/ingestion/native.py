"""Text and table evidence from the Ontorbit Markdown ingestion adapter."""
import mimetypes
from urllib.parse import unquote, urlsplit

from lxml import etree, html
from markdown_it import MarkdownIt
from .model import ParseResult, layout_heading


def markdown_parse(text, revision, *, engine="native", root=None, output=None):
    result = ParseResult(revision, engine)
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(text)
    lines = text.splitlines()
    consumed = set()
    table = 0
    for idx, t in enumerate(tokens):
        if t.type == "table_open" and t.map:
            table += 1
            rendered = MarkdownIt("commonmark").enable("table").render("\n".join(lines[t.map[0] : t.map[1]]))
            add_html_table(result, rendered, table, {"line": t.map[0] + 1})
            consumed.update(range(t.map[0], t.map[1]))
        if t.type == "html_block" and "<table" in t.content.lower():
            table += 1
            add_html_table(result, t.content, table, {"line": t.map[0] + 1})
            continue
        if t.type in {"inline", "fence", "code_block", "html_block"} and t.map:
            if t.map[0] in consumed:
                continue
            loc = {"line": t.map[0] + 1, "label": f"第 {t.map[0] + 1} 行"}
            kind = "heading" if idx and tokens[idx - 1].type == "heading_open" else "paragraph"
            if kind == "heading":
                result.section = t.content
                loc["heading_level"] = len(tokens[idx - 1].markup)
            result.add(kind, t.content, loc)
            for child in t.children or []:
                if child.type != "image":
                    continue
                href = child.attrGet("src") or ""
                link = urlsplit(href)
                target = (
                    (root / unquote(link.path)).resolve()
                    if root and not link.scheme and not link.netloc
                    else None
                )
                if target and target.is_relative_to(root.resolve()) and target.is_file() and output:
                    if target.stat().st_size > 32 * 1024 * 1024:
                        result.warnings.append("关联图片过大，已保留引用")
                        continue
                    a = result.asset(
                        target.read_bytes(),
                        mimetypes.guess_type(target)[0] or "application/octet-stream",
                        output,
                        locator=loc,
                        caption=child.content,
                        source_part=href,
                    )
                    result.add("figure", child.content or "图片内容待识别", {**loc, "asset_id": a["id"]})
                else:
                    result.warnings.append("图片资源缺失或位于文件包之外，未自动下载")
    return result


def add_html_table(result, markup, tid, locator):
    try:
        trees = html.fragments_fromstring(markup)
    except (etree.ParserError, ValueError):
        result.add("paragraph", markup, locator)
        result.warnings.append("表格结构无法解析，已保留原始输出")
        return
    occupied = {}
    records = []
    row_no = 0
    for tree in trees:
        if not hasattr(tree, "xpath"):
            continue
        for row in tree.xpath(".//tr"):
            row_no += 1
            cells = []
            col = 1
            for cell in row.xpath("./th|./td"):
                while occupied.get((row_no, col)):
                    col += 1
                span = min(100, max(1, int(cell.get("colspan", "1"))))
                rowspan = min(100, max(1, int(cell.get("rowspan", "1"))))
                value = " ".join(cell.itertext()).strip()
                record = {"column": col, "span": span, "row_span": rowspan, "text": value}
                image_refs = [img.get("src") for img in cell.xpath(".//img") if img.get("src")]
                if image_refs:
                    record["image_refs"] = image_refs
                cells.append(record)
                for rr in range(row_no, row_no + rowspan):
                    for cc in range(col, col + span):
                        occupied[rr, cc] = True
                col += span
            header = bool(row.xpath('ancestor::thead') or (row.xpath('./th') and not row.xpath('./td')))
            styled = bool(row.xpath('.//h1|.//h2|.//h3|.//h4|.//h5|.//h6'))
            records.append((row_no, cells, header, styled))
    layout = max((col for _, col in occupied), default=0) == 1
    for row_no, cells, header, styled in records:
        loc = {**locator, 'table': tid, 'row': row_no, 'cells': cells,
               'label': f"{locator.get('label', '')} 表 {tid} · 第 {row_no} 行".strip()}
        origin = locator.get('origin', 'native')
        if layout:
            for c in cells:
                txt = c['text']
                result.add('heading' if styled or layout_heading(txt) else 'paragraph', txt,
                           {**loc, 'layout_table': True, 'column': 1}, origin=origin)
        else:
            result.add('table_row', ' | '.join(c['text'] for c in cells),
                       {**loc, **({'role': 'table_header'} if header else {})}, origin=origin)
