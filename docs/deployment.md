# Deploying Relay

[Back to Relay](../README.md)

Run commands from the repository root.

## Container runtime

With a Linux Docker engine and Compose v2, run `docker compose up --build --wait` and open http://127.0.0.1:8791. If the native app already uses that port, set `$env:RELAY_PORT="8792"` in PowerShell first and open port 8792. Use `docker compose down` to stop the stack while keeping the named volume.

The default starts with an empty incident list. Select Run simulation to create an incident. SQLite, uploaded knowledge, generated datasets and run reports share the /data volume. Existing workstation files are excluded from the build. Back up this volume before upgrades. Deleting the volume deletes its data. Keep the port on loopback and use trusted inputs.

The runtime runs one non-root worker with read-only application files. The image contains the verified ONNX models and English Tesseract OCR. GPU training and vLLM remain separate. Optional GROQ_API_KEY, GROQ_MODEL and RELAY_WEBHOOK_TOKEN come from the local environment. Keep secrets out of the image, repository and logs.

GET /health/live checks process availability. GET /health/ready checks SQLite and the local encoder and reranker. GitHub Actions runs tests, builds the image and recreates a disposable container to verify persistence. The smoke test creates a synthetic incident. Use it only in an isolated deployment.

## Kubernetes and Helm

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
