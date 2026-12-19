# Relay incident desk

Open http://127.0.0.1:8791 after starting the service. On this machine double-click start.cmd to restart it when stopped. For a fresh Python 3.12 environment, run these commands in this folder.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe download_models.py
.\start.cmd
```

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

The local question handler supports causes, evidence, changes, impact, next checks and incident lookups. Similar incidents use hybrid ranking over saved evidence, excluding the current incident. For optional model chat, set RELAY_MODEL to the model name served by a local OpenAI-compatible endpoint on 127.0.0.1 port 8000 before starting the server. This sends the selected findings, record context, question and recent chat to that endpoint. Training and adapter routing are future work.

## Alertmanager test

Set RELAY_WEBHOOK_TOKEN in the server environment before starting it. Configure the sender with that bearer token. Without it the endpoint rejects requests. In a PowerShell session with the same environment variable, run

```powershell
$body = '{"alerts":[{"status":"firing","startsAt":"2026-12-19T10:30:00Z","labels":{"alertname":"HighErrorRate","service":"checkout","severity":"critical"}}]}'
Invoke-RestMethod -Uri http://127.0.0.1:8791/api/webhooks/alertmanager -Method Post -Headers @{Authorization="Bearer $env:RELAY_WEBHOOK_TOKEN"} -ContentType application/json -Body $body
```

The incident list refreshes every 15 seconds. Identical labels and startsAt are deduplicated. Resolved notifications are ignored. The webhook is for local testing. Keep the app on loopback with trusted inputs only. There is no user authentication or production isolation.

## Tests

Run `python -m pytest -q` with dependencies installed. The tests use temporary databases.

## Groq

Click Connect Groq and enter your API key in the local password field. A short test completion verifies connectivity. The key is shared by this single-user backend process and is never intentionally written to SQLite or browser storage. Restart or disconnect to discard it. Alternatively set GROQ_API_KEY before startup. An environment key reloads on restart. GROQ_MODEL defaults to openai/gpt-oss-20b.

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

LangSmith export is off by default. Set RELAY_LANGSMITH=1 and LANGSMITH_API_KEY in the server environment, optionally set LANGSMITH_PROJECT, then restart. Each investigation or chat exports a summary with incident ID, timings, step names, outcomes and usage. Relay suppresses automatic graph tracing to keep raw state out of the export. No credentials are required for local monitoring.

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

A distinguishes suspected revisions from build IDs and uses null for missing attribution or impact. B covers PASS, REQUIRE_REVISION, ESCALATE and BLOCK. PASS still requires human approval. The labels are synthetic policy examples, never execution permissions. Training weights are not produced in this phase.

Eight services are assigned to training, one to validation and one to test. Signal wording is held out by split for A. Keep the two adapters on the same release. Combining seeds can mix held-out services into training. The templates repeat, especially for safety checks, so scores on these fixtures are not evidence of production readiness. Evaluate on independent, reviewed incidents before operational use.

The API lists and creates releases at /api/datasets. For a release name, GET /api/datasets/{name} returns the manifest. Preview and download use GET on /preview and /download. POST /verify regenerates and compares every file using the current generator.
