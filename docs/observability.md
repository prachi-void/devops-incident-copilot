# Monitoring Relay

[Back to Relay](../README.md)

Run commands from the repository root.

## Observability and evaluation

Open Observability, run a simulation or ask a question, then refresh Live runs. Expand a trace to inspect workflow nodes, MCP calls, model calls and elapsed times. Child spans overlap their parent. SQLite retains the last 500 traces and 20 replay reports. The dashboard lists the latest 50 traces and aggregates over the retained window. Durations use nearest-rank p95. MCP errors include failed calls even when a fallback lets the workflow succeed.

Model usage comes from the provider response. To estimate costs in USD, set RELAY_GROQ_INPUT_PER_MILLION and RELAY_GROQ_OUTPUT_PER_MILLION to your per-million token rates before starting Relay. Use RELAY_VLLM_INPUT_PER_MILLION and RELAY_VLLM_OUTPUT_PER_MILLION for local inference. Missing data displays a dash. Cost estimates omit storage and retrieval compute.

In Replay evaluation choose Run replays. Eight offline examples exercise the real graph against the current local corpus, including one unknown case. Seven have a single expected document for Recall@3 and MRR@3. This measures classification and retrieval on fixed examples, not production root-cause accuracy. Replays do not create incident records or call Groq. The APIs are GET /api/monitoring and POST /api/evaluations.

LangSmith export is off by default. Set RELAY_LANGSMITH=1 and LANGSMITH_API_KEY in the server environment, optionally set LANGSMITH_PROJECT, then restart. Each investigation or chat exports a summary with incident ID, timings, step names, outcomes and usage. Relay suppresses automatic graph tracing to keep raw state out of the export. Sign in to view local monitoring.

## Prometheus, Grafana and distributed tracing

An administrator can open [the aggregate metrics endpoint](http://127.0.0.1:8791/api/metrics) while signed in. For a local monitoring stack, set RELAY_GRAFANA_PASSWORD to a unique password in the shell environment before the first start. Use the same Compose files when restarting the stack.

```powershell
docker compose -f compose.yaml -f compose.monitoring.yaml up -d --build
```

Sign in to [Grafana](http://127.0.0.1:3000/d/relay-ops) as admin with that password. The Grafana volume retains the account. Run simulations in Relay, then wait for two 10-second scrapes. Trends need recent traffic. [Prometheus alerts](http://127.0.0.1:9090/alerts) cover scrape outages, repeated workflow failures, slow investigations and MCP errors. Rules are in monitoring/alerts.yml. They fire locally. External paging requires a separately configured Alertmanager. The incident intake webhook accepts Alertmanager notifications independently.

The overlay enables a separate unauthenticated scrape listener on container port 9464. Keep the container networks trusted and leave this port unpublished. For a native local scraper set RELAY_METRICS_BIND=127.0.0.1 before startup and scrape http://127.0.0.1:9464/metrics. The listener is off by default. Metrics use fixed workflow, provider, role and tool labels. Counters restart with Relay. The replay gauge appears after running the offline suite. Model duration includes inference and generation. It cannot isolate server-side adapter load time. Check unpriced calls alongside estimated costs.

To export traces, set RELAY_OTLP_TRACES_URL to the full OTLP HTTP endpoint of a trusted collector, including /v1/traces. The collector is optional and runs separately. A supplied W3C traceparent connects upstream spans to each workflow. Expand a live run to see its run ID and optional trace ID. LangSmith uses the same run ID and receives the trace ID when available. OTLP spans contain timings, operation names, outcomes and available usage figures. Relay omits prompt text, tool responses and incident evidence. Trace delivery is asynchronous.
