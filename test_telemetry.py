from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import app
import telemetry as t
from test_app import client


def test_prometheus_and_trace_context(client, monkeypatch):
    assert TestClient(app.app).get("/api/metrics").status_code == 401
    sink = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    monkeypatch.setattr(t,"tracer",provider.get_tracer("test"))
    trace_id = "1"*32
    headers = {"traceparent":f"00-{trace_id}-0123456789abcdef-01"}
    result = client.post("/api/incidents",data={"evidence":"ERROR private-body"},headers=headers)
    assert result.is_success
    spans = sink.get_finished_spans()
    root = spans[-1]
    assert root.name == "relay.investigation" and root.context.trace_id == int(trace_id,16)
    assert len(spans)==10 and all(s.parent.span_id==root.context.span_id for s in spans[:-1])
    assert "private-body" not in str([s.attributes for s in spans])
    run = client.get("/api/monitoring").json()["runs"][0]
    assert run["trace_id"] == trace_id and root.attributes["relay.run_id"] == run["id"]
    metrics = client.get("/api/metrics")
    assert metrics.is_success and "relay_run_seconds_bucket" in metrics.text
    assert 'category="mcp"' in metrics.text
    assert all(value not in metrics.text for value in ("private-body",trace_id,run["id"],result.json()["id"]))


def test_missing_cost_and_failures(monkeypatch):
    monkeypatch.setattr(t,"tracer",None)
    failure=t.steps.labels("mcp","query_loki","error")
    missing=t.unpriced.labels("groq")
    before=[counter._value.get() for counter in (failure,missing)]
    t.observe(dict(kind="chat",ok=False,ms=100,steps=[
        dict(category="mcp",name="query_loki",ok=False,ms=10),
        dict(category="model",name="groq",ok=True,input=10,output=5,ms=70)]))
    assert failure._value.get()==before[0]+1 and missing._value.get()==before[1]+1
