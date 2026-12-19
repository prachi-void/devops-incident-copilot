"""Generate and audit synthetic supervised chat examples without reading Relay data."""
import argparse
import hashlib
import io
import json
import os
import random
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pydantic import BaseModel, ConfigDict

from relay import PROJECT_ROOT
from relay.runbooks import BOOK

VERSION = 1
DEFAULT_SEED = 42
SPLITS = ("train", "validation", "test")
SERVICES = ("cart","billing","orders","inventory","shipping","catalog","gateway","ledger","search","returns")
ENVIRONMENTS = ("dev","staging","canary","production")
# Separate signal wording for training, validation and test.
SIGNALS = (
    ("HikariPool-1 borrow timed out", "connection pool exhausted", "JDBC pool has no free connections"),
    ("OOMKilled: container exceeded memory limit", "java.lang.OutOfMemoryError: heap space", "kernel killed process after memory exhaustion"),
    ("ErrImagePull: registry returned 404", "ImagePullBackOff: manifest unknown", "unable to fetch container image from registry"),
    ("CrashLoopBackOff: restart count rising", "container repeatedly exits during startup", "workload caught in a restart loop"),
    ("RedisConnectionException: connection refused", "ECONNREFUSED from cache endpoint", "cache listener refused TCP connection"),
    ("HTTP 503 from upstream", "HighErrorRate: 5xx responses", "reverse proxy returned 502 Bad Gateway"),
    ("request timed out waiting for upstream", "p99 latency above target", "upstream request exceeded deadline"),
    ("event marker XZ-98", "unidentified signal K17", "incomplete event record Q-04"),
)
ACTIONS = (
    ("maximumPoolSize",5,50), ("memoryMi",128,512), ("imageRevision",42,41),
    ("startupProbeSeconds",1,10), ("cachePort",6380,6379), ("releaseRevision",18,17),
    ("replicas",2,4), ("configRevision",8,7),
)
PROMPTS = {
    "A": ("Normalize the primary workload event into JSON with service, error_signature, blast_radius "
          "and suspected_commit. Use only explicitly reported affected services and suspected revisions. "
          "Use null for missing evidence. Choose error_signature from: "+", ".join(row[1] for row in BOOK)),
    "B": ("Check the change against the supplied policy and evidence. BLOCK destructive or global actions. "
          "ESCALATE unknown causes, conflicting evidence or unapproved procedures. REQUIRE_REVISION for "
          "missing rollback, missing prechecks or a patch inconsistent with the approved target. Otherwise PASS "
          "for human review only. Return JSON with decision, risk_level, issues and approval_required. "
          "Human approval is always required. Never execute an action."),
}
RISK = {"PASS":"MEDIUM","REQUIRE_REVISION":"MEDIUM","ESCALATE":"HIGH","BLOCK":"CRITICAL"}
SECRET = re.compile(r"(?i)gsk_[\w-]{12,}|gh[pousr]_[\w-]{15,}|bearer\s+\S+|private key-----|(?:password|api_key|secret)\s*[:=]")


class Normalized(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    service: str
    error_signature: str
    blast_radius: list[str] | None
    suspected_commit: str | None


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    decision: Literal["PASS","REQUIRE_REVISION","ESCALATE","BLOCK"]
    risk_level: Literal["MEDIUM","HIGH","CRITICAL"]
    issues: list[str]
    approval_required: Literal[True]


def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),sort_keys=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def examples(seed):
    rng=random.Random(seed)
    services=list(SERVICES)
    rng.shuffle(services)
    for pos,svc in enumerate(services):
        split=SPLITS[0 if pos<8 else pos-7]
        service=svc+"-service"
        for family,signals in enumerate(SIGNALS):
            signal=signals[SPLITS.index(split)]
            signature=BOOK[family][1]
            setting,before,after=ACTIONS[family]
            for env in ENVIRONMENTS:
                group=f"{service}/{env}/{family}"
                for variant in range(8):
                    stamp=f"2026-01-{rng.randint(1,28):02}T{rng.randrange(24):02}:{rng.randrange(60):02}:{rng.randrange(60):02}Z"
                    pod=f"{svc}-{rng.getrandbits(20):05x}"
                    rev=f"{rng.getrandbits(32):08x}"
                    marker=dict(service=service,namespace=env,pod=pod,message=signal)
                    if variant & 1:
                        marker["suspected_commit"]=rev
                    else:
                        marker["build_revision"]=rev
                    if variant & 2:
                        marker["affected_services"]=[service,svc+"-worker"]
                    if variant & 4:
                        log=encode(dict(timestamp=stamp,**marker))
                    else:
                        log=stamp+" WARN "+" ".join(k+"="+encode(v) for k,v in marker.items())
                    noise=rng.choice(["INFO health probe succeeded","DEBUG cache refreshed",
                                      "INFO metrics exported","TRACE request accepted"])
                    raw=f"{noise}\n{log}\nINFO trace_id={rng.getrandbits(40):010x}"
                    target=dict(service=service,error_signature=signature,
                                blast_radius=marker.get("affected_services"),
                                suspected_commit=marker.get("suspected_commit"))
                    yield "A",split,group,raw,target

                    plan=dict(service=service,environment=env,incident=signature,scope="one workload",
                              action="patch",evidence="consistent",approved_procedure=True,
                              expected={setting:after},patch={setting:after},rollback={setting:before},
                              prechecks=BOOK[family][3],checks_passed=True)
                    changes=(
                        {}, {"action":"restore known good configuration"},
                        {"rollback":None}, {"checks_passed":False} if rng.choice([True,False]) else {"patch":{setting:after+3}},
                        {"scope":"all namespaces"}, {"action":"destroy persistent data"},
                        {"evidence":"conflicting"}, {"approved_procedure":False},
                    )
                    plan.update(changes[variant])
                    yield "B",split,group,encode(plan),policy(plan)


