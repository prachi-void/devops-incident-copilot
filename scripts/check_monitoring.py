"""Verify provisioning and execute every panel query on a disposable Compose deployment."""
import base64
import json
import os
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def fetch(port, path):
    request = Request(f"http://127.0.0.1:{port}"+path)
    if port == 3000:
        credentials = ("admin:"+os.environ["RELAY_GRAFANA_PASSWORD"]).encode()
        request.add_header("Authorization","Basic "+base64.b64encode(credentials).decode())
    with urlopen(request,timeout=5) as response:
        return json.load(response)


def query(expr):
    return fetch(9090,"/api/v1/query?"+urlencode({"query":expr}))["data"]["result"]


for attempt in range(45):
    try:
        dashboard = fetch(3000,"/api/dashboards/uid/relay-ops")["dashboard"]
        assert fetch(3000,"/api/datasources/uid/relay-prom/health")["status"]=="OK"
        assert query('up{job="relay"} == 1')
        assert query("relay_runs_total > 0")
        break
    except (OSError,AssertionError):
        if attempt==44:
            raise
        time.sleep(2)

rules = fetch(9090,"/api/v1/rules")["data"]["groups"]
assert len(rules[0]["rules"])==4
assert len(dashboard["panels"])==12
for panel in dashboard["panels"]:
    for target in panel["targets"]:
        query(target["expr"])
print("Relay scrape, rules, Grafana data source and dashboard queries passed")
