"""Numbers in prose come only from the metrics table (SPEC §2.8).

Narrative is drafted as a template with placeholders `{{m:<metric_key>}}` (optionally
`{{m:<key>|<format>}}`). `render` substitutes each from the edition's metrics and records the exact
character span it produced. `check` then scans the rendered text: every numeric token must sit inside
a metric span or match an allowed pattern (quarter labels, figure/table numbers, SPEC-style section
references). Anything else fails the build.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PLACEHOLDER = re.compile(r"\{\{m:([a-zA-Z0-9_.\-]+)(?:\|([a-z0-9_]+))?\}\}")
NUMBER = re.compile(r"(?<![A-Za-z])[$]?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|bp|mm|bn|x))?")
ALLOWED = [
    re.compile(r"\b(?:Q[1-4]\s?(?:FY)?\s?20\d\d|20\d\dQ[1-4]|FY\s?20\d\d)\b"),   # quarter / fiscal-year labels
    re.compile(r"\b(?:Figure|Table|Exhibit|Appendix|Section|Item|Rule|Form)\s+[A-Z]?\d+(?:\.\d+)*[A-Za-z]?\b"),
    re.compile(r"§\s?\d+(?:\.\d+)*"),
    re.compile(r"\b(?:S|F)-[13]\b|\b424B[1-7]\b|\b8-K\b|\b6-K\b|\b10-[KQ]\b|\b13[DG]\b|\b20-F\b"),
    re.compile(r"\bT\+\d+\b"),
]


class UnknownMetric(KeyError):
    pass


def fmt(value, style: str | None) -> str:
    if value is None:
        raise ValueError("metric value is null; prose must not cite it")
    if style == "pct":
        return f"{value * 100:.1f}%"
    if style == "pct0":
        return f"{value * 100:.0f}%"
    if style == "usd_mm":
        return f"${value / 1e6:,.1f}mm"
    if style == "usd_bn":
        return f"${value / 1e9:,.2f}bn"
    if style == "int":
        return f"{int(round(value)):,}"
    if style == "x":
        return f"{value:.2f}x"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return f"{value:,}" if isinstance(value, int) else str(value)


@dataclass
class Rendered:
    text: str
    spans: list[tuple[int, int, str]] = field(default_factory=list)   # (start, end, metric_key)


def render(template: str, metrics: dict[str, object]) -> Rendered:
    out, spans, pos = [], [], 0
    length = 0
    for m in PLACEHOLDER.finditer(template):
        lit = template[pos:m.start()]
        out.append(lit)
        length += len(lit)
        key, style = m.group(1), m.group(2)
        if key not in metrics:
            raise UnknownMetric(key)
        s = fmt(metrics[key], style)
        spans.append((length, length + len(s), key))
        out.append(s)
        length += len(s)
        pos = m.end()
    out.append(template[pos:])
    text = "".join(out)
    if "{{" in text or "}}" in text:
        raise ValueError(f"malformed or unrendered placeholder near: {text[text.find('{{') - 20:text.find('{{') + 40]!r}")
    return Rendered(text, spans)


@dataclass(frozen=True)
class Violation:
    token: str
    offset: int
    context: str


def check(r: Rendered) -> list[Violation]:
    allowed: list[tuple[int, int]] = [(a, b) for a, b, _ in r.spans]
    for pat in ALLOWED:
        allowed += [(m.start(), m.end()) for m in pat.finditer(r.text)]
    out = []
    for m in NUMBER.finditer(r.text):
        a, b = m.start(), m.end()
        if not any(x <= a and b <= y for x, y in allowed):
            out.append(Violation(m.group(0), a, r.text[max(0, a - 30):b + 30].replace("\n", " ")))
    return out
