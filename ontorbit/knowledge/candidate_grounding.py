"""Conservative, deterministic grounding; no model/network/SQL or formula execution."""

from decimal import Decimal
import re
import unicodedata
from ontorbit.contracts.values import canonical
from ontorbit.errors import DomainError

BASIS = {
    "requested": ("申请", "申报", "请求", "requested"),
    "approved": ("批准", "批复", "核准", "核定", "获批", "approved"),
    "planned": ("计划", "目标", "planned"),
    "forecast": ("预测", "forecast"),
    "requirement": ("要求", "需求", "requirement"),
}
NUMBER = re.compile(r"(?<![\d.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?")
UNKNOWN = ("未知", "待定", "不详", "无法辨认", "未记载", "未明确", "未提供")


def norm(text):
    return unicodedata.normalize("NFKC", str(text))


def labels(prop):
    name = norm(prop.name)
    values = [name]
    if name.endswith("名称") and len(name) > 2:
        values.append(name[:-2])
    if prop.basis in BASIS:
        values.extend(BASIS[prop.basis])
    return tuple(values)


def explicit_name_property(obj):
    """Optional name hint, not a parser or new requirement for free-text identity."""
    names = [p for p in obj.properties if p.type == 'text' and
             (p.id == 'name' or p.name in {'名称', obj.name + '名称'})]
    return names[0] if len(names) == 1 else None


def label_matches(prop, text):
    text = norm(text)
    if not any(label.lower() in text.lower() for label in labels(prop)):
        return False
    if prop.basis in BASIS:
        return any(word.lower() in text.lower() for word in BASIS[prop.basis]) and not re.search(
            r"(?:尚未|未|没有|待)\s*(?:批准|批复|核准|获批)", text
        )
    return True


def amount(prop, token, context):
    value = Decimal(token.replace(",", ""))
    text = norm(context)
    if prop.currency == "CNY" and re.search(r"美元|USD|\$|欧元|EUR|€", text, re.I):
        return None
    if prop.currency == "USD" and re.search(r"人民币|CNY|万元|亿元|欧元|EUR|€", text, re.I):
        return None
    if prop.currency == "EUR" and re.search(r"人民币|CNY|万元|亿元|美元|USD|\$", text, re.I):
        return None
    if prop.unit in {"yuan", "元", "CNY", "万元", "亿元", "wan_yuan"} or prop.currency == "CNY":
        source = (
            Decimal(100000000)
            if "亿元" in text
            else Decimal(10000)
            if "万元" in text
            else Decimal(1)
            if re.search(r"元|CNY|人民币", text, re.I)
            else None
        )
        if source is None:
            return None
        target = (
            Decimal(10000)
            if prop.unit in {"万元", "wan_yuan"}
            else Decimal(100000000)
            if prop.unit == "亿元"
            else Decimal(1)
        )
        value = value * source / target
    elif prop.unit and prop.unit.lower() not in text.lower():
        return None
    try:
        return canonical(
            prop,
            int(value)
            if prop.type == "integer" and value == value.to_integral_value()
            else format(value, "f"),
        )
    except DomainError:
        return None


