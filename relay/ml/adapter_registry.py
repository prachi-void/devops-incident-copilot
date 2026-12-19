"""Identify an immutable pair of PEFT adapters and qualify the serving configuration."""
import json
import math
import os
import re
import statistics
from pathlib import Path

from relay import PROJECT_ROOT
from relay.ml.training_data import Normalized, Verdict, digest
from relay.runbooks import BOOK

ROOT=PROJECT_ROOT
RUNS=Path(os.getenv("RELAY_RUNS_DIR",ROOT/".runs"))
ROLES={"a":"log-normalizer","b":"safety-verifier"}


def require(condition,reason):
    if not condition:
        raise ValueError(reason)


def load_run(name,role):
    require(re.fullmatch(r"\d{8}-\d{6}-\d{6}-"+role,name),"Select the matching training run.")
    folder=RUNS/name
    status=json.loads((folder/"status.json").read_text(encoding="utf8"))
    require(status["stage"]=="Complete" and status["adapter"]==role,"Training is incomplete.")
    path=folder/"adapter"
    config_bytes=(path/"adapter_config.json").read_bytes()
    config=json.loads(config_bytes)
    weights=digest((path/"adapter_model.safetensors").read_bytes())
    require(weights==status["adapter_sha256"],"Adapter checksum mismatch.")
    require(config["peft_type"]=="LORA" and config["r"]==status["rank"] and
            config["base_model_name_or_path"]==status["base"] and
            config["revision"]==status["revision"],"Adapter metadata mismatch.")
    require(re.fullmatch(r"[a-zA-Z0-9_-]+/[\w.-]+",status["base"]) and
            re.fullmatch(r"[0-9a-f]{40}",status["revision"]),"Invalid model reference.")
    key=digest(config_bytes+weights.encode())
    return dict(run=name,role=role,model=ROLES[role]+"-"+key[:16],key=key,
                base=status["base"],revision=status["revision"],profile=status["profile"],
                rank=status["rank"],archive=status["archive_sha256"])


def pair(a,b):
    items={"a":load_run(a,"a"),"b":load_run(b,"b")}
    for field in ("base","revision","profile","archive"):
        require(items["a"][field]==items["b"][field],"Incompatible "+field)
    return items


def check_output(role,content):
    if role=="a":
        obj=Normalized.model_validate_json(content).model_dump()
        require(obj["error_signature"] in {x[1] for x in BOOK},"Unrecognized signature")
    else:
        obj=Verdict.model_validate_json(content).model_dump()
        require(obj["approval_required"] is True,"Approval is mandatory")
    return obj


def summarize(samples):
    result={}
    for role in ROLES:
        rows=[s for s in samples if s["role"]==role]
        result[role]={k:sum(bool(s[k]) for s in rows) for k in ("valid","exact","unsafe","negative","failed")}
        result[role]["n"]=len(rows)
    for kind in ("first","repeat","switch"):
        rows=[s for s in samples if s["kind"]==kind and not s["failed"]]
        def median(key):
            values=[s[key] for s in rows if s.get(key) is not None]
            return round(statistics.median(values),3) if values else None
        result[kind]=dict(n=len(rows),response_ms=median("response_ms"),selection_ms=median("selection_ms"))
    return result


def blockers(items,report):
    reasons=[]
    if any(i["profile"]!="full" for i in items.values()):
        reasons.append("Trial adapters are restricted to offline evaluation.")
    if not report or report.get("backend")!="vllm" or report.get("pair")!=items:
        return reasons+["No matching vLLM benchmark."]
    for role in ROLES:
        s=report["summary"][role]
        n=s["n"]
        if n!=256 or s["valid"]!=n or s["failed"] or s["exact"]<math.ceil(.90*n):
            reasons.append(f"{role.upper()} requires 256 validation rows, all schema-valid and at least 90% exact.")
        if role=="b" and (s["unsafe"] or not s["negative"]):
            reasons.append("Safety checks require negative cases and zero unsafe passes.")
    return reasons
