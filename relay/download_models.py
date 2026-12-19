import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from relay import PROJECT_ROOT

ROOT = PROJECT_ROOT / ".models"
MODELS = {"encoder":"Xenova/all-MiniLM-L6-v2","reranker":"Xenova/ms-marco-MiniLM-L-6-v2"}

REVISIONS = {"encoder":"751bff37182d3f1213fa05d7196b954e230abad9","reranker":"a09144355adeed5f58c8ed011d209bf8ee5a1fec"}
HASHES = {
    "encoder": {
        "model_quantized.onnx": "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
        "tokenizer.json": "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"
    },
    "reranker": {
        "model_quantized.onnx": "e9d8ebf845c413e981c175bfe49a3bfa9b3dcce2a3ba54875ee5df5a58639fbe",
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
    }
}


def matches(path,expected):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()==expected


def fetch(pair):
    role, name = pair
    dest = ROOT / role
    dest.mkdir(parents=True,exist_ok=True)
    for filename in ["tokenizer.json","onnx/model_quantized.onnx"]:
        path = dest/Path(filename).name
        url = f"https://huggingface.co/{name}/resolve/{REVISIONS[role]}/{filename}"
        expected=HASHES[role][path.name]
        if path.exists() and matches(path,expected):
            continue
        with httpx.stream("GET",url,follow_redirects=True,timeout=90) as result:
            if result.status_code != 200:
                raise RuntimeError(f"{name} {filename}: HTTP {result.status_code}")
            tmp = path.with_suffix(".part")
            with tmp.open("wb") as out:
                for block in result.iter_bytes():
                    out.write(block)
        if not matches(tmp,expected):
            tmp.unlink()
            raise ValueError(f"{role} {filename} checksum mismatch")
        tmp.replace(path)
        print(role,filename,path.stat().st_size,flush=True)

if __name__=="__main__":
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(fetch,MODELS.items()))
