# Relay incident desk

Open http://127.0.0.1:8791 after starting the service. On this machine double-click start.cmd to restart it when stopped. For a fresh Python 3.12 environment, run these commands in this folder.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_models.py
.\start.cmd
```

## Workspace access

On first launch select relay.db.setup beside the database in the sign-in form, or paste its contents into Setup code. Choose a username and a password of at least 12 characters. The first account is the administrator. Relay removes the setup file after registration. Existing incidents stay in the shared workspace. A custom RELAY_DB uses the same path with .setup appended.

For Docker Compose read the code locally with `docker compose exec -T relay cat /data/relay.db.setup`. For the default Helm release use `kubectl -n relay exec relay-desk-0 -- cat /data/relay.db.setup`. Keep this code private.

Open your account in the sidebar to sign out or change your password. Administrators can create members, change roles, disable accounts and inspect audit history.

| Role | Access |
| --- | --- |
| Viewer | Read all incidents, evidence, chat history, knowledge and monitoring |
| Engineer | Viewer access plus incident intake, chat, simulations, replays and training data |
| Approver | Viewer access plus reviewing simulations and approving external actions |
| Admin | All actions including managing users, Groq and knowledge uploads |

Sessions use an HTTP-only cookie with a one-hour lifetime. Sign in again after a server restart. Changing roles or disabling a member revokes their sessions. Password changes revoke previous sessions. Use one worker. Set RELAY_SECURE_COOKIE=1 for HTTPS. The local SQLite audit history records actions, actors, outcomes and selected targets, including reviews. It shares the database trust boundary. There is no tenant isolation or automatic password recovery. The alert webhook still uses its separate bearer token.

## Try an investigation

Choose the payment-service demo. Ask “What changed?” or “What should I check next?” Select Evidence for the input and Timeline for the events. Choose Print / PDF and select Save as PDF in the browser. JSON includes chat and evidence.

Select New investigation, enter checkout-service and paste the following example.

```text
WARN checkout-service pod restarted 4 times
ERROR lastState: OOMKilled
memory limit: 512Mi
```

Try a PNG or JPEG screenshot on Windows with an installed OCR language, or upload a UTF-8 log, YAML, Markdown, JSON or text-based PDF. One file per investigation, 2 MB maximum, 30 PDF pages and 100,000 total characters. OCR reads text only. Remove sensitive information before use. Redaction catches some common key-value patterns only.

## Local architecture

FastAPI serves a static browser interface and the API at /docs. LangGraph runs six steps in triage.py. The first matching signature selects a hypothesis and checklist. Findings are preliminary. Only explicitly labeled suspected commits are recorded. The approval simulation records a decision in SQLite and has no executor. SQLite stores evidence, chats and review history in plaintext in relay.db. Set RELAY_DB to change the path or RELAY_EMPTY=1 before first startup to skip demo seeding.

The local question handler supports causes, evidence, changes, impact, next checks and incident lookups. Similar incidents use hybrid ranking over saved evidence, excluding the current incident. For optional model chat, set RELAY_MODEL to the model name served by a local OpenAI-compatible endpoint on 127.0.0.1 port 8000 before starting the server. This sends the selected findings, record context, question and recent chat to that endpoint. The fine-tuning CLI is separate from model serving. See Phase 7 for adapter routing.

## Alertmanager test

Set RELAY_WEBHOOK_TOKEN in the server environment before starting it. Configure the sender with that bearer token. Without it the endpoint rejects requests. In a PowerShell session with the same environment variable, run

```powershell
$body = '{"alerts":[{"status":"firing","startsAt":"2026-12-19T10:30:00Z","labels":{"alertname":"HighErrorRate","service":"checkout","severity":"critical"}}]}'
Invoke-RestMethod -Uri http://127.0.0.1:8791/api/webhooks/alertmanager -Method Post -Headers @{Authorization="Bearer $env:RELAY_WEBHOOK_TOKEN"} -ContentType application/json -Body $body
```

Signed-in browsers follow incident changes through a long poll. Relay deduplicates alerts by labels and startsAt. A matching resolved notification adds a recovery event without approving or closing remediation. The webhook is for local testing. Keep the app on loopback with trusted inputs only.

## Tests

Run `python -m pytest -q` with dependencies installed. The tests use temporary databases.

## Groq

Click Connect Groq and enter your API key in the local password field. A short test completion verifies connectivity. The key is shared by this workspace process and is never intentionally written to SQLite or browser storage. Restart or disconnect to discard it. Alternatively set GROQ_API_KEY before startup. An environment key reloads on restart. GROQ_MODEL defaults to openai/gpt-oss-20b.

After connecting, check Use Groq for this incident and choose Analyze with Groq. Changing incidents resets this option. A question sends selected incident fields, findings, tool outputs (including retrieved document excerpts and any Git patch), up to six recent chat messages and the question to Groq. Review data first. Redaction is best effort. Responses are saved with the chat. Historical incident searches stay local. Groq cannot execute actions. Keep the server private on loopback.

## Simulation and MCP

Run simulation starts two isolated FastAPI services connected through in-process HTTP. Twelve checkout requests exercise a reduced connection pool, simulated memory exhaustion, a simulated Redis failure or a healthy control. Over 5 percent failures triggers an investigation. No Kubernetes cluster is required.

New investigations use three SDK MCP servers through in-memory transport. Expand MCP evidence to see tool output and elapsed times. Earlier records are unchanged. Run each independently via python incident_tools.py followed by logs, git or runbook for stdio clients. The tools inspect supplied evidence and retrieve local documents using the hybrid index.

Only authenticated Alertmanager intake enables additional optional lookups. Set RELAY_LOKI_URL to a trusted Loki base URL to retrieve up to 50 lines from the last 15 minutes for the service label. Set RELAY_GIT_REPO to a trusted local checkout to inspect a supplied commit or suspected_commit hex label. These connectors are read-only. The Loki connector assumes an accessible endpoint without additional authentication. Leave both unset for offline use.

## Knowledge base

Use Knowledge base to search or upload a runbook or post-mortem. The search accepts natural language and identifiers. Filter by source type or open an incident from the results. Try “cannot download a docker image” or “RedisConnectionException”. In chat, Find runbooks returns cited passages and Find similar incidents compares historical evidence. New investigations retain the retrieval snapshot in MCP evidence. Old records can use the live search through chat.

Run download_models.py once after installing dependencies to fetch the quantized ONNX models Xenova/all-MiniLM-L6-v2 and Xenova/ms-marco-MiniLM-L-6-v2 into .models. No external embedding API is required. Search uses Qdrant in local memory with 384-dimensional cosine and sparse BM25 retrieval, reciprocal rank fusion and cross-encoder reranking. It considers up to 18 hits per branch and reranks up to 12. Results are weighted ranks, not probability estimates. Cutoffs are heuristic. PDF chunks retain page numbers. Each chunk has at most 150 words with a 25-word overlap. Non-PDF files use page 1. The text extractor does not reconstruct complex tables or OCR scanned PDF pages.

The database stores source text and cached embeddings, and Relay rebuilds the Qdrant collection on demand. This setup is for a small local corpus. Removal excludes a document from new searches. Saved incident evidence, exports and chat excerpts can still contain old text. Keep your data local by leaving Groq disabled. Uploaded content is unverified and cannot change the simulator's approval policy.

## Observability and evaluation

Open Observability, run a simulation or ask a question, then refresh Live runs. Expand a trace to inspect workflow nodes, MCP calls, model calls and elapsed times. Child spans overlap their parent. SQLite retains the last 500 traces and 20 replay reports. The dashboard lists the latest 50 traces and aggregates over the retained window. Durations use nearest-rank p95. MCP errors include failed calls even when a fallback lets the workflow succeed.

Model usage comes from the provider response. To estimate costs in USD, set RELAY_GROQ_INPUT_PER_MILLION and RELAY_GROQ_OUTPUT_PER_MILLION to your per-million token rates before starting Relay. Use RELAY_VLLM_INPUT_PER_MILLION and RELAY_VLLM_OUTPUT_PER_MILLION for local inference. Missing data displays a dash. Cost estimates omit storage and retrieval compute.

In Replay evaluation choose Run replays. Eight offline examples exercise the real graph against the current local corpus, including one unknown case. Seven have a single expected document for Recall@3 and MRR@3. This measures classification and retrieval on fixed examples, not production root-cause accuracy. Replays do not create incident records or call Groq. The APIs are GET /api/monitoring and POST /api/evaluations.

LangSmith export is off by default. Set RELAY_LANGSMITH=1 and LANGSMITH_API_KEY in the server environment, optionally set LANGSMITH_PROJECT, then restart. Each investigation or chat exports a summary with incident ID, timings, step names, outcomes and usage. Relay suppresses automatic graph tracing to keep raw state out of the export. Sign in to view local monitoring.

### Prometheus, Grafana and distributed tracing

An administrator can open [the aggregate metrics endpoint](http://127.0.0.1:8791/api/metrics) while signed in. For a local monitoring stack, set RELAY_GRAFANA_PASSWORD to a unique password in the shell environment before the first start. Use the same Compose files when restarting the stack.

```powershell
docker compose -f compose.yaml -f compose.monitoring.yaml up -d --build
```

Sign in to [Grafana](http://127.0.0.1:3000/d/relay-ops) as admin with that password. The Grafana volume retains the account. Run simulations in Relay, then wait for two 10-second scrapes. Trends need recent traffic. [Prometheus alerts](http://127.0.0.1:9090/alerts) cover scrape outages, repeated workflow failures, slow investigations and MCP errors. Rules are in monitoring/alerts.yml. They fire locally. External paging requires a separately configured Alertmanager. The incident intake webhook accepts Alertmanager notifications independently.

The overlay enables a separate unauthenticated scrape listener on container port 9464. Keep the container networks trusted and leave this port unpublished. For a native local scraper set RELAY_METRICS_BIND=127.0.0.1 before startup and scrape http://127.0.0.1:9464/metrics. The listener is off by default. Metrics use fixed workflow, provider, role and tool labels. Counters restart with Relay. The replay gauge appears after running the offline suite. Model duration includes inference and generation. It cannot isolate server-side adapter load time. Check unpriced calls alongside estimated costs.

To export traces, set RELAY_OTLP_TRACES_URL to the full OTLP HTTP endpoint of a trusted collector, including /v1/traces. The collector is optional and runs separately. A supplied W3C traceparent connects upstream spans to each workflow. Expand a live run to see its run ID and optional trace ID. LangSmith uses the same run ID and receives the trace ID when available. OTLP spans contain timings, operation names, outcomes and available usage figures. Relay omits prompt text, tool responses and incident evidence. Trace delivery is asynchronous.

### Live incident integrations

All connectors are opt-in. Configure environment variables on the server, then restart. The account panel reports which settings are present. It does not test credentials. The Compose service accepts the variables below and Helm reads them from existingSecret. Keep credentials out of source control. Each workspace uses one repository and one Slack webhook.

| Connector | Configuration | Behavior |
| --- | --- | --- |
| GitHub lookup | RELAY_GITHUB_REPO set to owner/repository and RELAY_GITHUB_TOKEN with repository contents read access | An authenticated alert carrying a hexadecimal suspected_commit, commit or git_sha triggers a lookup. Evidence includes the full revision, first message line and up to 12 filenames. This associates the deployment with the alert without proving causality. |
| Kubernetes | RELAY_KUBE_URL, RELAY_KUBE_TOKEN and RELAY_KUBE_PODS | Map service labels to explicit pods and containers. Give the token get access to pods/log for those pods only. The reader requests up to 50 lines from the last 15 minutes and caps the response at 12,000 bytes. Refresh the mapping after pod replacement. |
| Slack | RELAY_SLACK_WEBHOOK and RELAY_SLACK_CHANNEL | Set the channel label to match the configured webhook destination. The webhook determines actual delivery. The message contains the incident ID, source, priority and review status. |
| GitHub draft PR | RELAY_GITHUB_REPO, RELAY_GITHUB_PR_TOKEN, RELAY_PR_HEAD and RELAY_PR_BASE | Use a separate credential with branch read and pull request write permissions. Choose two existing branches in the configured repository. Relay opens a draft from the prepared branch. It does not generate, commit or merge code. |

Example pod mapping for the service cart

```json
{"cart":"shop/cart-1/web"}
```

Use an HTTPS Kubernetes API with a trusted certificate. A native server can set RELAY_KUBE_CA to a CA bundle path. Containers using a private CA require a mounted certificate and matching path. Relay adds retrieved evidence to the shared workspace. Review the evidence before opting into Groq chat.

Open an incident as an approver or admin. Under External actions, preview the exact Slack text or draft PR details. Confirm separately for each destination. Relay rechecks both branch tips before requesting the draft. GitHub branches may move after verification. Review the final diff in GitHub. Each action has one delivery attempt per incident. Check the external destination before manual follow-up if delivery is unknown or remains pending after an interruption. The timeline records the operator and outcome. A simulation approval alone never sends a message or creates a PR.

## Phase 5 · Adapter training data

Open **Training data**, choose a seed (default 42) and select **Generate**. Preview each adapter and split, inspect the service assignments and label counts, then select **Verify archive** and **Download ZIP**. The same seed with the same generator and dependencies reproduces the same six UTF-8 JSONL files. Generated ZIPs stay under the ignored .training folder. No Groq key, GPU, saved chats, uploaded files or incident database are needed for the generator.

From the project folder, run the following commands to generate and verify locally.

~~~powershell
python training_data.py --seed 42
$release = Get-ChildItem .training -Filter 'relay-v1-42-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
python training_data.py --verify $release.FullName
~~~

The ZIP has adapter_a and adapter_b directories with train.jsonl, validation.jsonl and test.jsonl, plus manifest.json with SHA-256 digests, source, version, seed, service mapping and counts. Each line has a messages array with a system instruction, user input and a JSON-encoded assistant answer. Use only train.jsonl for fitting. Select settings on validation.jsonl and reserve test.jsonl for final evaluation.

| Task | Train | Validation | Test |
| --- | ---: | ---: | ---: |
| A · Normalize logs for QLoRA | 2,048 | 256 | 256 |
| B · Review structured changes for LoRA | 2,048 | 256 | 256 |

A distinguishes suspected revisions from build IDs and uses null for missing attribution or impact. B covers PASS, REQUIRE_REVISION, ESCALATE and BLOCK. PASS still requires human approval. The labels are synthetic policy examples, never execution permissions. This generator produces examples only.

Eight services are assigned to training, one to validation and one to test. Signal wording is held out by split for A. Keep the two adapters on the same release. Combining seeds can mix held-out services into training. The templates repeat, especially for safety checks, so scores on these fixtures are not evidence of production readiness. Evaluate on independent, reviewed incidents before operational use.

The API lists and creates releases at /api/datasets. For a release name, GET /api/datasets/{name} returns the manifest. Preview and download use GET on /preview and /download. POST /verify regenerates and compares every file using the current generator.

## Phase 6 · Supervised adapter training

Training runs in a separate Python environment. Keep the app environment intact. With Python 3.12 on Windows, use these PowerShell commands from the project folder.

~~~powershell
python -m venv .venv-train
$train = ".\.venv-train\Scripts\python.exe"
& $train -m pip install -r requirements-training.txt
& $train training_data.py --seed 42
$data = (Get-ChildItem .training -Filter 'relay-v1-42-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
& $train finetune.py $data --adapter a --steps 8 --generate 1
& $train finetune.py $data --adapter b --steps 8 --generate 1
~~~

The trial uses the pinned SmolLM2-135M-Instruct checkpoint and CPU by default. The first run downloads the checkpoint unless the matching snapshot is already in .models/smol. Adapter A uses BitsAndBytes 4-bit NF4 with double quantization. Adapter B freezes the unquantized base. Both trial runs train rank-8 attention query and value adapters in the last six blocks. The purpose is to exercise the training, save and reload paths on limited hardware. The trial uses one example per step and four validation examples. It is not a deployment benchmark.

For a full run, use a machine with a compatible CUDA GPU and enough memory for the 7B model. Install a CUDA build of the pinned PyTorch version for that machine, then install the remaining training dependencies. Run both commands against the same verified ZIP.

~~~powershell
& $train finetune.py $data --adapter a --profile full --generate 16
& $train finetune.py $data --adapter b --profile full --generate 16
~~~

Both full runs target the same pinned Qwen2.5-7B-Instruct revision, rank 16 and all attention projections. Each uses one pass over the 2,048 training rows, gradient accumulation of 8 and checkpointing. The 256 validation examples are scored independently. Set --test only for a final full run with frozen choices. It decodes all 256 held-out examples both before and after adaptation. The training script does not submit paid jobs, publish checkpoints or change the live model.

Open Training data, select the matching release and expand Fine-tuning runs. Refresh runs to see step counts, status and validation scores. Each local .runs directory includes status.json. Successful runs include a PEFT adapter folder and tokenizer files. A run is tied to the full ZIP digest. The training and application environments share this folder without loading PyTorch into the web server.

The trainer verifies the ZIP, renders model-specific chat templates, and checks that the loss mask covers only assistant tokens. Baseline scores use the same base precision as the corresponding adapter. Validation loss and next-token accuracy use the correct preceding tokens. They cannot measure complete JSON output quality. Use --generate to compare greedy outputs against the schema and expected JSON. Malformed answers count as misses. For safety verification, check false passes alongside invalid outputs. No generated answer can approve an infrastructure change.

## Phase 7 · Shared model inference

Open **Observability → Inference** to inspect local adapters, quality checks and benchmark timings. GET /api/inference exposes the same summary. Live specialist routing is off by default. General chat uses rules unless a local base model or Groq is selected. When both are configured, the optional Groq fallback applies to local chat failures only. Changing incidents clears cloud consent. No automatic cloud fallback exists for adapter calls, replay or benchmarking.

### Local CPU benchmark

In the training environment, supply the folder names of the two completed runs from .runs and the exact Phase 5 ZIP used to train them. The example uses the PowerShell variables from Phase 6.

~~~powershell
$a = Read-Host "Adapter A run folder name"
$b = Read-Host "Adapter B run folder name"
& $train serve_adapters.py cpu --a $a --b $b --archive $data --rows 4
& $train serve_adapters.py plan --a $a --b $b
~~~

The CPU comparison loads one unquantized SmolLM2 trial base and both PEFT adapters. This differs from the NF4 base used during A's training. The benchmark decodes validation prompts in pairs (A, A, B, B), measures adapter selection separately from end-to-end request time and writes aggregate metrics and numeric samples into .runs/benchmarks. The first request is separate. Different prompt and output lengths affect timings. Do not interpret the difference between the two request medians as the cost of an adapter switch. Response validity and exact matches are distinct from transport errors.

### Linux GPU serving

Use a separate Linux GPU environment with a compatible vLLM installation. Keep the training environment separate. Run Relay, the launcher and benchmark on the same trusted host with the same project folder and local artifacts. Supply A_RUN, B_RUN and ARCHIVE as environment variables containing the two training folder names and ZIP path. Run the launcher from the application environment with the vllm executable available on PATH.

~~~bash
python serve_adapters.py plan --a "$A_RUN" --b "$B_RUN"
python serve_adapters.py serve --a "$A_RUN" --b "$B_RUN"
~~~

The launcher checks the two training records, pinned base model revision, LoRA ranks, weight checksums and common dataset digest. It registers both adapters with names derived from the configuration and weight contents. It binds to 127.0.0.1:8000. Use a second terminal for qualification. The client checks /v1/models and posts each prompt to /v1/chat/completions, selecting the adapter by its registered model ID. Only end-to-end latency is available through this API.

~~~bash
python serve_adapters.py vllm --a "$A_RUN" --b "$B_RUN" --archive "$ARCHIVE" --rows 256
export RELAY_ADAPTER_A="$A_RUN" RELAY_ADAPTER_B="$B_RUN"
export RELAY_MODEL="Qwen/Qwen2.5-7B-Instruct"
python -m uvicorn app:app --host 127.0.0.1 --port 8791
~~~

Relay allows only full-profile pairs with the latest matching vLLM report, 256 validation samples per adapter, all schema-valid, zero request failures, at least 90 percent exact matches on each task and no false passes on negative safety cases. These are initial conservative thresholds, not a production certification. Running a shorter benchmark for the same pair invalidates the previous qualification until a complete passing run. The local filesystem and loopback server are trusted. Never expose the server directly to the public internet.

Adapter A may classify otherwise unknown signals. A predicted service must agree with the incident. Only the rules extract commit attribution. Adapter B can withhold a proposal, never grant permission. Current checklist proposals have no verified rollback or prechecks and an unsupported PASS is rejected. If a specialist is unavailable or returns malformed JSON the rules remain in effect. Remediation stays simulated.

## Phase 8 · Container runtime

With a Linux Docker engine and Compose v2, run `docker compose up --build --wait` and open http://127.0.0.1:8791. If the native app already uses that port, set `$env:RELAY_PORT="8792"` in PowerShell first and open port 8792. Use `docker compose down` to stop the stack while keeping the named volume.

The default starts with an empty incident list. Select Run simulation to create an incident. SQLite, uploaded knowledge, generated datasets and run reports share the /data volume. Existing workstation files are excluded from the build. Back up this volume before upgrades. Deleting the volume deletes its data. Keep the port on loopback and use trusted inputs.

The runtime runs one non-root worker with read-only application files. The image contains the verified ONNX models and English Tesseract OCR. GPU training and vLLM remain separate. Optional GROQ_API_KEY, GROQ_MODEL and RELAY_WEBHOOK_TOKEN come from the local environment. Keep secrets out of the image, repository and logs.

GET /health/live checks process availability. GET /health/ready checks SQLite and the local encoder and reranker. GitHub Actions runs tests, builds the image and recreates a disposable container to verify persistence. The smoke test creates a synthetic incident. Use it only in an isolated deployment.

### Kubernetes and Helm

The Linux container CI job deploys Relay on an ephemeral kind cluster, creates a simulated incident, replaces the pod and reads the same incident from the persistent volume. A successful run attaches the Helm chart and rendered manifests as the relay-kubernetes artifact. This test does not connect to your own cluster.

For a local deployment with Docker, kind, kubectl and Helm 3, run these commands in Bash from the repository root. The named cluster must be new.

~~~bash
docker compose build
kind create cluster --name relay-dev
kind load docker-image relay:local --name relay-dev
bash scripts/deploy.sh kind-relay-dev relay --set image.pullPolicy=Never
kubectl --context kind-relay-dev -n relay port-forward service/relay-desk 8791:8791
~~~

Open http://127.0.0.1:8791. To choose another local port, change the first number in the port-forward command. For a different cluster, supply an existing trusted context and namespace to scripts/deploy.sh. Set image.repository and image.digest to a private image you have already published. The chart defaults to the local image. Provide registry authentication through imagePullSecrets and an optional pre-existing application Secret through existingSecret. That Secret may contain GROQ_API_KEY and RELAY_WEBHOOK_TOKEN. Do not put secret values in the chart.

The Helm deployment uses a single StatefulSet pod, a headless internal service and a 5 GiB ReadWriteOnce claim. It requires a default storage class or a storage.storageClass value. The default ingress-deny NetworkPolicy requires a supporting network plugin. Use a trusted cluster with restricted port-forward permissions. Do not expose it through a public ingress. The deployment script waits for readiness and requests automatic rollback on failed upgrades. For manual recovery inspect Helm history, select a known-good revision and back up the data before rolling back. Helm rollbacks do not restore SQLite data. Uninstalling the release normally leaves the StatefulSet claim behind. Deleting the namespace or kind cluster can destroy that data.
