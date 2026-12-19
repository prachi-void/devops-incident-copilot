# Alerts and external services

[Back to Relay](../README.md)

Run commands from the repository root.

## Alertmanager test

Set RELAY_WEBHOOK_TOKEN in the server environment before starting it. Configure the sender with that bearer token. Without it the endpoint rejects requests. In a PowerShell session with the same environment variable, run

```powershell
$body = '{"alerts":[{"status":"firing","startsAt":"2026-12-19T10:30:00Z","labels":{"alertname":"HighErrorRate","service":"checkout","severity":"critical"}}]}'
Invoke-RestMethod -Uri http://127.0.0.1:8791/api/webhooks/alertmanager -Method Post -Headers @{Authorization="Bearer $env:RELAY_WEBHOOK_TOKEN"} -ContentType application/json -Body $body
```

Signed-in browsers follow incident changes through a long poll. Relay deduplicates alerts by labels and startsAt. A matching resolved notification adds a recovery event without approving or closing remediation. The webhook is for local testing. Keep the app on loopback with trusted inputs only.

## Live incident integrations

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

## Groq

Click Connect Groq and enter your API key in the local password field. A short test completion verifies connectivity. The key is shared by this workspace process and is never intentionally written to SQLite or browser storage. Restart or disconnect to discard it. Alternatively set GROQ_API_KEY before startup. An environment key reloads on restart. GROQ_MODEL defaults to openai/gpt-oss-20b.

After connecting, check Use Groq for this incident and choose Analyze with Groq. Changing incidents resets this option. A question sends selected incident fields, findings, tool outputs (including retrieved document excerpts and any Git patch), up to six recent chat messages and the question to Groq. Review data first. Redaction is best effort. Responses are saved with the chat. Historical incident searches stay local. Groq cannot execute actions. Keep the server private on loopback.
