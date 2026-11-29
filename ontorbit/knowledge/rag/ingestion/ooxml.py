"""Shared OOXML names and text extraction for current Office adapters."""

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
W = "{" + NS["w"] + "}"
MAX_EXPANDED = 250 * 1024 * 1024


def text_of(node):
    parts = []
    for el in node.iter():
        if el.tag == W + "t":
            parts.append(el.text or "")
        elif el.tag in (W + "tab", W + "br"):
            parts.append(" " if el.tag == W + "tab" else "\n")
    return "".join(parts).strip()
