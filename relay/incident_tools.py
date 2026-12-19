"""Read-only MCP tools. Run python -m relay.incident_tools logs|git|runbook for stdio."""
import asyncio
import os
import re
import subprocess
import sys
import time

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from relay import integrations, knowledge, observability
from relay.triage import BOOK, clean

logs = FastMCP("mcp-logs")
git = FastMCP("mcp-git")
runbook = FastMCP("mcp-runbook-rag")
SERVERS = {"logs":logs, "git":git, "runbook":runbook}


@logs.tool()
def query_loki(service:str) -> str:
    """Read up to 50 recent lines for a single service from the configured Loki."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",service):
        raise ValueError("Invalid service")
    base = os.environ["RELAY_LOKI_URL"].rstrip("/")
    end = time.time_ns()
    response = httpx.get(base+"/loki/api/v1/query_range", timeout=3,
                         params={"query":'{service="'+service+'"}',"limit":50,
                                 "start":end-900_000_000_000, "end":end,"direction":"backward"})
    streams = response.raise_for_status().json()["data"]["result"]
    lines = sorted((stamp,line) for stream in streams for stamp,line in stream["values"])
    return clean("\n".join(line for _,line in lines))[:5000] or "No recent logs."


@git.tool()
def commit_diff(commit:str) -> str:
    """Read a bounded patch from one configured local Git repository by hexadecimal revision."""
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}",commit):
        raise ValueError("Invalid revision")
    result = subprocess.run(["git","-C",os.environ["RELAY_GIT_REPO"],"--no-pager",
                             "show","--no-ext-diff","--no-textconv","--format=commit %H %s",
                             "--unified=0",commit,"--"],timeout=3,capture_output=True,check=True)
    return clean(result.stdout[:12000].decode("utf8","replace"))[:4000]


@logs.tool()
def kubernetes_logs(service:str) -> str:
    """Read recent logs from a preconfigured service pod."""
    try:
        return integrations.pod_logs(service)
    except Exception:
        raise ValueError("Pod logs unavailable") from None


@git.tool()
def github_commit(commit:str) -> str:
    """Look up one deployment revision in the configured GitHub repository."""
    try:
        return integrations.commit_summary(commit)
    except Exception:
        raise ValueError("Commit unavailable") from None


@logs.tool()
def search_logs(evidence: str, limit: int = 12) -> str:
    """Extract bounded diagnostic lines from one supplied incident stream."""
    lines = clean(evidence[:100000]).splitlines()
    signals = [x[:320] for x in lines if re.search(
        r"ERROR|WARN|timeout|connections|OOMKilled|exception|refused|HTTP 5\d\d|CrashLoop|ImagePull", x, re.I)]
    return "\n".join(signals[-max(1,min(limit,20)):]) or "No matching log lines."


@git.tool()
def lookup_change(evidence: str) -> str:
    """Read revision and change lines from an attached deployment record."""
    changes = [x[:240] for x in clean(evidence[:100000]).splitlines()
               if re.search(r"commit|deploy|changed from|^[-+]\s|revision", x, re.I)]
    return "\n".join(changes[-6:]) or "No attached deployment changes."


@runbook.tool()
def search_runbooks(query: str) -> str:
    """Hybrid retrieval over runbooks and post-mortems with page and chunk citations."""
    signature=next((row[1] for row in BOOK[:-1] if re.search(row[0],query,re.I)),"")
    hits=knowledge.search(signature+" "+query,"Documents",limit=3)
    return "\n\n".join(map(knowledge.cite,hits)) or "No matching local runbook."


async def collect(raw, service="", live=False):
    results = []
    calls = [("logs","search_logs",{"evidence":raw}), ("git","lookup_change",{"evidence":raw})]
    if live and service and os.getenv("RELAY_LOKI_URL"):
        calls.append(("logs","query_loki",{"service":service}))
    match = re.search(r"(?i)\b(?:commit|suspected_commit)[=: ]+([0-9a-f]{7,40})\b",raw)
    if live and match and os.getenv("RELAY_GIT_REPO"):
        calls.append(("git","commit_diff",{"commit":match[1]}))
    if live and service and integrations.available()["kubernetes"]:
        calls.append(("logs","kubernetes_logs",{"service":service}))
    if live and match and integrations.available()["github"]:
        calls.append(("git","github_commit",{"commit":match[1]}))
    calls.append(("runbook","search_runbooks",{}))
    for name, tool, args in calls:
        if name == "runbook":
            args["query"] = (raw[:1500]+"\n"+"\n".join(t["output"] for t in results if t["tool"] in ("query_loki","kubernetes_logs") and t["ok"]))[:3000]
        start = time.perf_counter()
        ok = False
        try:
            async with asyncio.timeout(30 if name=="runbook" else 5):
                async with create_connected_server_and_client_session(SERVERS[name]) as session:
                    result = await session.call_tool(tool, args)
                    ok = not result.isError
                    body = result.content[0].text
        except Exception:
            ok = False
        results.append(dict(server=SERVERS[name].name, tool=tool, ok=ok,
                            ms=round((time.perf_counter()-start)*1000,1),
                            output=body if ok else "Tool unavailable. Review the original evidence."))
        observability.tool(tool,results[-1]["ms"],ok)
    return results


if __name__ == "__main__":
    SERVERS[sys.argv[1]].run(transport="stdio")
