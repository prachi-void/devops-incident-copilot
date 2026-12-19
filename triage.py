import re
from observability import measured
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

# Signature, incident label, hypothesis, diagnostic checks, simulated proposal.
BOOK = [
    (r"HikariPool|connection pool (exhaust|timeout)", "Database connection pool exhaustion",
     "Requests timed out waiting for database connections. Pool capacity, slow queries and leaked connections are possible causes.",
     ["Compare active connections with the pool limit.", "Check database capacity and slow queries.", "Compare pool settings with the last healthy release."],
     "Review restoring the previous pool configuration after capacity checks."),
    (r"OOMKilled|OutOfMemoryError|out of memory", "Container memory exhaustion",
     "Memory pressure may have terminated the process. Check the container limit and node pressure before attributing it to a leak.",
     ["Compare peak working set with the memory limit.", "Inspect prior container termination and node events.", "Compare allocations across releases."],
     "Prepare a memory limit adjustment only if capacity and usage justify it."),
    (r"ImagePullBackOff|ErrImagePull", "Container image pull failure",
     "The workload could not fetch its image. The image reference or registry access may be incorrect.",
     ["Read pod events for the registry response.", "Verify the image digest and pull permissions."],
     "Review a return to the last verified image digest."),
    (r"CrashLoopBackOff", "Repeated container crashes",
     "The container repeatedly exits. The restart state alone does not explain why.",
     ["Inspect the previous container logs and exit code.", "Compare startup probes and required settings with the healthy revision."],
     "Review reverting the latest deployment if the failure began with that revision."),
    (r"RedisConnection|connection refused|ECONNREFUSED", "Dependency connection refused",
     "The client could not establish a connection to a dependency. The listener, endpoint or network path may be unavailable.",
     ["Verify dependency health and endpoints.", "Compare service ports and recent configuration changes."],
     "Review restoring the last healthy dependency endpoint."),
    (r"HighErrorRate|HTTP[/\d.]* 5\d\d|5xx|bad gateway", "Elevated HTTP errors",
     "Requests are failing. The available signal does not isolate the failing component.",
     ["Compare errors across routes and upstream services.", "Inspect dependency health and deployment history."],
     "Prepare a rollback review only if the failing release is isolated."),
    (r"latency|timeout|timed out", "Request latency or timeout",
     "Slow responses may originate in the service or an upstream dependency.",
     ["Compare latency across dependencies.", "Check request volume and resource saturation."],
     "Review a scoped capacity change after identifying the bottleneck."),
    (r".*", "Unclassified signal", "There is insufficient evidence to identify the failure.",
     ["Collect the first error and surrounding logs.", "Check service health and recent changes."], "")
]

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
