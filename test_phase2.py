import httpx
import pytest
import groq_provider as groq
from test_app import client


@pytest.mark.parametrize("case,failed,expected",[
    ("pool",7,"Database"),("memory",4,"Container"),("redis",12,"Dependency"),("healthy",0,None)])
def test_workload(client,case,failed,expected):
    stats=client.post("/api/simulations",json={"scenario":case}).json()
    assert stats["failed"]==failed
    if not expected:
        assert client.get("/api/incidents").json()==[]
        return
    item=client.get("/api/incidents/"+stats["incident"]).json()
    assert item["signature"].startswith(expected)
    assert len(item["tools"])==3 and all(t["ok"] for t in item["tools"])
    assert "changed" in item["tools"][1]["output"]
    assert "RB-" in item["tools"][2]["output"]


def test_groq(client,monkeypatch):
    monkeypatch.setattr(groq,"_key","")
    secret="gsk_"+"a"*25
    calls=[]
    def mock(url,headers,json,**opts):
        assert url==groq.URL and headers["Authorization"]=="Bearer "+secret
        assert secret not in str(json)
        calls.append(json)
        return httpx.Response(200,request=httpx.Request("POST",url),
                              json={"choices":[{"message":{"content":"Verified answer"}}]})
    monkeypatch.setattr(groq.httpx,"post",mock)
    assert client.post("/api/groq/connect",content=secret).is_success
    assert secret not in client.get("/api/status").text
    id=client.post("/api/incidents",data={"service":"cart","evidence":"ERROR OOMKilled\n"+secret}).json()["id"]
    path=f"/api/incidents/{id}/chat"
    assert client.post(path,json={"question":"Why?"}).is_success
    assert len(calls)==1
    r=client.post(path,json={"question":"Explain","groq":True})
    assert "Verified answer" in r.text and secret not in r.text and len(calls)==2
    assert "RB-002" in str(calls[-1])
    client.post("/api/groq/disconnect")
    assert client.post(path,json={"question":"test","groq":True}).status_code==409

def test_alert_connectors(client,monkeypatch,tmp_path):
    import subprocess
    def git(*args):
        return subprocess.check_output(["git","-C",str(tmp_path),*args],text=True).strip()
    git("init","-q")
    (tmp_path/"example.yaml").write_text("maximumPoolSize: 5")
    git("add","example.yaml")
    git("-c","user.name=Relay","-c","user.email=test@example.invalid","commit","-qm","test change")
    revision=git("rev-parse","HEAD")
    monkeypatch.setenv("RELAY_GIT_REPO",str(tmp_path))
    monkeypatch.setenv("RELAY_LOKI_URL","http://loki.test")
    def loki(url,params,timeout):
        assert params["query"]=='{service="cart"}'
        return httpx.Response(200,request=httpx.Request("GET",url),
            json={"data":{"result":[{"values":[["100","ERROR HikariPool timeout"]]}]}})
    monkeypatch.setattr(httpx,"get",loki)
    body={"alerts":[{"labels":{"service":"cart","commit":revision,"alertname":"HighErrorRate"}}]}
    response=client.post("/api/webhooks/alertmanager",json=body,headers={"Authorization":"Bearer test"})
    record=client.get("/api/incidents/"+response.json()["ids"][0]).json()
    assert record["signature"].startswith("Database")
    assert all(t["ok"] for t in record["tools"])
    assert any("+maximumPoolSize" in t["output"] for t in record["tools"])

def test_key_error(client,monkeypatch):
    secret="gsk_"+"b"*25
    monkeypatch.setattr(groq,"_key","")
    def mock(url,**opts):
        return httpx.Response(401,request=httpx.Request("POST",url),text=secret)
    monkeypatch.setattr(httpx,"post",mock)
    response=client.post("/api/groq/connect",content=secret)
    assert response.status_code==502 and secret not in response.text and not groq.connected()
