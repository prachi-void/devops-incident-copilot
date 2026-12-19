# Architecture and investigation workflow

[Back to Relay](../README.md)

Run commands from the repository root.

## Local architecture

FastAPI serves a static browser interface and the API at /docs. LangGraph runs six steps in [relay/triage.py](../relay/triage.py). The first matching signature selects a hypothesis and checklist. Findings are preliminary. Only explicitly labeled suspected commits are recorded. The approval simulation records a decision in SQLite and has no executor. SQLite stores evidence, chats and review history in plaintext in relay.db. Set RELAY_DB to change the path or RELAY_EMPTY=1 before first startup to skip demo seeding.

The local question handler supports causes, evidence, changes, impact, next checks and incident lookups. Similar incidents use hybrid ranking over saved evidence, excluding the current incident. For optional model chat, set RELAY_MODEL to the model name served by a local OpenAI-compatible endpoint on 127.0.0.1 port 8000 before starting the server. This sends the selected findings, record context, question and recent chat to that endpoint. The fine-tuning CLI is separate from model serving. See [shared model inference](training.md#shared-model-inference) for adapter routing.

## Simulation and MCP

Run simulation starts two isolated FastAPI services connected through in-process HTTP. Twelve checkout requests exercise a reduced connection pool, simulated memory exhaustion, a simulated Redis failure or a healthy control. Over 5 percent failures triggers an investigation. No Kubernetes cluster is required.

New investigations use three SDK MCP servers through in-memory transport. Expand MCP evidence to see tool output and elapsed times. Earlier records are unchanged. Run each independently via `python -m relay.incident_tools` followed by logs, git or runbook for stdio clients. The tools inspect supplied evidence and retrieve local documents using the hybrid index.

Only authenticated Alertmanager intake enables additional optional lookups. Set RELAY_LOKI_URL to a trusted Loki base URL to retrieve up to 50 lines from the last 15 minutes for the service label. Set RELAY_GIT_REPO to a trusted local checkout to inspect a supplied commit or suspected_commit hex label. These connectors are read-only. The Loki connector assumes an accessible endpoint without additional authentication. Leave both unset for offline use.

## Knowledge base

Use Knowledge base to search or upload a runbook or post-mortem. The search accepts natural language and identifiers. Filter by source type or open an incident from the results. Try “cannot download a docker image” or “RedisConnectionException”. In chat, Find runbooks returns cited passages and Find similar incidents compares historical evidence. New investigations retain the retrieval snapshot in MCP evidence. Old records can use the live search through chat.

Run `python -m relay.download_models` once after installing dependencies to fetch the quantized ONNX models Xenova/all-MiniLM-L6-v2 and Xenova/ms-marco-MiniLM-L-6-v2 into .models. No external embedding API is required. Search uses Qdrant in local memory with 384-dimensional cosine and sparse BM25 retrieval, reciprocal rank fusion and cross-encoder reranking. It considers up to 18 hits per branch and reranks up to 12. Results are weighted ranks, not probability estimates. Cutoffs are heuristic. PDF chunks retain page numbers. Each chunk has at most 150 words with a 25-word overlap. Non-PDF files use page 1. The text extractor does not reconstruct complex tables or OCR scanned PDF pages.

The database stores source text and cached embeddings, and Relay rebuilds the Qdrant collection on demand. This setup is for a small local corpus. Removal excludes a document from new searches. Saved incident evidence, exports and chat excerpts can still contain old text. Keep your data local by leaving Groq disabled. Uploaded content is unverified and cannot change the simulator's approval policy.
