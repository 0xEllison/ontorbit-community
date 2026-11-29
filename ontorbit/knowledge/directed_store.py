"""Local PDF layout and page reads extracted from the Ontorbit PageIndex adapter."""
from pathlib import Path
from threading import Lock
from ontorbit.errors import DomainError

pdf_lock = Lock()
MAX_PAGES = 1500
INGESTION_MAX_PAGES = MAX_PAGES
INGESTION_MAX_TEXT = 6_000_000
WINDOW_PAGES = 150


def pdf_pages(path, *, max_pages=MAX_PAGES, max_text=300000, allow_empty=False):
    import pypdfium2 as pdfium

    max_pages = min(max_pages, INGESTION_MAX_PAGES)
    max_text = min(max_text, INGESTION_MAX_TEXT)
    result = []
    chars = 0
    with pdf_lock, pdfium.PdfDocument(str(path)) as pdf:
        if not 0 < len(pdf) <= max_pages:
            raise DomainError(
                "directed_page_budget", f"本轮定向阅读仅支持1–{max_pages}页阅读PDF；未发送模型请求", 422
            )
        for index in range(len(pdf)):
            page = pdf[index]
            text = page.get_textpage()
            try:
                markdown = text.get_text_range()
                chars += len(markdown)
                if chars > max_text:
                    raise DomainError("directed_text_budget", "阅读文字超过本轮预算；未发送模型请求", 422)
                result.append({"page_index": index + 1, "markdown": markdown})
            finally:
                text.close()
                page.close()
    if not allow_empty and not any(p["markdown"].strip() for p in result):
        raise DomainError("directed_no_text", "阅读PDF没有可用文字，仍待OCR；未发送模型请求", 422)
    return result


def _layout_tree(pdf, page_count, offset=0):
    from pageindex.flash import page_index_flash

    tree = page_index_flash(str(pdf), summary=False, optimize=False).get('structure', [])
    stack = list(tree)
    while stack:
        node = stack.pop()
        start, end = node.get('start_index'), node.get('end_index')
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= page_count:
            raise DomainError('sdk_page_scope', 'SDK目录页码不属于当前阅读版')
        node['start_index'], node['end_index'] = start + offset, end + offset
        stack.extend(node.get('nodes') or [])
    return tree


def _window_tree(pdf, page_count):
    from tempfile import TemporaryDirectory
    from pypdf import PdfReader, PdfWriter

    tree = []
    with TemporaryDirectory(dir=Path(pdf).parent) as tmp, PdfReader(pdf) as reader:
        if len(reader.pages) != page_count:
            raise DomainError('sdk_page_scope', 'SDK目录页数与阅读版不一致')
        path = Path(tmp) / 'window.pdf'
        for offset in range(0, page_count, WINDOW_PAGES):
            end = min(offset + WINDOW_PAGES, page_count)
            with PdfWriter() as writer:
                writer.append(reader, pages=(offset, end))
                writer.write(path)
            children = _layout_tree(path, end - offset, offset)
            group = {'title': f'第 {offset + 1}–{end} 页', 'start_index': offset + 1, 'end_index': end}
            if children:
                group['nodes'] = children
            tree.append(group)
    return tree
