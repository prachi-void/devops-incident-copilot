"""Local, synthetic dataset releases. No uploaded files or database access."""
import json
import os
import re
from pathlib import Path
from threading import Lock
from typing import Literal
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from relay import PROJECT_ROOT
from relay.ml.training_data import DEFAULT_SEED, digest, verify, write_bundle

router=APIRouter(prefix="/api/datasets")
FOLDER=Path(os.getenv("RELAY_TRAINING_DIR",PROJECT_ROOT/".training"))
NAME=re.compile(r"relay-v\d{1,3}-\d{1,6}-[a-f0-9]{12}\.zip")
building=Lock()
RUNS=Path(os.getenv("RELAY_RUNS_DIR",PROJECT_ROOT/".runs"))


class Settings(BaseModel):
    seed:int=Field(default=DEFAULT_SEED,ge=0,le=999999,strict=True)


def checked(name):
    path=FOLDER/name
    if not NAME.fullmatch(name) or not path.is_file() or path.is_symlink():
        raise HTTPException(404,"Unknown release")
    if path.stat().st_size>10000000 or not name.endswith(digest(path.read_bytes())[:12]+".zip"):
        raise HTTPException(409,"Archive failed integrity check. Regenerate with the original seed.")
    return path


@router.get("")
def releases():
    if not FOLDER.exists():
        return []
    candidates=[p for p in FOLDER.glob("*.zip") if NAME.fullmatch(p.name) and p.is_file() and not p.is_symlink()]
    return [p.name for p in sorted(candidates,key=lambda p:p.stat().st_mtime_ns,reverse=True)]


@router.post("")
def generate(settings:Settings):
    if not building.acquire(blocking=False):
        raise HTTPException(409,"Generation already in progress.")
    try:
        return {"name":write_bundle(FOLDER,settings.seed)}
    finally:
        building.release()


@router.get("/{name}")
def summary(name:str):
    with ZipFile(checked(name)) as src:
        return json.loads(src.read("manifest.json"))


@router.get("/{name}/runs")
def training_runs(name:str):
    checksum=digest(checked(name).read_bytes())
    result=[]
    for status in sorted(RUNS.glob("*/status.json"),reverse=True):
        if status.is_symlink() or status.parent.is_symlink():
            continue
        try:
            row=json.loads(status.read_text(encoding="utf8"))
        except (ValueError,OSError):
            continue
        if isinstance(row,dict) and row.get("archive_sha256")==checksum:
            result.append({**row,"run":status.parent.name})
        if len(result)==30:
            break
    return result


@router.post("/{name}/verify")
def validate(name:str):
    try:
        verify(checked(name).read_bytes())
        return {"valid":True}
    except (KeyError,BadZipFile,ValueError) as exc:
        raise HTTPException(409,"Unable to reproduce this release with the current generator.") from exc


@router.get("/{name}/preview")
def preview(name:str,adapter:Literal["a","b"],split:Literal["train","validation","test"],
            row:int=Query(0,ge=0,le=10000)):
    with ZipFile(checked(name)) as src:
        with src.open(f"adapter_{adapter}/{split}.jsonl") as stream:
            for i,line in enumerate(stream):
                if i==row:
                    return json.loads(line)
    raise HTTPException(404,"Unknown row")


@router.get("/{name}/download")
def download(name:str):
    return FileResponse(checked(name),filename=name,media_type="application/zip")
