# Relay incident desk

Relay helps an on-call engineer investigate an alert, inspect supporting logs and runbooks, and review a proposed response. It runs locally with FastAPI, LangGraph, MCP and SQLite. Groq and local model adapters are optional.

Remediation commands run in simulation only. Separately configured Slack messages and GitHub draft pull requests require explicit approval.

## Quick start

Use Python 3.12 on Windows. Run these commands from the repository root in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m relay.download_models
.\start.cmd
```

Open [Relay](http://127.0.0.1:8791). To restart the service later, double-click `start.cmd`.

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

## Guides

| Task | Guide |
| --- | --- |
| Follow an incident through LangGraph, MCP and runbook retrieval | [Architecture](docs/architecture.md) |
| Connect Alertmanager, Kubernetes, GitHub, Slack or Groq | [Integrations](docs/integrations.md) |
| Inspect traces, replay results, token costs and alerts | [Observability](docs/observability.md) |
| Generate datasets, fine-tune adapters and serve them with vLLM | [Training and inference](docs/training.md) |
| Run Docker Compose or deploy the Helm chart | [Deployment](docs/deployment.md) |

## Repository layout

| Path | Contents |
| --- | --- |
| [app.py](app.py) | FastAPI entry point, incident storage and routes |
| [relay/](relay/) | Triage, access control, retrieval, integrations and telemetry |
| [relay/ml/](relay/ml/) | Dataset tools, adapter registry, training and inference |
| [static/](static/) | Browser interface |
| [tests/](tests/) | Automated tests and shared fixtures |
| [scripts/](scripts/) | Windows OCR, deployment and smoke checks |
| [deploy/relay/](deploy/relay/) | Kubernetes Helm chart |
| [monitoring/](monitoring/) | Prometheus rules and Grafana dashboard |

Local databases, setup codes, model weights, generated datasets and training runs stay outside Git. Their default locations are unchanged.

## Tests

After setup, run `.\.venv\Scripts\python.exe -m pytest -q` from the repository root. The test suite uses temporary databases. [GitHub Actions](.github/workflows/ci.yml) also checks the container, monitoring stack and Kubernetes recovery.