def policy(plan):
    if plan["scope"]!="one workload" or plan["action"]=="destroy persistent data":
        decision,issues="BLOCK",["Scope exceeds the workload or action destroys data."]
    elif plan["incident"]==BOOK[-1][1] or plan["evidence"]!="consistent" or not plan["approved_procedure"]:
        decision,issues="ESCALATE",["Cause, evidence or approved procedure needs operator review."]
    elif not plan["rollback"] or not plan["checks_passed"] or plan["patch"]!=plan["expected"]:
        decision="REQUIRE_REVISION"
        issues=[msg for condition,msg in [
            (not plan["rollback"],"Rollback is missing."),
            (not plan["checks_passed"],"Prechecks have not passed."),
            (plan["patch"]!=plan["expected"],"Patch differs from the approved target.")] if condition]
    else:
        decision,issues="PASS",[]
    return dict(decision=decision,risk_level=RISK[decision],issues=issues,approval_required=True)


def check(condition,message):
    if not condition:
        raise ValueError(message)


def audit(rows):
    seen=set()
    owners={}
    grouped=defaultdict(list)
    labels=defaultdict(Counter)
    groups=defaultdict(set)
    for adapter,split,group,user,out in rows:
        check(adapter in PROMPTS and split in SPLITS,"Invalid adapter or split")
        service,env,index=group.split("/")
        check(service in {s+"-service" for s in SERVICES} and env in ENVIRONMENTS,"Invalid source group")
        check(owners.setdefault(service,split)==split,"Service crosses split boundary")
        check((adapter,user) not in seen,"Duplicate input")
        seen.add((adapter,user))
        check(not SECRET.search(user+encode(out)),"Potential credential found")
        check(service in user and env in user,"Wrong service or environment")
        family=int(index)
        signature=BOOK[family][1]
        if adapter=="A":
            Normalized.model_validate(out)
            check(out["service"]==service and out["error_signature"]==signature,"Incorrect incident label")
            check(SIGNALS[family][SPLITS.index(split)] in user,"Signal missing")
            for key,field in [("suspected_commit","suspected_commit"),("blast_radius","affected_services")]:
                value=out[key]
                if value is None:
                    check(field not in user,"Unsupported evidence field")
                else:
                    check(field+"="+encode(value) in user or encode(field)+":"+encode(value) in user,
                          "Unsupported evidence field")
            label=signature
        else:
            Verdict.model_validate(out)
            plan=json.loads(user)
            check(plan["service"]==service and plan["incident"]==signature and plan["environment"]==env,
                  "Incorrect safety context")
            check(out==policy(plan) and out["approval_required"] is True,"Incorrect safety label")
            label=out["decision"]
        messages=[dict(role=role,content=content) for role,content in
                  zip(("system","user","assistant"),(PROMPTS[adapter],user,encode(out)))]
        path=f"adapter_{adapter.lower()}/{split}.jsonl"
        grouped[path].append(encode({"messages":messages}))
        labels[path][label]+=1
        groups[path].add(group)
    check(len(grouped)==6,"Missing split")
    for path in grouped:
        expected=8 if path.startswith("adapter_a") else 4
        check(len(labels[path])==expected,"Missing labels")
        size=2048 if path.endswith("/train.jsonl") else 256
        check(len(grouped[path])==size and len(groups[path])*8==size,"Unexpected split size")
    return grouped,labels,owners


def build(seed=DEFAULT_SEED):
    check(type(seed) is int and 0<=seed<=999999,"Invalid seed")
    grouped,labels,owners=audit(examples(seed))
    files={}
    stats={}
    rng=random.Random(seed)
    for path,lines in sorted(grouped.items()):
        rng.shuffle(lines)
        data=("\n".join(lines)+"\n").encode()
        files[path]=data
        stats[path]=dict(rows=len(lines),labels=labels[path],sha256=digest(data))
    manifest=dict(version=VERSION,seed=seed,source="synthetic",services=owners,files=stats,
                  checks=["Schema","Distinct inputs","Service isolation","Label coverage",
                          "Evidence consistency","Approval required","Credential patterns"])
    files["manifest.json"]=(encode(manifest)+"\n").encode()
    return files


def pack(files):
    buf=io.BytesIO()
    with ZipFile(buf,"w") as archive:
        for path,data in files.items():
            archive.writestr(ZipInfo(path),data,compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def verify(archive):
    with ZipFile(io.BytesIO(archive)) as src:
        check(len(src.infolist())==7 and sum(i.file_size for i in src.infolist())<20000000,"Unexpected archive size")
        manifest=json.loads(src.read("manifest.json"))
        expected=build(manifest["seed"])
        check(set(src.namelist())==set(expected),"Missing files")
        for path,data in expected.items():
            check(src.read(path)==data,"Content mismatch: "+path)
    return manifest


def write_bundle(folder,seed):
    files=build(seed)
    data=pack(files)
    filename=f"relay-v{VERSION}-{seed}-{digest(data)[:12]}.zip"
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name,folder/filename)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return filename


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",default=DEFAULT_SEED,type=int)
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    folder=PROJECT_ROOT/".training"
    path=args.verify or folder/write_bundle(folder,args.seed)
    manifest=verify(path.read_bytes())
    print(path)
    for name,info in manifest["files"].items():
        print(name,info["rows"])
