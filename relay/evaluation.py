"""Labelled, offline workflow replays. No writes to incident history."""
import re
from datetime import datetime, timezone
from threading import Lock
from time import perf_counter

from fastapi import HTTPException
from langsmith import tracing_context

from relay import telemetry
from relay.observability import save
from relay.triage import workflow

CASES = [
    ("billing", "HikariPool-1 timeout, active connections: 5/5", "Database connection pool exhaustion","RB-001"),
    ("worker", "last termination reason: OOMKilled; memory limit reached", "Container memory exhaustion","RB-002"),
    ("search", "Warning ErrImagePull for container image search:v3", "Container image pull failure","RB-003"),
    ("orders", "CrashLoopBackOff after repeated exits", "Repeated container crashes","RB-004"),
    ("basket", "RedisConnectionException: Connection refused", "Dependency connection refused","RB-005"),
    ("gateway", "HTTP 503 upstream unavailable", "Elevated HTTP errors","RB-006"),
    ("queue", "request timed out after 4 seconds", "Request latency or timeout","RB-007"),
    ("other", "opaque event XZ-98", "Unclassified signal",None),
]
lock=Lock()


def evaluate(path):
    if not lock.acquire(blocking=False):
        raise HTTPException(409,"Replay already in progress.")
    try:
        cases=[]
        with tracing_context(enabled=False):
            for service,raw,expected,target in CASES:
                start=perf_counter()
                result=workflow.invoke(dict(service=service,raw=raw,live=False))
                lookup=next(t for t in result["tools"] if t["tool"]=="search_runbooks")
                refs=re.findall(r"^\[((?:RB|DOC)-[\w]+) · p\.",lookup["output"],re.M)[:3]
                rank=refs.index(target)+1 if target in refs else None
                cases.append(dict(service=service,expected=expected,actual=result["signature"],
                                  target=target,rank=rank,refs=refs,tools_ok=all(t["ok"] for t in result["tools"]),
                                  ms=round((perf_counter()-start)*1000)))
        relevant=[c for c in cases if c["target"]]
        report=dict(created=datetime.now(timezone.utc).isoformat(),cases=cases,
                    accuracy=sum(c["actual"]==c["expected"] for c in cases)/len(cases),
                    recall=sum(bool(c["rank"]) for c in relevant)/len(relevant),
                    mrr=sum(1/c["rank"] for c in relevant if c["rank"])/len(relevant))
        save(path,"evaluation",report)
        telemetry.replay.labels("offline").set(report["accuracy"])
        return report
    finally:
        lock.release()
