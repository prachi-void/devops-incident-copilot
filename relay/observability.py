"""Content-free run records. No log text, prompts, tool responses or API keys."""
import json
import logging
import math
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from time import perf_counter

from langsmith import Client, tracing_context

from relay import telemetry

active = ContextVar("relay_trace", default=None)
sender = ThreadPoolExecutor(max_workers=1)
export_state = "Waiting for first run"


def enabled():
    return os.getenv("RELAY_LANGSMITH") == "1" and bool(os.getenv("LANGSMITH_API_KEY"))


def export(run):
    global export_state
    try:
        client = Client(auto_batch_tracing=False)
        client.create_run(name="relay."+run["kind"], inputs={"incident":run["incident"]},
                          run_type="chain", id=run["id"], start_time=run["started"],
                          end_time=run["finished"], project_name=os.getenv("LANGSMITH_PROJECT","relay"),
                          outputs={"duration_ms":run["ms"],"steps":run["steps"],"trace_id":run.get("trace_id")},
                          error=None if run["ok"] else "Run failed")
        export_state = "Sent"
        telemetry.exports.labels("ok").inc()
    except Exception:
        export_state = "Export failed"
        telemetry.exports.labels("error").inc()


def save(path,kind,value):
    with closing(sqlite3.connect(path,timeout=5)) as db, db:
        db.execute("create table if not exists monitoring(kind text,data text)")
        db.execute("insert into monitoring values(?,?)",(kind,json.dumps(value)))
        db.execute("""delete from monitoring where kind=? and rowid not in
                   (select rowid from monitoring where kind=? order by rowid desc limit ?)""",
                   (kind,kind,20 if kind=="evaluation" else 500))


def tracked(kind, database):
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args,**kwargs):
            start=perf_counter()
            run=dict(id=str(uuid.uuid4()),kind=kind,incident=None,steps=[],ok=False,
                     started=datetime.now(timezone.utc).isoformat())
            token=active.set((start,run))
            try:
                # Disable automatic export of LangGraph state, even if enabled globally.
                with tracing_context(enabled=False):
                    result=fn(*args,**kwargs)
                run.update(ok=True,incident=result["id"])
                return result
            finally:
                active.reset(token)
                run.update(ms=round(1000*(perf_counter()-start),2),
                           finished=datetime.now(timezone.utc).isoformat())
                if run["steps"] or not run["ok"]:
                    telemetry.publish(run)
                    try:
                        save(database(),"run",run)
                        if enabled():
                            sender.submit(export,run)
                    except Exception:
                        logging.warning("Relay could not record telemetry")
        return wrapper
    return decorate


@contextmanager
def span(name,category="node"):
    step=dict(name=name,category=category,ok=False)
    current=active.get()
    if not current:
        yield step
        return
    start=perf_counter()
    step["offset"]=round((start-current[0])*1000,2)
    current[1]["steps"].append(step)
    try:
        yield step
        step["ok"]=True
    finally:
        step["ms"]=round(1000*(perf_counter()-start),2)


def measured(fn):
    @wraps(fn)
    def wrapper(*args,**kwargs):
        with span(fn.__name__):
            return fn(*args,**kwargs)
    return wrapper


def tool(name,ms,ok):
    current=active.get()
    if current:
        offset=max(0,round(1000*(perf_counter()-current[0])-ms,2))
        current[1]["steps"].append(dict(name=name,ms=ms,ok=ok,category="mcp",offset=offset))


def inference(provider):
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args,**kwargs):
            with span(provider,"model") as step:
                return fn(*args,**kwargs)
        return wrapper
    return decorate


def usage(payload):
    current=active.get()
    if not current:
        return
    step=current[1]["steps"][-1]
    counts=payload.get("usage") or {}
    n,m=counts.get("prompt_tokens"),counts.get("completion_tokens")
    if type(n) is int and type(m) is int and min(n,m)>=0:
        step.update(input=n,output=m)
        try:
            rates=[float(os.environ[f"RELAY_{step['name'].upper()}_{side}_PER_MILLION"])
                   for side in ("INPUT","OUTPUT")]
            cost=(rates[0]*n+rates[1]*m)/1e6
            if math.isfinite(cost) and min(rates)>=0:
                step["usd"]=cost
        except (KeyError,ValueError):
            pass


def dashboard(path):
    with closing(sqlite3.connect(path)) as db:
        rows=[]
        if db.execute("select 1 from sqlite_master where name='monitoring'").fetchone():
            rows=db.execute("select kind,data from monitoring order by rowid desc").fetchall()
    runs=[json.loads(v) for k,v in rows if k=="run"]
    evaluations=[json.loads(v) for k,v in rows if k=="evaluation"]
    steps=[s for r in runs for s in r["steps"]]
    tools=[s for s in steps if s["category"]=="mcp"]
    models=[s for s in steps if s["category"]=="model"]
    def p95(values):
        return sorted(values)[math.ceil(.95*len(values))-1] if values else None
    summary=dict(runs=len(runs),failed=sum(not r["ok"] for r in runs),
                 p95=p95([r["ms"] for r in runs if r["kind"]=="investigation"]),
                 calls=len(tools),errors=sum(not s["ok"] for s in tools),
                 model_p95=p95([s["ms"] for s in models]),models=len(models),
                 input=sum(s.get("input",0) for s in models),
                 output=sum(s.get("output",0) for s in models),
                 reported=sum("input" in s for s in models),
                 usd=sum(s["usd"] for s in models) if models and all("usd" in s for s in models) else None)
    totals={}
    for run in runs:
        for step in run["steps"]:
            if step["category"]!="model" or not run["incident"]:
                continue
            entry=totals.setdefault(run["incident"],dict(calls=0,reported=0,tokens=0,usd=0))
            entry["calls"]+=1
            entry["reported"]+=int("input" in step)
            entry["tokens"]+=step.get("input",0)+step.get("output",0)
            entry["usd"]=entry["usd"]+step["usd"] if "usd" in step and entry["usd"] is not None else None
    return dict(summary=summary,runs=runs,evaluations=evaluations,usage=totals,
                langsmith=export_state if enabled() else "Off")
