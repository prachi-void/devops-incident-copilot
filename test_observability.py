import httpx
import groq_provider
import observability
from test_app import client


def test_trace_content_and_usage(client,monkeypatch):
    monkeypatch.setattr(groq_provider,"_key","dummy")
    monkeypatch.setenv("RELAY_GROQ_INPUT_PER_MILLION","1")
    monkeypatch.setenv("RELAY_GROQ_OUTPUT_PER_MILLION","2")
    def mock(url,**kwargs):
        return httpx.Response(200,request=httpx.Request("POST",url),
                              json={"choices":[{"message":{"content":"private-reply"}}],
                                    "usage":{"prompt_tokens":100,"completion_tokens":50}})
    monkeypatch.setattr(httpx,"post",mock)
    item=client.post("/api/incidents",data={"evidence":"ERROR OOMKilled private-log"}).json()
    path="/api/incidents/"+item["id"]+"/chat"
    assert client.post(path,json={"question":"private-question","groq":True}).is_success
    response=client.get("/api/monitoring")
    assert "private-" not in response.text
    data=response.json()
    assert data["summary"]["input"]==100 and data["summary"]["usd"]==.0002
    assert data["summary"]["calls"]==3 and data["summary"]["errors"]==0
    assert data["usage"][item["id"]]==dict(tokens=150,usd=.0002,calls=1,reported=1)
    assert len(data["runs"][-1]["steps"])==9
    assert data["runs"][0]["incident"]==item["id"]
    monkeypatch.setattr(groq_provider,"_key","")
    assert client.post(path,json={"question":"test","groq":True}).status_code==409
    assert client.get("/api/monitoring").json()["summary"]["failed"]==1


def test_replay_isolated(client):
    report=client.post("/api/evaluations").json()
    assert len(report["cases"])==8 and report["accuracy"]==1
    assert report["recall"]==1 and report["mrr"]==1
    assert client.get("/api/incidents").json()==[]
    metrics=client.get("/api/monitoring").json()
    assert metrics["runs"]==[] and metrics["evaluations"]==[report]


def test_export_allowlist(client,monkeypatch):
    sent=[]
    class Sink:
        def __init__(self,**kwargs): pass
        def create_run(self,**kwargs): sent.append(kwargs)
    monkeypatch.setattr(observability,"Client",Sink)
    monkeypatch.setenv("RELAY_LANGSMITH","1")
    monkeypatch.setenv("LANGSMITH_API_KEY","dummy")
    client.post("/api/incidents",data={"evidence":"nonpublic data"})
    observability.sender.submit(lambda:None).result(timeout=5)
    assert len(sent)==1 and "nonpublic" not in str(sent)
