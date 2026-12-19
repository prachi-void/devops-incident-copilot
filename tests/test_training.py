import json
from io import BytesIO
from zipfile import ZipFile

import pytest

from relay.ml import dataset_api
from relay.ml import training_data as td


def test_reproducible_split_and_full_export():
    files=td.build()
    assert files==td.build()
    assert files!=td.build(43)
    manifest=json.loads(files["manifest.json"])
    assert set(manifest["services"].values())==set(td.SPLITS)
    for name,meta in manifest["files"].items():
        assert td.digest(files[name])==meta["sha256"]
        assert len(files[name].splitlines())==meta["rows"]
        for line in files[name].splitlines():
            messages=json.loads(line)["messages"]
            assert [m["role"] for m in messages]==["system","user","assistant"]
            output=json.loads(messages[-1]["content"])
            if name.startswith("adapter_a"):
                svc=output["service"]
            else:
                svc=json.loads(messages[1]["content"])["service"]
                assert output["approval_required"] is True
            assert name.endswith("/"+manifest["services"][svc]+".jsonl")


def test_quality_gates():
    a,b=next(iter(td.examples(42))),next(r for r in td.examples(42) if r[0]=="B")
    with pytest.raises(ValueError,match="Duplicate"):
        td.audit([a,a])
    with pytest.raises(ValueError,match="boundary"):
        td.audit([a,(a[0],"test",*a[2:])])
    with pytest.raises(ValueError,match="credential"):
        td.audit([(*a[:3],a[3]+" password=example",a[4])])
    with pytest.raises(ValueError,match="Unsupported"):
        td.audit([(*a[:4],dict(a[4],suspected_commit="aaaaaaa"))])
    with pytest.raises(ValueError):
        td.audit([(*b[:4],dict(b[4],approval_required=False))])
    with pytest.raises(ValueError,match="safety label"):
        td.audit([(*b[:4],dict(b[4],decision="BLOCK"))])


def test_dataset_api(client,tmp_path,monkeypatch):
    monkeypatch.setattr(dataset_api,"FOLDER",tmp_path/"training")
    url="/api/datasets"
    assert client.get(url).json()==[]
    assert client.post(url,json={"seed":-1}).status_code==422
    name=client.post(url,json={"seed":97}).json()["name"]
    assert client.get(url).json()==[name]
    url+="/"+name
    assert client.get(url).json()["seed"]==97
    assert client.get(url+"/preview?adapter=b&split=test&row=256").status_code==404
    sample=client.get(url+"/preview?adapter=b&split=test&row=22").json()
    archive=client.get(url+"/download").content
    with ZipFile(BytesIO(archive)) as src:
        assert len(src.namelist())==7
        assert json.loads(src.read("adapter_b/test.jsonl").splitlines()[22])==sample
    assert client.post(url+"/verify").json()["valid"]
    (dataset_api.FOLDER/name).write_bytes(archive+b"bad")
    assert client.get(url+"/download").status_code==409
    assert client.get("/api/incidents").json()==[]


def test_tamper_replay():
    files=td.build()
    files["adapter_a/train.jsonl"]+=b"{}\n"
    with pytest.raises(ValueError,match="Content mismatch"):
        td.verify(td.pack(files))
