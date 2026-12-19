import secrets

from fastapi.testclient import TestClient

import access
import app
from test_app import client


def credentials(name):
    return dict(name=name,password=secrets.token_urlsafe(20))


def test_first_account(tmp_path,monkeypatch):
    monkeypatch.setattr(app,"DB",str(tmp_path/"first.db"))
    access.initialize(app.DB)
    browser=TestClient(app.app)
    path=access.code_path(app.DB)
    body=credentials("First")
    url="/api/auth/setup"
    assert browser.post(url,json=dict(body,code="invalid")).status_code==403
    body["code"]=path.read_text()
    assert browser.post(url,json=body).json()==dict(name="first",role="admin")
    assert not path.exists()
    assert browser.post(url,json=body).status_code==409
    assert browser.patch("/api/auth/users/first",json=dict(role="viewer",enabled=False)).status_code==409


def test_roles_and_reviews(client):
    browser=TestClient(app.app)
    for route in ("incidents","status","knowledge","auth/users","auth/audit"):
        assert browser.get("/api/"+route).status_code==401
    creds=credentials("member")
    url="/api/auth/users"
    assert client.post(url,json=dict(creds,role="viewer")).status_code==200
    def login():
        return browser.post("/api/auth/login",json=creds)
    def change(role,enabled=True):
        assert client.patch(url+"/member",json=dict(role=role,enabled=enabled)).is_success
        assert browser.get("/api/incidents").status_code==401
    assert login().is_success
    assert browser.get("/api/incidents").is_success
    assert browser.get("/api/auth/audit").status_code==403
    assert browser.post("/api/simulations",json=dict(scenario="pool")).status_code==403
    change("engineer")
    assert login().is_success
    incident=browser.post("/api/simulations",json=dict(scenario="pool")).json()["incident"]
    review="/api/incidents/"+incident+"/review"
    assert browser.post(review,json=dict(approve=True)).status_code==403
    actions="/api/incidents/"+incident+"/actions/slack"
    assert browser.get(actions).status_code==403
    assert browser.post(actions,json=dict(approve=True,revision="0"*64)).status_code==403
    change("approver")
    assert login().is_success
    assert browser.post(review,json=dict(approve=True)).json()["decision_by"]=="member"
    change("approver",False)
    assert login().status_code==401
    audit=client.get("/api/auth/audit")
    assert creds["password"] not in audit.text
    assert [r["status"] for r in audit.json() if r["action"]=="review" and r["actor"]=="member"]==[200,403]


def test_revocation(client):
    creds=credentials("reader")
    client.post("/api/auth/users",json=dict(creds,role="viewer")).raise_for_status()
    browser=TestClient(app.app)
    browser.post("/api/auth/login",json=creds).raise_for_status()
    stale=TestClient(app.app)
    stale.cookies.update(browser.cookies)
    browser.post("/api/auth/password",json=dict(current=creds["password"],replacement=secrets.token_urlsafe(20))).raise_for_status()
    assert stale.get("/api/incidents").status_code==401
    assert browser.get("/api/incidents").is_success
    stale.cookies.update(browser.cookies)
    browser.post("/api/auth/logout").raise_for_status()
    assert stale.get("/api/incidents").status_code==401
    bad=browser.post("/api/auth/login",json=dict(creds,name="!"))
    assert bad.status_code==422 and creds["password"] not in bad.text
