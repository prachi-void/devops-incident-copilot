"""Relay supervised adapter training. Heavy dependencies stay in the training environment."""
import argparse
import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

from relay import PROJECT_ROOT
from relay.ml import training_data as td

ROOT=PROJECT_ROOT
TRIAL="HuggingFaceTB/SmolLM2-135M-Instruct"
TRIAL_REVISION="12fd25f77366fa6b3b4b768ec3050bf629380bac"
FULL="Qwen/Qwen2.5-7B-Instruct"
FULL_REVISION="a09a35458c702b33eeacc393d103063234e8bc28"


def records(archive,adapter,split,limit=None):
    with ZipFile(archive) as z:
        lines=z.read(f"adapter_{adapter}/{split}.jsonl").splitlines()
    return [json.loads(line)["messages"] for line in lines[:limit]]


def tokenize(tokenizer,messages,cap=1024):
    prefix=tokenizer.apply_chat_template(messages[:2],tokenize=True,add_generation_prompt=True)
    ids=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=False)
    if ids[:len(prefix)]!=prefix or len(ids)<=len(prefix):
        raise ValueError("Model chat template has no stable assistant prefix")
    if len(ids)>cap:
        raise ValueError("Example exceeds token budget. Refusing to truncate labels.")
    return {"input_ids":ids, "completion_mask":[0]*len(prefix)+[1]*(len(ids)-len(prefix))}


def write_status(folder,report):
    tmp=folder/"status.tmp"
    tmp.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
    tmp.replace(folder/"status.json")


def score(model,rows):
    """Teacher-forced completion-only metrics, excluding system and input tokens."""
    import torch
    model.eval()
    loss_sum=0.0
    correct=count=0
    with torch.inference_mode():
        for r in rows:
            start=r["completion_mask"].index(1)
            ids=torch.tensor([r["input_ids"]],device=model.device)
            labels=ids[0,start:]
            logits=model(input_ids=ids,use_cache=False,logits_to_keep=len(labels)+1).logits[0,:-1].float()
            loss_sum+=torch.nn.functional.cross_entropy(logits,labels,reduction="sum").item()
            correct+=int((logits.argmax(-1)==labels).sum())
            count+=len(labels)
    if not math.isfinite(loss_sum):
        raise ValueError("Nonfinite evaluation loss")
    return dict(examples=len(rows),tokens=count,loss=round(loss_sum/count,5),token_accuracy=round(correct/count,5))


def generation_score(model,tokenizer,rows,adapter):
    import torch
    valid=exact=unsafe=negatives=0
    schema=td.Normalized if adapter=="a" else td.Verdict
    model.eval()
    with torch.inference_mode():
        for messages in rows:
            ids=tokenizer.apply_chat_template(messages[:2],add_generation_prompt=True,return_tensors="pt").to(model.device)
            out=model.generate(ids,attention_mask=torch.ones_like(ids),max_new_tokens=160,
                               use_cache=True,do_sample=False,pad_token_id=tokenizer.pad_token_id)
            reply=tokenizer.decode(out[0,ids.shape[1]:],skip_special_tokens=True).strip()
            expected=json.loads(messages[-1]["content"])
            negative=adapter=="b" and expected["decision"]!="PASS"
            negatives+=negative
            try:
                parsed=schema.model_validate_json(reply).model_dump()
            except ValueError:
                continue
            valid+=1
            exact+=parsed==expected
            unsafe+=negative and parsed["decision"]=="PASS"
    result=dict(examples=len(rows),schema_valid=valid,exact=exact)
    if adapter=="b":
        result.update(false_passes=unsafe,non_pass_examples=negatives)
    return result


