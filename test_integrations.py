import json
import httpx
import pytest

from test_app import client
import integrations as live


def response(url,body):
    return httpx.Response(200,request=httpx.Request("GET",url),json=body)


def test_live_enrichment_and_recovery(client,monkeypatch):
    for name,value in dict(GITHUB_TOKEN="fake",GITHUB_REPO="org/cart",KUBE_URL="https://cluster",
                           KUBE_TOKEN="fake",KUBE_PODS='{"cart":"shop/cart-1/web"}').items():
        monkeypatch.setenv("RELAY_"+name,value)
    calls=[]
    def github(method,url,**kwargs):
        assert method=="GET" and url.endswith("/org/cart/commits/abcdef1")
        calls.append("github")
        return response(url,dict(sha="abcdef1"+"0"*33,commit={"message":"deploy"},files=[{"filename":"app.py"}]))
    def kube(url,**kwargs):
        assert url=="https://cluster/api/v1/namespaces/shop/pods/cart-1/log"
        assert kwargs["params"]["container"]=="web"
        calls.append("kube")
        return httpx.Response(200,request=httpx.Request("GET",url),text="ERROR OOMKilled\npassword=private")
    monkeypatch.setattr(live.httpx,"request",github)
    monkeypatch.setattr(live.httpx,"get",kube)
    def notify(status):
        alert=dict(status=status,labels=dict(service="cart",git_sha="abcdef1"),startsAt="2026-01-01")
        return client.post("/api/webhooks/alertmanager",json={"alerts":[alert]},
                           headers={"Authorization":"Bearer test"}).json()["ids"][0]
    initial=client.get("/api/changes").json()
    client.post("/api/incidents",data={"evidence":"service=cart commit=abcdef1"}).raise_for_status()
    assert not calls
    incident=notify("firing")
    assert notify("firing")==incident and calls==["kube","github"]
    item=client.get("/api/incidents/"+incident).json()
    assert "Container" in item["signature"] and item["suspected_commit"]=="abcdef1"
    assert "app.py" in str(item["tools"]) and "private" not in str(item)
    assert client.get("/api/changes",params={"after":initial["revision"]}).json()!=initial
    monkeypatch.setenv("RELAY_SLACK_WEBHOOK","https://hooks.slack.com/services/T/B/fake")
    monkeypatch.setenv("RELAY_SLACK_CHANNEL","ops")
    url="/api/incidents/"+incident+"/actions/slack"
    before=client.get(url).json()["revision"]
    assert notify("resolved")==notify("resolved")==incident
    monkeypatch.setattr(live.httpx,"post",lambda *a,**kw: pytest.fail("stale approval sent"))
    assert client.post(url,json=dict(approve=True,revision=before)).status_code==409
    result=client.get("/api/incidents/"+incident).json()
    assert result["resolved_at"] and str(result["events"]).count("reported recovery")==1
    with pytest.raises(KeyError):
        live.pod_logs("other")


def test_approved_draft(client,monkeypatch):
    for name,value in dict(GITHUB_PR_TOKEN="fake",GITHUB_REPO="org/cart",PR_HEAD="fix/pool",PR_BASE="main").items():
        monkeypatch.setenv("RELAY_"+name,value)
    changes=[]
    head="a"*40
    def github(method,url,**kwargs):
        if method=="GET":
            return response(url,{"commit":{"sha":"b"*40 if url.endswith("main") else head}})
        assert method=="POST" and url.endswith("/pulls")
        changes.append(kwargs["json"])
        return response(url,{"number":7})
    monkeypatch.setattr(live.httpx,"request",github)
    incident=client.post("/api/incidents",data={"evidence":"private-info"}).json()["id"]
    url="/api/incidents/"+incident+"/actions/draft"
    body=dict(approve=True,revision=client.get(url).json()["revision"])
    head="c"*40
    assert client.post(url,json=body).status_code==409
    body["revision"]=client.get(url).json()["revision"]
    assert client.post(url,json=dict(body,approve=False)).status_code==400 and not changes
    approved=client.post(url,json=body).json()
    assert approved["actions"]["draft"]["result"]=="https://github.com/org/cart/pull/7"
    assert client.post(url,json=body).status_code==409
    assert len(changes)==1 and changes[0]["draft"] and "private-info" not in json.dumps(changes)


def test_slack_ambiguous_delivery(client,monkeypatch):
    monkeypatch.setenv("RELAY_SLACK_WEBHOOK","https://hooks.slack.com/services/T/B/private")
    monkeypatch.setenv("RELAY_SLACK_CHANNEL","ops")
    incident=client.post("/api/incidents",data={"evidence":"private-log"}).json()["id"]
    url="/api/incidents/"+incident+"/actions/slack"
    calls=[]
    def timeout(url,**kwargs):
        calls.append(kwargs["json"])
        raise httpx.ReadTimeout("private")
    monkeypatch.setattr(live.httpx,"post",timeout)
    preview=client.get(url)
    assert "private" not in preview.text
    body=dict(approve=True,revision=preview.json()["revision"])
    result=client.post(url,json=body)
    assert result.status_code==502 and "private" not in result.text
    assert client.post(url,json=body).status_code==409 and len(calls)==1
    assert "private" not in str(calls)
