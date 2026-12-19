import json
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from relay.ml import inference
from relay.observability import measured
from relay.runbooks import BOOK


class State(TypedDict, total=False):
    allow_adapters: bool
    advice: dict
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
    value = re.sub(r"https://hooks\.slack\.com/services/[^\s]+|(?:github_pat_|gh[pousr]_)[\w-]{16,}", "[REDACTED]", value)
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

    from relay.incident_tools import collect
    tools = asyncio.run(collect(s["raw"],s["service"],s.get("live",False)))
    more = [t["output"] for t in tools if t["tool"] in ("query_loki","kubernetes_logs") and t["ok"]]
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
    commit = re.search(r"(?i)\b(?:commit|suspected_commit)[=: ]+([a-f0-9]{7,40})\b", raw)
    advice={}
    if s.get("allow_adapters"):
        parsed=inference.advise("a","service="+s["service"]+"\n"+raw[:2200])
        if parsed and parsed["service"]==s["service"]:
            advice["normalizer"]=parsed["error_signature"]
            if i==len(BOOK)-1:
                i=next(n for n,row in enumerate(BOOK) if row[1]==parsed["error_signature"])
                label,hypothesis=BOOK[i][1:3]
    return dict(index=i, signature=label, hypothesis=hypothesis,advice=advice,
                suspected_commit=commit[1] if commit else None, blast_radius=None,
                findings=list(dict.fromkeys(hits or lines))[:15])

def retrieve(s):
    return dict(checks=BOOK[s["index"]][3], proposal=BOOK[s["index"]][4])

def critique(s):
    # Only static checklist proposals can enter the simulator.
    review="Manual review required" if s["proposal"] and s["service"] != "unknown" else "Insufficient evidence"
    advice=dict(s.get("advice",{}))
    if s.get("allow_adapters") and s["proposal"]:
        plan=dict(service=s["service"],incident=s["signature"],action=s["proposal"],
                  scope="one workload",prechecks=s["checks"],checks_passed=False,
                  rollback=None,approved_procedure=False,evidence="unverified",environment="simulation")
        verdict=inference.advise("b",json.dumps(plan))
        if verdict:
            # A checklist is not an approved patch. Never accept a permissive prediction.
            if verdict["decision"]=="PASS":
                review="Incomplete plan · operator review required"
                advice["verifier"]="Rejected unsupported PASS"
            else:
                advice["verifier"]=verdict["decision"]
                review="Verifier requested "+verdict["decision"]
    return {"review":review,"advice":advice}

def recommend(s):
    return {"proposal": s["proposal"] if s["review"] == "Manual review required" else ""}

graph = StateGraph(State)
graph.add_sequence([measured(fn) for fn in (route, gather_tools, investigate, retrieve, critique, recommend)])
graph.add_edge(START, "route")
graph.add_edge("recommend", END)
workflow = graph.compile()
