import app
from test_app import client


def test_probes(client,monkeypatch):
    assert client.get("/health/live").json()=={"status":"alive"}
    assert client.get("/health/ready").json()=={"status":"ready"}
    assert client.get("/api/incidents").json()==[]
    def unavailable(role):
        raise OSError("internal file details")
    monkeypatch.setattr(app.knowledge,"model",unavailable)
    result=client.get("/health/ready")
    assert result.status_code==503 and result.json()=={"status":"unavailable"}
    assert client.get("/health/live").status_code==200


def test_missing_database(client,monkeypatch,tmp_path):
    monkeypatch.setattr(app,"DB",str(tmp_path/"missing"/"data.db"))
    assert client.get("/health/ready").status_code==503
    assert client.get("/health/live").status_code==200
