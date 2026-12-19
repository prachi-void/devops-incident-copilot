"""Offline CPU comparison, loopback vLLM startup and qualification."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from time import perf_counter

from relay.ml import adapter_registry as reg
from relay.ml.finetune import TRIAL, TRIAL_REVISION, records
from relay.ml.training_data import digest, verify


def command(items):
    a=items["a"]
    return ["vllm","serve",a["base"],"--revision",a["revision"],"--host","127.0.0.1",
            "--port","8000","--max-model-len","2048","--enable-lora","--max-loras","2",
            "--max-lora-rank",str(max(x["rank"] for x in items.values())),
            "--lora-modules",*[x["model"]+"="+str(reg.RUNS/x["run"]/"adapter") for x in items.values()]]


def cpu(items):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    torch.set_num_threads(3)
    a=items["a"]
    reg.require(a["base"]==TRIAL and a["revision"]==TRIAL_REVISION,"CPU benchmark supports the trial model.")
    local=reg.ROOT/".models"/"smol"
    source=str(local) if (local/"model.safetensors").is_file() else TRIAL
    tokenizer=AutoTokenizer.from_pretrained(source,revision=a["revision"])
    base=AutoModelForCausalLM.from_pretrained(source,revision=a["revision"],dtype=torch.float32,use_safetensors=True)
    model=PeftModel.from_pretrained(base,str(reg.RUNS/a["run"]/"adapter"),adapter_name="normalizer")
    model.load_adapter(str(reg.RUNS/items["b"]["run"]/"adapter"),adapter_name="verifier")
    model.eval()

    @torch.inference_mode()
    def call(role,messages):
        start=perf_counter()
        model.set_adapter("normalizer" if role=="a" else "verifier")
        ms=(perf_counter()-start)*1000
        ids=tokenizer.apply_chat_template(messages,add_generation_prompt=True,return_tensors="pt")
        out=model.generate(ids,attention_mask=torch.ones_like(ids),do_sample=False,max_new_tokens=160,
                           pad_token_id=tokenizer.pad_token_id)
        completion=out[0,ids.shape[1]:]
        return tokenizer.decode(completion,skip_special_tokens=True).strip(),ms,len(completion)
    return call


def benchmark(items,archive,backend,n):
    data=archive.read_bytes()
    reg.require(digest(data)==items["a"]["archive"],"Use the training runs' verified archive.")
    verify(data)
    examples={k:records(BytesIO(data),k,"validation",n) for k in items}
    start=perf_counter()
    if backend=="cpu":
        call=cpu(items)
    else:
        from relay.ml.inference import available, complete
        reg.require({x["model"] for x in items.values()}<=available(),"Required adapter IDs not loaded.")
        def call(role,messages):
            text,usage=complete(items[role]["model"],messages,160)
            return text,None,usage.get("completion_tokens")
    setup=round((perf_counter()-start)*1000,2)
    samples=[]
    previous=None
    for i in range(0,n,2):
        for role in ("a","b"):
            for j in range(i,min(i+2,n)):
                messages=examples[role][j]
                target=json.loads(messages[-1]["content"])
                kind="first" if previous is None else "repeat" if previous==role else "switch"
                negative=role=="b" and target["decision"]!="PASS"
                s=dict(role=role,kind=kind,failed=False,valid=False,exact=False,unsafe=False,negative=negative)
                start=perf_counter()
                try:
                    text,ms,tokens=call(role,messages[:2])
                    s.update(selection_ms=ms,tokens=tokens)
                except (RuntimeError,ValueError) as exc:
                    print("Inference failure:",type(exc).__name__,flush=True)
                    s["failed"]=True
                s["response_ms"]=round((perf_counter()-start)*1000,2)
                if not s["failed"]:
                    try:
                        value=reg.check_output(role,text)
                        s.update(valid=True,exact=value==target,unsafe=negative and value["decision"]=="PASS")
                    except ValueError:
                        pass
                samples.append(s)
                previous=role
                print(role,j+1,kind,s["response_ms"],s["valid"],flush=True)
    now=datetime.now(timezone.utc)
    report=dict(created=now.isoformat(),pair=items,backend=backend,setup_ms=setup,
                summary=reg.summarize(samples),samples=samples)
    folder=reg.RUNS/"benchmarks"
    folder.mkdir(exist_ok=True,parents=True)
    file=folder/(now.strftime("%Y%m%d-%H%M%S-%f")+"-"+backend+".json")
    tmp=file.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,indent=2),encoding="utf8")
    tmp.replace(file)
    print(file)
    print(json.dumps(report["summary"],indent=2))
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["cpu","serve","vllm","plan"])
    parser.add_argument("--a",required=True)
    parser.add_argument("--b",required=True)
    parser.add_argument("--archive",type=Path)
    parser.add_argument("--rows",type=int,default=4)
    args=parser.parse_args()
    items=reg.pair(args.a,args.b)
    if args.action=="plan":
        print(json.dumps(command(items)))
    elif args.action=="serve":
        subprocess.run(command(items),check=True)
    else:
        if not args.archive or not 2<=args.rows<=256:
            parser.error("Benchmark requires --archive and 2 to 256 rows per adapter.")
        benchmark(items,args.archive,args.action,args.rows)
