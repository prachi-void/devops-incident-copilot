# Adapter training and serving

[Back to Relay](../README.md)

Run commands from the repository root.

## Adapter training data

Open **Training data**, choose a seed (default 42) and select **Generate**. Preview each adapter and split, inspect the service assignments and label counts, then select **Verify archive** and **Download ZIP**. The same seed with the same generator and dependencies reproduces the same six UTF-8 JSONL files. Generated ZIPs stay under the ignored .training folder. No Groq key, GPU, saved chats, uploaded files or incident database are needed for the generator.

From the project folder, run the following commands to generate and verify locally.

~~~powershell
python -m relay.ml.training_data --seed 42
$release = Get-ChildItem .training -Filter 'relay-v1-42-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
python -m relay.ml.training_data --verify $release.FullName
~~~

The ZIP has adapter_a and adapter_b directories with train.jsonl, validation.jsonl and test.jsonl, plus manifest.json with SHA-256 digests, source, version, seed, service mapping and counts. Each line has a messages array with a system instruction, user input and a JSON-encoded assistant answer. Use only train.jsonl for fitting. Select settings on validation.jsonl and reserve test.jsonl for final evaluation.

| Task | Train | Validation | Test |
| --- | ---: | ---: | ---: |
| A · Normalize logs for QLoRA | 2,048 | 256 | 256 |
| B · Review structured changes for LoRA | 2,048 | 256 | 256 |

A distinguishes suspected revisions from build IDs and uses null for missing attribution or impact. B covers PASS, REQUIRE_REVISION, ESCALATE and BLOCK. PASS still requires human approval. The labels are synthetic policy examples, never execution permissions. This generator produces examples only.

Eight services are assigned to training, one to validation and one to test. Signal wording is held out by split for A. Keep the two adapters on the same release. Combining seeds can mix held-out services into training. The templates repeat, especially for safety checks, so scores on these fixtures are not evidence of production readiness. Evaluate on independent, reviewed incidents before operational use.

The API lists and creates releases at /api/datasets. For a release name, GET /api/datasets/{name} returns the manifest. Preview and download use GET on /preview and /download. POST /verify regenerates and compares every file using the current generator.

## Supervised adapter training

Training runs in a separate Python environment. Keep the app environment intact. With Python 3.12 on Windows, use these PowerShell commands from the project folder.

