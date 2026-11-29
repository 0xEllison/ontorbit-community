"""Choose verbatim document excerpts for source-grounded modelling and extraction."""

import re


def evidence_window(body, limit=600, fields=()):
    best, center = -1, 0
    for match in re.finditer(r"[^。！？!?\n]+[。！？!?]?", body):
        line = match[0].strip()
        if not line:
            continue
        if len(line) > limit:
            # Long OCR paragraphs may contain a whole page on one line.
            spans = [(i, line[i : i + limit]) for i in range(0, len(line), max(1, limit // 2))]
        else:
            spans = [(0, line)]
        for offset, span in spans:
            literals = re.findall(r"`[^`\n]+`|“[^”\n]+”|\"[^\"\n]+\"", span)
            labels = re.findall(r"[^，。；;：:\n]{1,30}[:：]\s*\S", span)
            score = 3 * min(5, len(literals)) + 2 * min(5, len(labels))
            score += min(4, len(re.findall(r"[;；]|\d{2,}", span)))
            score += 3 * sum(name in span for name in fields)
            score += int(bool(re.search(r"规定|指定|固定|应当|须|为|是|requires?\b|is\b", span, re.I)))
            if len(span) < 12 or re.search(r"[？?]$|待讨论|待定|to be determined", span, re.I):
                score -= 5
            if score > best:
                best = score
                center = match.start() + len(match[0]) - len(match[0].lstrip()) + offset + len(span) // 2
    start = min(max(0, center - limit // 2), max(0, len(body) - limit))
    return best, body[start : start + limit]


def modelling_sources(rows, hits, limit=10):
    """Include explicit values, search matches and positions across the document."""
    ranked = sorted(rows, key=lambda r: evidence_window(r["body"])[0], reverse=True)
    count = min(len(rows), 5)
    spread = [rows[round(i * (len(rows) - 1) / max(1, count - 1))] for i in range(count)]
    selected = {}
    for row in [*ranked[:4], *hits[:3], *spread, *ranked]:
        selected.setdefault(row["id"], row)
        if len(selected) == limit:
            break
    return list(selected.values())
