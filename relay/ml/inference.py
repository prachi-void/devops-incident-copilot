"""Loopback vLLM transport and fail-closed adapter routing."""
import json
import os

import httpx

from relay import observability as obs
from relay.ml import adapter_registry as registry
from relay.ml.training_data import PROMPTS

URL="http://127.0.0.1:8000/v1"


def available():
    try:
        response=httpx.get(URL+"/models",timeout=2,trust_env=False)
        return {row["id"] for row in response.raise_for_status().json()["data"]}
    except (httpx.HTTPError,ValueError,TypeError,KeyError):
        return set()


def complete(model,messages,limit=450):
    try:
        response=httpx.post(URL+"/chat/completions",trust_env=False,timeout=30,
                            json=dict(model=model,messages=messages,temperature=0,max_tokens=limit))
        data=response.raise_for_status().json()
        text=data["choices"][0]["message"]["content"]
        if not isinstance(text,str) or not text.strip():
            raise ValueError()
        usage=data.get("usage") or {}
        return text.strip(),usage if isinstance(usage,dict) else {}
    except (httpx.HTTPError,ValueError,TypeError,IndexError,KeyError):
        raise RuntimeError("Local inference unavailable") from None


def selected():
    return os.getenv("RELAY_ADAPTER_A",""),os.getenv("RELAY_ADAPTER_B","")


def reports():
    for path in sorted((registry.RUNS/"benchmarks").glob("*.json"),reverse=True):
        try:
            report=json.loads(path.read_text(encoding="utf8"))
            summary=registry.summarize(report["samples"])
            yield dict(created=report["created"],backend=report["backend"],pair=report["pair"],
                       setup_ms=report["setup_ms"],summary=summary)
        except (OSError,ValueError,KeyError,TypeError):
            continue


def gate():
    if not all(selected()):
        return {},["No adapter pair selected for live inference."]
    try:
        items=registry.pair(*selected())
        recent=next((r for r in reports() if r["backend"]=="vllm" and r["pair"]==items),None)
        return items,registry.blockers(items,recent)
    except (OSError,ValueError,TypeError,KeyError):
        return {},["Adapter files or benchmark metadata failed verification."]


def status():
    items,reasons=gate()
    models=available()
    if items and not all(x["model"] in models for x in items.values()):
        reasons.append("Both selected adapter IDs must appear on the same vLLM server.")
    local=[]
    for path in sorted(registry.RUNS.glob("*/status.json"),reverse=True):
        role=path.parent.name[-1:]
        if role not in registry.ROLES:
            continue
        try:
            row=registry.load_run(path.parent.name,role)
            local.append(dict(**row,selected=row==items.get(role)))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return dict(online=bool(models),live=not reasons,reasons=reasons,adapters=local,
                chat=os.getenv("RELAY_MODEL",""),benchmarks=list(reports())[:8])


def model_call(model,messages,role="chat",limit=450):
    with obs.span("vllm","model") as step:
        step["role"]=role
        text,usage=complete(model,messages,limit)
        obs.usage({"usage":usage})
        return text


def advise(role,user):
    """Return validated advisory data only. No calls to cloud providers."""
    if not all(selected()):
        return None
    items,reasons=gate()
    if reasons or not {r["model"] for r in items.values()}<=available():
        return None
    try:
        messages=[dict(role="system",content=PROMPTS[role.upper()]),dict(role="user",content=user)]
        text=model_call(items[role]["model"],messages,registry.ROLES[role],160)
        return registry.check_output(role,text)
    except (RuntimeError,ValueError):
        return None
