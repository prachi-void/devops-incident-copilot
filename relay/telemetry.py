"""Aggregate metrics and optional OTLP traces derived from Relay's sanitized run records."""
import logging
import os
from contextvars import ContextVar
from datetime import datetime

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

registry = CollectorRegistry()
runs = Counter("relay_runs", "Completed workflow runs", ["kind", "outcome"], registry=registry)
duration = Histogram("relay_run_seconds", "Workflow latency", ["kind"], registry=registry,
                     buckets=(.1, .25, .5, 1, 2, 5, 10, 20, 30, 60, 120))
steps = Counter("relay_steps", "Workflow steps", ["category", "name", "outcome"], registry=registry)
latency = Histogram("relay_step_seconds", "Step latency including model generation",
                    ["category", "name"], registry=registry, buckets=(.01,.05,.1,.5,1,2,5,10,30,60))
tokens = Counter("relay_tokens", "Reported token counts", ["provider", "direction"], registry=registry)
cost = Counter("relay_cost_usd", "Estimated cost of priced calls only", ["provider"], registry=registry)
unpriced = Counter("relay_unpriced_calls", "Calls without cost estimates", ["provider"], registry=registry)
replay = Gauge("relay_replay_accuracy", "Latest replay signature accuracy", ["suite"], registry=registry)
exports = Counter("relay_langsmith_exports", "LangSmith delivery attempts", ["outcome"], registry=registry)
# Publish zeroes before the first failure so rates include that first event.
for kind in ("investigation", "chat"):
    for result in ("ok", "error"):
        runs.labels(kind, result)
for tool in ("search_logs", "lookup_change", "query_loki", "commit_diff", "search_runbooks", "kubernetes_logs", "github_commit"):
    for result in ("ok", "error"):
        steps.labels("mcp", tool, result)

parent = ContextVar("relay_parent", default=None)


def create_tracer():
    endpoint = os.getenv("RELAY_OTLP_TRACES_URL")
    if not endpoint:
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    provider = TracerProvider(resource=Resource({"service.name": "relay"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=5)))
    return provider.get_tracer("relay")


tracer = create_tracer()


def snapshot():
    return generate_latest(registry)


def outcome(ok):
    return "ok" if ok else "error"


def observe(run):
    kind = run["kind"]
    runs.labels(kind, outcome(run["ok"])).inc()
    duration.labels(kind).observe(run["ms"]/1000)
    for step in run["steps"]:
        category = step["category"]
        name = step.get("role", step["name"])
        steps.labels(category, name, outcome(step["ok"])).inc()
        latency.labels(category, name).observe(step["ms"]/1000)
        if category == "model":
            provider = step["name"]
            for direction in ("input", "output"):
                if direction in step:
                    tokens.labels(provider, direction).inc(step[direction])
            if "usd" in step:
                cost.labels(provider).inc(step["usd"])
            else:
                unpriced.labels(provider).inc()
    if tracer:
        trace_run(run)


def trace_run(run):
    from opentelemetry.trace import StatusCode, set_span_in_context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    context = TraceContextTextMapPropagator().extract({"traceparent": parent.get() or ""})
    start = int(datetime.fromisoformat(run["started"]).timestamp()*1e9)
    end = start + int(run["ms"]*1e6)
    root = tracer.start_span("relay."+run["kind"], context=context, start_time=start,
                             attributes={"relay.run_id":run["id"], "relay.ok":run["ok"]})
    try:
        run["trace_id"] = format(root.get_span_context().trace_id, "032x")
        if not run["ok"]:
            root.set_status(StatusCode.ERROR)
        for step in run["steps"]:
            begin = min(end, start + int(step["offset"]*1e6))
            attrs = {"relay."+k:step[k] for k in ("role","ok","input","output","usd") if k in step}
            child = tracer.start_span(step["category"]+"."+step["name"], start_time=begin,
                                      context=set_span_in_context(root), attributes=attrs)
            if not step["ok"]:
                child.set_status(StatusCode.ERROR)
            child.end(end_time=min(end, begin + int(step["ms"]*1e6)))
    finally:
        root.end(end_time=end)


def publish(run):
    try:
        observe(run)
    except Exception:
        logging.warning("Could not export Relay metrics or spans")
