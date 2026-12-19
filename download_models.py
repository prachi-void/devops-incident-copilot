from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx

ROOT = Path(__file__).parent / ".models"
MODELS = {"encoder":"Xenova/all-MiniLM-L6-v2","reranker":"Xenova/ms-marco-MiniLM-L-6-v2"}

def fetch(pair):
    role, name = pair
    dest = ROOT / role
    dest.mkdir(parents=True,exist_ok=True)
    for filename in ["tokenizer.json","onnx/model_quantized.onnx"]:
        path = dest/Path(filename).name
        url = f"https://huggingface.co/{name}/resolve/main/{filename}"
        if path.exists():
            continue
        with httpx.stream("GET",url,follow_redirects=True,timeout=90) as result:
            if result.status_code != 200:
                raise RuntimeError(f"{name} {filename}: HTTP {result.status_code}")
            tmp = path.with_suffix(".part")
            with tmp.open("wb") as out:
                for block in result.iter_bytes():
                    out.write(block)
        if tmp.stat().st_size < (100000 if filename.endswith("json") else 10000000):
            raise ValueError("Unexpected model size")
        tmp.replace(path)
        print(role,filename,path.stat().st_size,flush=True)

if __name__=="__main__":
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(fetch,MODELS.items()))