~~~powershell
python -m venv .venv-train
$train = ".\.venv-train\Scripts\python.exe"
& $train -m pip install -r requirements-training.txt
& $train -m relay.ml.training_data --seed 42
$data = (Get-ChildItem .training -Filter 'relay-v1-42-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
& $train -m relay.ml.finetune $data --adapter a --steps 8 --generate 1
& $train -m relay.ml.finetune $data --adapter b --steps 8 --generate 1
~~~

The trial uses the pinned SmolLM2-135M-Instruct checkpoint and CPU by default. The first run downloads the checkpoint unless the matching snapshot is already in .models/smol. Adapter A uses BitsAndBytes 4-bit NF4 with double quantization. Adapter B freezes the unquantized base. Both trial runs train rank-8 attention query and value adapters in the last six blocks. The purpose is to exercise the training, save and reload paths on limited hardware. The trial uses one example per step and four validation examples. It is not a deployment benchmark.

For a full run, use a machine with a compatible CUDA GPU and enough memory for the 7B model. Install a CUDA build of the pinned PyTorch version for that machine, then install the remaining training dependencies. Run both commands against the same verified ZIP.

~~~powershell
& $train -m relay.ml.finetune $data --adapter a --profile full --generate 16
& $train -m relay.ml.finetune $data --adapter b --profile full --generate 16
~~~

Both full runs target the same pinned Qwen2.5-7B-Instruct revision, rank 16 and all attention projections. Each uses one pass over the 2,048 training rows, gradient accumulation of 8 and checkpointing. The 256 validation examples are scored independently. Set --test only for a final full run with frozen choices. It decodes all 256 held-out examples both before and after adaptation. The training script does not submit paid jobs, publish checkpoints or change the live model.

Open Training data, select the matching release and expand Fine-tuning runs. Refresh runs to see step counts, status and validation scores. Each local .runs directory includes status.json. Successful runs include a PEFT adapter folder and tokenizer files. A run is tied to the full ZIP digest. The training and application environments share this folder without loading PyTorch into the web server.

The trainer verifies the ZIP, renders model-specific chat templates, and checks that the loss mask covers only assistant tokens. Baseline scores use the same base precision as the corresponding adapter. Validation loss and next-token accuracy use the correct preceding tokens. They cannot measure complete JSON output quality. Use --generate to compare greedy outputs against the schema and expected JSON. Malformed answers count as misses. For safety verification, check false passes alongside invalid outputs. No generated answer can approve an infrastructure change.

## Shared model inference

Open **Observability → Inference** to inspect local adapters, quality checks and benchmark timings. GET /api/inference exposes the same summary. Live specialist routing is off by default. General chat uses rules unless a local base model or Groq is selected. When both are configured, the optional Groq fallback applies to local chat failures only. Changing incidents clears cloud consent. No automatic cloud fallback exists for adapter calls, replay or benchmarking.

### Local CPU benchmark

In the training environment, supply the folder names of the two completed runs from .runs and the exact dataset ZIP used to train them. The example uses the PowerShell variables from the supervised training section.

~~~powershell
$a = Read-Host "Adapter A run folder name"
$b = Read-Host "Adapter B run folder name"
& $train -m relay.ml.serve_adapters cpu --a $a --b $b --archive $data --rows 4
& $train -m relay.ml.serve_adapters plan --a $a --b $b
~~~

The CPU comparison loads one unquantized SmolLM2 trial base and both PEFT adapters. This differs from the NF4 base used during A's training. The benchmark decodes validation prompts in pairs (A, A, B, B), measures adapter selection separately from end-to-end request time and writes aggregate metrics and numeric samples into .runs/benchmarks. The first request is separate. Different prompt and output lengths affect timings. Do not interpret the difference between the two request medians as the cost of an adapter switch. Response validity and exact matches are distinct from transport errors.

### Linux GPU serving

Use a separate Linux GPU environment with a compatible vLLM installation. Keep the training environment separate. Run Relay, the launcher and benchmark on the same trusted host with the same project folder and local artifacts. Supply A_RUN, B_RUN and ARCHIVE as environment variables containing the two training folder names and ZIP path. Run the launcher from the application environment with the vllm executable available on PATH.

~~~bash
python -m relay.ml.serve_adapters plan --a "$A_RUN" --b "$B_RUN"
python -m relay.ml.serve_adapters serve --a "$A_RUN" --b "$B_RUN"
~~~

The launcher checks the two training records, pinned base model revision, LoRA ranks, weight checksums and common dataset digest. It registers both adapters with names derived from the configuration and weight contents. It binds to 127.0.0.1:8000. Use a second terminal for qualification. The client checks /v1/models and posts each prompt to /v1/chat/completions, selecting the adapter by its registered model ID. Only end-to-end latency is available through this API.

~~~bash
python -m relay.ml.serve_adapters vllm --a "$A_RUN" --b "$B_RUN" --archive "$ARCHIVE" --rows 256
export RELAY_ADAPTER_A="$A_RUN" RELAY_ADAPTER_B="$B_RUN"
export RELAY_MODEL="Qwen/Qwen2.5-7B-Instruct"
python -m uvicorn app:app --host 127.0.0.1 --port 8791
~~~

Relay allows only full-profile pairs with the latest matching vLLM report, 256 validation samples per adapter, all schema-valid, zero request failures, at least 90 percent exact matches on each task and no false passes on negative safety cases. These are initial conservative thresholds, not a production certification. Running a shorter benchmark for the same pair invalidates the previous qualification until a complete passing run. The local filesystem and loopback server are trusted. Never expose the server directly to the public internet.

Adapter A may classify otherwise unknown signals. A predicted service must agree with the incident. Only the rules extract commit attribution. Adapter B can withhold a proposal, never grant permission. Current checklist proposals have no verified rollback or prechecks and an unsupported PASS is rejected. If a specialist is unavailable or returns malformed JSON the rules remain in effect. Remediation stays simulated.
