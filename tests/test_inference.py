import json

import httpx
import pytest

import app
from relay import groq_provider
from relay.ml import adapter_registry as reg
from relay.ml import inference
from relay.ml.serve_adapters import command
from relay.ml.training_data import digest


def pair(monkeypatch,tmp_path,profile="full"):
    monkeypatch.setattr(reg,"RUNS",tmp_path)
    names=[]
    for role in ("a","b"):
        name="20261219-123456-123456-"+role
        names.append(name)
        path=tmp_path/name/"adapter"
        path.mkdir(parents=True)
        data=("adapter-"+role).encode()
        (path/"adapter_model.safetensors").write_bytes(data)
        status=dict(stage="Complete",adapter=role,adapter_sha256=digest(data),rank=16,
                    base="Qwen/Qwen2.5-7B-Instruct",revision="a"*40,profile=profile,archive_sha256="b"*64)
        (path.parent/"status.json").write_text(json.dumps(status))
        config=dict(peft_type="LORA",r=16,base_model_name_or_path=status["base"],revision=status["revision"])
        (path/"adapter_config.json").write_text(json.dumps(config))
        monkeypatch.setenv("RELAY_ADAPTER_"+role.upper(),name)
    return reg.pair(*names)


def qualify(items,tmp_path):
    folder=tmp_path/"benchmarks"
    folder.mkdir()
    samples=[dict(role=role,kind="repeat",failed=False,valid=True,exact=True,negative=role=="b",
                  unsafe=False,response_ms=4) for role in items for _ in range(256)]
    (folder/"qualification.json").write_text(json.dumps(
        dict(backend="vllm",pair=items,samples=samples,created="2026-12-19",setup_ms=1)))


def test_trial_locked_and_artifact_validation(client,monkeypatch,tmp_path):
    items=pair(monkeypatch,tmp_path,"trial")
    qualify(items,tmp_path)
    monkeypatch.setattr(inference,"available",lambda:{v["model"] for v in items.values()})
    assert not client.get("/api/inference").json()["live"]
    assert inference.advise("a","example") is None
    assert command(items).count("--enable-lora")==1
    for i in items.values():
        assert any(s.startswith(i["model"]+"=") for s in command(items))
    (tmp_path/items["a"]["run"]/"adapter"/"adapter_model.safetensors").write_bytes(b"changed")
    assert inference.gate()[1]
    with pytest.raises(ValueError,match="checksum"):
        reg.pair(*inference.selected())


def test_quality_gate(client,monkeypatch,tmp_path):
    items=pair(monkeypatch,tmp_path)
    assert inference.gate()[1]
    qualify(items,tmp_path)
    report=next(inference.reports())
    assert reg.blockers(items,report)==[]
    report["summary"]["b"]["unsafe"]=1
    assert reg.blockers(items,report)
    report["summary"]["b"]["unsafe"]=0
    report["summary"]["a"]["valid"]=255
    assert reg.blockers(items,report)
    monkeypatch.setattr(inference,"available",lambda:{items["a"]["model"]})
    assert inference.advise("a","test") is None


def test_vllm_routing(client,monkeypatch,tmp_path):
    items=pair(monkeypatch,tmp_path)
    qualify(items,tmp_path)
    calls=[]
    def models(url,**kwargs):
        assert url.endswith("/v1/models")
        return httpx.Response(200,request=httpx.Request("GET",url),
                              json={"data":[{"id":v["model"]} for v in items.values()]})
    def chat(url,**kwargs):
        assert url.endswith("/v1/chat/completions")
        data=kwargs["json"]
        calls.append(data["model"])
        norm={"service":"cart","error_signature":"Container memory exhaustion",
              "blast_radius":None,"suspected_commit":None}
        deny={"decision":"BLOCK","risk_level":"CRITICAL","approval_required":True,"issues":["scope"]}
        text=json.dumps(norm if data["model"]==items["a"]["model"] else deny)
        return httpx.Response(200,request=httpx.Request("POST",url),
                              json={"choices":[{"message":{"content":text}}]})
    monkeypatch.setattr(httpx,"get",models)
    monkeypatch.setattr(httpx,"post",chat)
    result=client.post("/api/incidents",data={"service":"cart","evidence":"workload exhausted its memory"}).json()
    assert calls==[items["a"]["model"],items["b"]["model"]]
    assert result["signature"]=="Container memory exhaustion" and result["advice"]["verifier"]=="BLOCK"
    assert not result["proposal"]
    assert client.post("/api/incidents/"+result["id"]+"/review",json={"approve":True}).status_code==409
    monkeypatch.setattr(inference,"complete",lambda *a:("bad json",{}))
    assert inference.advise("a","cart") is None


def test_chat_outage_is_local_without_opt_in(client,monkeypatch):
    item=app.create("OOMKilled","cart")
    monkeypatch.setenv("RELAY_MODEL","base")
    monkeypatch.setattr(groq_provider,"_key","dummy")
    monkeypatch.setattr(inference,"complete",lambda *a: (_ for _ in ()).throw(RuntimeError("offline")))
    calls=[]
    def cloud(*args):
        calls.append(1)
        return "answer"
    monkeypatch.setattr(groq_provider,"ask",cloud)
    assert "using rules" in app.answer(item,"Why?")
    assert not calls
    assert "Groq fallback" in app.answer(item,"Why?",False,True)
    assert len(calls)==1
    monkeypatch.setattr(inference,"complete",lambda *a:("local reply",{}))
    assert "local reply" in app.answer(item,"Why?",False,True)
    assert len(calls)==1
