import re
from observability import measured
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

from runbooks import BOOK

class State(TypedDict, total=False):
    live: bool
    tools: list[dict]
    raw: str
    service: str
    priority: str
    signature: str
    suspected_commit: str | None
    blast_radius: list[str] | None
    findings: list[str]
    hypothesis: str
    checks: list[str]
    proposal: str
    review: str
    index: int

def clean(value):
    value = re.sub(r"gsk_[a-zA-Z0-9_-]{12,}", "[REDACTED]", value)
    value = re.sub(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|$)", "[REDACTED]", value)
    value = re.sub(r"(?i)(://)[^/\s@]+@", r"\1[REDACTED]@", value)
    return re.sub(r"""(?im)(["']?[\w-]{0,60}(?:password|passwd|token|authorization|secret|api[_-]?key|cookie)["']?[ \t]*[=:][ \t]*).+$""", r"\1[REDACTED]", value)

def route(s):
    match = re.search(r"(?i)\bservice\s*[=:]\s*([\w.-]+)|\b([\w-]+-service)\b", s["raw"])
    service = s.get("service") or (match.group(1) or match.group(2) if match else "unknown")
    return {"service": service, "priority": s.get("priority") or "Unrated"}

def gather_tools(s):
    import asyncio
    from incident_tools import collect
    tools = asyncio.run(collect(s["raw"],s["service"],s.get("live",False)))
    more = [t["output"] for t in tools if t["tool"]=="query_loki" and t["ok"]]
    return {"tools":tools, "raw":"\n".join([s["raw"],*more])}

def investigate(s):
    raw = s["raw"]
    i = next(i for i, row in enumerate(BOOK) if re.search(row[0], raw, re.I))
    pattern, label, hypothesis, *_ = BOOK[i]
    if i == 0:
        change = re.search(r"maximumPoolSize changed from (\d+) to (\d+)", raw, re.I)
        if change and int(change[1]) > int(change[2]) and f"active connections: {change[2]}/{change[2]}" in raw:
            hypothesis = (f"The pool reached its new limit of {change[2]} connections after a reduction from "
                          f"{change[1]}. The smaller pool may explain the timeouts. Check query duration "
                          "and database capacity before changing it.")
    lines = [x.strip()[:500] for x in raw.splitlines() if x.strip()]
    hits = [x for x in lines if re.search(pattern + r"|error|warn|deploy|commit|change|exception|limit", x, re.I)]
    commit = re.search(r"(?i)suspected_commit[=: ]+([a-f0-9]{7,40})\b", raw)
    return dict(index=i, signature=label, hypothesis=hypothesis,
                suspected_commit=commit[1] if commit else None, blast_radius=None,
                findings=list(dict.fromkeys(hits or lines))[:15])

def retrieve(s):
    return dict(checks=BOOK[s["index"]][3], proposal=BOOK[s["index"]][4])

def critique(s):
    # Only static checklist proposals can enter the simulator.
    return {"review": "Manual review required" if s["proposal"] and s["service"] != "unknown" else "Insufficient evidence"}

def recommend(s):
    return {"proposal": s["proposal"] if s["review"] == "Manual review required" else ""}

graph = StateGraph(State)
graph.add_sequence([measured(fn) for fn in (route, gather_tools, investigate, retrieve, critique, recommend)])
graph.add_edge(START, "route")
graph.add_edge("recommend", END)
workflow = graph.compile()