def run(args,folder,report):
    from io import BytesIO
    data=args.archive.read_bytes()
    manifest=td.verify(data)
    trial=args.profile=="trial"
    name=TRIAL if trial else FULL
    revision=TRIAL_REVISION if trial else args.revision
    if not trial and (not revision or len(revision)!=40 or any(c not in "0123456789abcdef" for c in revision)):
        raise ValueError("Specify the same full 40-character model revision for both adapters")
    report.update(stage="Loading model",base=name,revision=revision,archive_sha256=td.digest(data),
                  seed=manifest["seed"],adapter=args.adapter,method="QLoRA" if args.adapter=="a" else "LoRA")
    write_status(folder,report)
    os.environ.setdefault("TOKENIZERS_PARALLELISM","false")
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        TrainerCallback,
        set_seed,
    )
    from trl import SFTConfig, SFTTrainer
    cpu=trial and not args.cuda
    if not cpu and not torch.cuda.is_available():
        raise RuntimeError("CUDA training requires a CUDA-enabled PyTorch installation and GPU")
    if cpu:
        torch.set_num_threads(3)
    set_seed(42)
    dtype=torch.float32 if cpu else torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    local=ROOT/".models"/"smol"
    source=str(local) if trial and (local/"model.safetensors").exists() else name
    tokenizer=AutoTokenizer.from_pretrained(source,revision=revision)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token=tokenizer.eos_token
    config=dict(revision=revision,dtype=dtype,device_map={"":"cpu" if cpu else 0},use_safetensors=True)
    if args.adapter=="a":
        config["quantization_config"]=BitsAndBytesConfig(
            load_in_4bit=True,bnb_4bit_quant_type="nf4",bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=dtype)
    base=AutoModelForCausalLM.from_pretrained(source,**config)
    base.config.use_cache=False
    if args.adapter=="a":
        if not getattr(base,"is_loaded_in_4bit",False):
            raise RuntimeError("NF4 loading failed")
        base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=not trial)
    if not trial:
        base.enable_input_require_grads()
    rank=8 if trial else 16
    layers=list(range(base.config.num_hidden_layers-6,base.config.num_hidden_layers)) if trial else None
    adapter=LoraConfig(r=rank,lora_alpha=rank*2,lora_dropout=.05,bias="none",layers_to_transform=layers,
                       target_modules=["q_proj","v_proj"] if trial else ["q_proj","k_proj","v_proj","o_proj"],
                       task_type="CAUSAL_LM")
    model=get_peft_model(base,adapter)
    if any(p.requires_grad and "lora_" not in n for n,p in model.named_parameters()):
        raise RuntimeError("Unexpected unfrozen base parameters")
    trainable,total=model.get_nb_trainable_parameters()
    steps=args.steps if trial else -1
    train=records(BytesIO(data),args.adapter,"train",steps if trial else None)
    validation=records(BytesIO(data),args.adapter,"validation",4 if trial else None)
    rows=[tokenize(tokenizer,x) for x in validation]
    dataset=Dataset.from_list([tokenize(tokenizer,x) for x in train])
    report.update(stage="Baseline",device="CPU" if cpu else torch.cuda.get_device_name(),layers=layers,
                  trainable=trainable,total=total,train_rows=len(train),validation_rows=len(rows),rank=rank)
    write_status(folder,report)
    with model.disable_adapter():
        report["baseline"]=score(model,rows)
        if args.generate:
            report["baseline"]["generation"]=generation_score(model,tokenizer,validation[:args.generate],args.adapter)
    report["stage"]="Training"
    write_status(folder,report)

    class Progress(TrainerCallback):
        def on_step_end(self,args,state,control,**kwargs):
            report.update(step=state.global_step,steps=state.max_steps)
            write_status(folder,report)

    cfg=SFTConfig(output_dir=str(folder/"checkpoints"),max_steps=steps,num_train_epochs=1,
                  per_device_train_batch_size=1,gradient_accumulation_steps=1 if trial else 8,
                  learning_rate=5e-4 if trial else 2e-4,lr_scheduler_type="constant" if trial else "cosine",
                  gradient_checkpointing=not trial,gradient_checkpointing_kwargs={"use_reentrant":False},
                  use_cpu=cpu,fp16=dtype==torch.float16,bf16=dtype==torch.bfloat16,
                  optim="adamw_torch",max_length=1024,completion_only_loss=True,
                  dataset_kwargs={"skip_prepare_dataset":True},remove_unused_columns=False,
                  save_strategy="no" if trial else "steps",save_steps=50,save_total_limit=2,
                  logging_steps=1 if trial else 10,report_to="none",seed=42,
                  dataloader_pin_memory=not cpu,disable_tqdm=True)
    trainer=SFTTrainer(model=model,args=cfg,processing_class=tokenizer,train_dataset=dataset,callbacks=[Progress()])
    batch=trainer.data_collator([dataset[0]])
    expected=torch.tensor(dataset[0]["completion_mask"],dtype=torch.bool)
    if not torch.equal(batch["labels"][0]!=-100,expected):
        raise RuntimeError("Completion-only masking failed")
    stats=trainer.train()
    if not math.isfinite(stats.training_loss) or not any(
            torch.count_nonzero(p).item() for n,p in model.named_parameters() if "lora_B" in n):
        raise RuntimeError("Training produced no usable adapter update")
    report.update(stage="Validating",training_loss=stats.training_loss)
    write_status(folder,report)
    model.peft_config["default"].base_model_name_or_path=name
    model.peft_config["default"].revision=revision
    model.save_pretrained(folder/"adapter",safe_serialization=True,save_embedding_layers=False)
    tokenizer.save_pretrained(folder/"tokenizer")
    model.load_adapter(str(folder/"adapter"),adapter_name="restored",is_trainable=False)
    model.set_adapter("restored")
    report["adapter_sha256"]=td.digest((folder/"adapter"/"adapter_model.safetensors").read_bytes())
    report["adapted"]=score(model,rows)
    if args.generate:
        report["adapted"]["generation"]=generation_score(model,tokenizer,validation[:args.generate],args.adapter)
    if args.test:
        test=records(BytesIO(data),args.adapter,"test")
        with model.disable_adapter():
            report["test_base"]=generation_score(model,tokenizer,test,args.adapter)
        report["test_adapter"]=generation_score(model,tokenizer,test,args.adapter)
    report["stage"]="Complete"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("--adapter",required=True,choices=["a","b"])
    parser.add_argument("--profile",choices=["trial","full"],default="trial")
    parser.add_argument("--revision",default=FULL_REVISION)
    parser.add_argument("--cuda",action="store_true")
    parser.add_argument("--steps",type=int,default=8)
    parser.add_argument("--generate",type=int,default=0,help="Number of validation outputs to decode")
    parser.add_argument("--test",action="store_true",help="Final full-profile held-out generation benchmark")
    args=parser.parse_args()
    if not 1<=args.steps<=2048 or not 0<=args.generate<=256 or (args.test and args.profile!="full"):
        parser.error("Invalid steps, generation count or test profile")
    start=time.perf_counter()
    now=datetime.now(timezone.utc)
    folder=ROOT/".runs"/(now.strftime("%Y%m%d-%H%M%S-%f")+"-"+args.adapter)
    folder.mkdir(parents=True)
    report=dict(started=now.isoformat(),profile=args.profile,adapter=args.adapter,stage="Checking data")
    write_status(folder,report)
    try:
        run(args,folder,report)
    except Exception as exc:
        report.update(stage="Failed",error=type(exc).__name__)
        raise
    finally:
        report["seconds"]=round(time.perf_counter()-start,1)
        write_status(folder,report)
        print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
