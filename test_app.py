import pytest
import secrets
import access
from fastapi.testclient import TestClient
import app

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(app,"DB",str(tmp_path/"test.db"))
    monkeypatch.delenv("RELAY_MODEL",raising=False)
    for name in ("RELAY_LANGSMITH","RELAY_LOKI_URL","RELAY_GIT_REPO","RELAY_ADAPTER_A","RELAY_ADAPTER_B"):
        monkeypatch.delenv(name,raising=False)
    for key in ("GITHUB_TOKEN","GITHUB_PR_TOKEN","KUBE_TOKEN","KUBE_CA","SLACK_WEBHOOK"):
        monkeypatch.delenv("RELAY_"+key,raising=False)
    monkeypatch.setenv("RELAY_EMPTY","1")
    monkeypatch.setenv("RELAY_WEBHOOK_TOKEN","test")
    app.init()
    browser=TestClient(app.app)
    body=dict(name="owner",password=secrets.token_urlsafe(20),code=access.code_path(app.DB).read_text())
    assert browser.post("/api/auth/setup",json=body).is_success
    return browser

def test_upload_and_chat(client):
    r=client.post("/api/incidents",files={"file":("sample.log","payment-service HikariPool-1\npassword=bad\npool changed from 50 to 5")})
    assert r.status_code==200 and "bad" not in r.text
    item=r.json()
    assert item["service"]=="payment-service" and item["suspected_commit"] is None
    url="/api/incidents/"+item["id"]
    client.post(url+"/chat",json={"question":"What changed?"})
    assert "50 to 5" in client.get(url).json()["chat"][-1]["content"]
    assert client.post(url+"/review",json={"approve":True}).json()["status"]=="Simulated"
    assert client.post(url+"/review",json={"approve":True}).status_code==409

def test_alerts(client):
    url="/api/webhooks/alertmanager"
    body={"alerts":[{"labels":{"alertname":"HighErrorRate","severity":"critical","service":"cart"},"startsAt":"2026-04-05T01:00Z"}]}
    assert client.post(url,json=body).status_code==403
    for _ in range(2):
        response=client.post(url,json=body,headers={"Authorization":"Bearer test"})
        assert response.status_code==200
    rows=client.get("/api/incidents").json()
    assert len(rows)==1 and rows[0]["priority"]=="P1"

def test_unknown(client):
    assert client.post("/api/incidents",data={"evidence":" "}).status_code==422
    item=client.post("/api/incidents",data={"evidence":"unrecognized"}).json()
    assert not item["proposal"]
    assert client.post("/api/incidents/"+item["id"]+"/review",json={"approve":True}).status_code==409

def test_inputs(client):
    assert client.post("/api/incidents",files={"file":("x.yaml","kind: Secret\n")}).status_code==422
    assert client.post("/api/incidents",data={"evidence":"foo"},headers={"Origin":"https://other.example"}).status_code==403
    assert client.post("/api/incidents",files={"file":("x.yaml","reason: OOMKilled\n")}).json()["signature"]=="Container memory exhaustion"