def scalar_values(prop, text, *, header=None):
    literal = str(text).strip()
    text = norm(text)
    found = set()
    if header is not None:
        if not label_matches(prop, header):
            return found
        if prop.type == 'text':
            return {canonical(prop, literal)} if literal else found
        if prop.type == 'boolean':
            # A labelled column supplies the field; only explicit cell values
            # supply truth. "尚未确认" is not false, nor is an empty cell.
            value = text.strip().casefold()
            if value in {'是', 'true', '1'}:found.add(True)
            elif value in {'否', 'false', '0'}:found.add(False)
            return found
    if prop.type in {"decimal", "integer"}:
        if "=" in text:
            return found  # Never evaluate formulas or guess their result.
        for number in NUMBER.finditer(text):
            prefix = text[max(0, number.start() - 65) : number.start()]
            if header is None:
                matches = [
                    (prefix.lower().rfind(label.lower()), label)
                    for label in labels(prop)
                    if label.lower() in prefix.lower()
                ]
                if not matches:
                    continue
                position, label = max(matches)
                between = prefix[position + len(label) :]
                if (
                    len(between) > 24
                    or NUMBER.search(between)
                    or any(word in between for word in UNKNOWN)
                    or not label_matches(prop, prefix[position:])
                ):
                    continue
                suffix = re.match(
                    r"\s*(?:亿元|万元|元|CNY|人民币|kg|KG|吨|米|%|USD|EUR)", text[number.end() :]
                )
                context = prefix[position:] + number.group() + (suffix.group() if suffix else "")
            else:
                if not label_matches(prop, header):
                    continue
                context = header + " " + text
            value = amount(prop, number.group(), context)
            if value is not None:
                found.add(value)
    elif prop.type == "boolean":
        name = norm(prop.name)
        position = text.find(name)
        if position >= 0:
            tail = re.split(r"[；;。\n,，]", text[position + len(name) : position + len(name) + 20])[0].strip(
                " :：|"
            )
            if any(word in tail for word in UNKNOWN):
                return found
            if re.match(r"(?:否|不是|false|False|未|无|0)(?:\b|\s|[。；,，]|$)", tail):
                found.add(False)
            elif re.match(r"(?:是|true|True|已|有|1)(?:\b|\s|[。；,，]|$)", tail):
                found.add(True)
        elif (
            not any(w in text for w in (*UNKNOWN, "是否"))
            and name.startswith("已")
            and name.replace("已", "未", 1) in text
        ):
            found.add(False)
    elif prop.type == "date":
        if header is not None or label_matches(prop, text):
            for year, month, day in re.findall(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})日?", text):
                try:
                    found.add(canonical(prop, f"{int(year):04}-{int(month):02}-{int(day):02}"))
                except DomainError:
                    pass
    elif prop.type == "datetime":
        if header is not None or label_matches(prop, text):
            for value in re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})", text):
                try:
                    found.add(canonical(prop, value))
                except DomainError:
                    pass
    return found


def table_values(prop, citations):
    found = set()
    for header in citations:
        unit = header["unit"]
        locator = unit["locator"]
        if not locator.get("table"):
            continue
        for cell in locator.get("cells", []):
            heading = cell.get("text", "")
            if heading not in header["quote"] or not label_matches(prop, heading):
                continue
            for row in citations:
                other = row["unit"]["locator"]
                if (
                    row["file_id"] != header["file_id"]
                    or other.get("table") != locator.get("table")
                    or other.get("sheet") != locator.get("sheet")
                    or other.get("row") == locator.get("row")
                ):
                    continue
                value_cell = next(
                    (c for c in other.get("cells", []) if c.get("column") == cell.get("column")), None
                )
                if not value_cell or value_cell.get("formula") and value_cell.get("cached") is None:
                    continue
                value = value_cell.get("text", "")
                if value not in row["quote"]:
                    continue
                found.update(scalar_values(prop, value, header=heading))
    return found


def validate(prop, value, citations, *, name_property=False):
    if prop.source_policy.authority == "system":
        raise DomainError("source_authority", "文件候选不能登记系统权威字段")
    if prop.type == "text":
        if name_property and any(c['unit']['kind'] == 'heading' and c['quote'].strip() == value
                                 for c in citations):
            return  # A literal section title can name a proposed object; it is not an adopted identity.
        if value not in table_values(prop, citations) and not any(
            value in citation["quote"] and label_matches(prop, citation["quote"]) for citation in citations
        ):
            raise DomainError("candidate_ungrounded", f"“{prop.name}”文字缺少逐字且口径明确的原文")
        return
    values = set()
    for citation in citations:
        quote = citation["quote"]
        if prop.type in {"date", "datetime"}:
            # Another labelled date on the same line is not evidence for this field.
            for clause in re.split(r"[。；;，,！？\n]", quote):
                found = scalar_values(prop, clause)
                if len(found) == 1:
                    values.update(found)
        else:
            values.update(scalar_values(prop, quote))
    values.update(table_values(prop, citations))
    if value not in values:
        raise DomainError(
            "candidate_ungrounded", f"“{prop.name}”值/单位/申请批准口径未得到所列原文支持，未生成提案"
        )
