import os
import secrets
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from relay import access

# Isolate the import-time database initialization as well as each test.
_workspace = TemporaryDirectory()
os.environ["RELAY_DB"] = os.path.join(_workspace.name, "startup.db")
os.environ["RELAY_EMPTY"] = "1"
os.environ.pop("RELAY_OTLP_TRACES_URL", None)
os.environ.pop("RELAY_METRICS_BIND", None)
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
