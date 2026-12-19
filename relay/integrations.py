"""Operator-configured connectors. Alert data cannot select a destination."""
import hashlib
import json
import os
import re
import ssl
from urllib.parse import quote

import httpx
from fastapi import HTTPException

from relay.triage import clean


def repository():
    repo = os.getenv("RELAY_GITHUB_REPO", "")
    if not re.fullmatch(r"[\w-]+/[a-zA-Z0-9_][a-zA-Z0-9_.-]*", repo, re.ASCII):
        raise ValueError("Configure the GitHub repository")
    return repo


def github(path, body=None, *, draft=False):
    key = os.environ["RELAY_GITHUB_PR_TOKEN" if draft else "RELAY_GITHUB_TOKEN"]
    url = "https://api.github.com/repos/"+repository()+path
    headers = {"Authorization":"Bearer "+key, "Accept":"application/vnd.github+json"}
    response = httpx.request("GET" if body is None else "POST", url, headers=headers,
                             json=body, timeout=4, trust_env=False, follow_redirects=False)
    return response.raise_for_status().json()


def commit_summary(commit):
    if not re.fullmatch("[a-fA-F0-9]{7,40}", commit):
        raise ValueError("Invalid commit")
    data = github("/commits/"+commit)
    sha = data["sha"]
    if not re.fullmatch("[a-f0-9]{40}", sha) or not sha.startswith(commit.lower()):
        raise ValueError("Unexpected revision")
    files = [f["filename"] for f in data.get("files", [])[:12]]
    return clean("\n".join([repository()+" deployment candidate "+sha,
                            data["commit"]["message"].splitlines()[0][:240], *files]))[:2000]


def pod_logs(service):
    # An exact mapping prevents untrusted alert labels from enumerating cluster resources.
    mapping = json.loads(os.environ["RELAY_KUBE_PODS"])
    namespace, pod, container = mapping[service].split("/")
    if not all(re.fullmatch("[a-z0-9][a-z0-9.-]{0,251}", v) for v in (namespace,pod,container)):
        raise ValueError("Invalid pod configuration")
    base = os.environ["RELAY_KUBE_URL"].rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", base):
        raise ValueError("Expected an HTTPS Kubernetes API")
    url = f"{base}/api/v1/namespaces/{namespace}/pods/{pod}/log"
    headers = {"Authorization":"Bearer "+os.environ["RELAY_KUBE_TOKEN"]}
    verify = ssl.create_default_context(cafile=os.getenv("RELAY_KUBE_CA") or None)
    response = httpx.get(url, params=dict(container=container, tailLines=50, sinceSeconds=900,
                                          limitBytes=12000), headers=headers, verify=verify,
                         follow_redirects=False, timeout=4, trust_env=False)
    return clean(response.raise_for_status().text[:12000])[:5000] or "No recent pod logs."


def slack_url():
    url = os.environ["RELAY_SLACK_WEBHOOK"]
    if not re.fullmatch(r"https://hooks\.slack\.com/services/[\w-]+/[\w-]+/[\w-]+", url):
        raise ValueError("Invalid Slack configuration")
    return url


def available():
    def configured(*keys):
        return all(os.getenv("RELAY_"+k) for k in keys)
    return dict(github=configured("GITHUB_REPO","GITHUB_TOKEN"),
                kubernetes=configured("KUBE_URL","KUBE_TOKEN","KUBE_PODS"),
                slack=configured("SLACK_WEBHOOK","SLACK_CHANNEL"),
                draft=configured("GITHUB_REPO","GITHUB_PR_TOKEN","PR_HEAD","PR_BASE"),
                alertmanager=configured("WEBHOOK_TOKEN"))


def preview(item, action):
    if action not in ("slack","draft") or not available()[action]:
        raise HTTPException(409,"This connector is not configured.")
    incident = item["id"]
    try:
        if action == "slack":
            destination = slack_url()
            text = f"Relay {incident} | {item['source']} | {item['priority']} | {item['status']}"
            plan = dict(channel=os.environ["RELAY_SLACK_CHANNEL"], text=text)
        else:
            destination = repository()
            head,base = os.environ["RELAY_PR_HEAD"], os.environ["RELAY_PR_BASE"]
            for ref in (head,base):
                if not re.fullmatch(r"[\w-][\w./-]{0,150}",ref) or ".." in ref or head==base:
                    raise ValueError()
            def revision(ref):
                sha = github("/branches/"+quote(ref,safe=""),draft=True)["commit"]["sha"]
                if not re.fullmatch("[0-9a-f]{40}",sha):
                    raise ValueError()
                return sha
            plan = dict(repository=destination,head_sha=revision(head),base_sha=revision(base),
                        payload=dict(head=head,base=base,draft=True,title=f"Review remediation for {incident}",
                                     body=f"Relay incident {incident}. Verify the changes and rollback plan before merging."))
            if plan["head_sha"]==plan["base_sha"]:
                raise HTTPException(409,"The two branches point to the same commit.")
        context = [item["status"],item.get("resolved_at")]
        serialized = json.dumps([incident,action,destination,plan,context],sort_keys=True)
        return dict(plan=plan, context=context, revision=hashlib.sha256(serialized.encode()).hexdigest())
    except (ValueError,KeyError,TypeError,httpx.HTTPError):
        raise HTTPException(502,"Cannot prepare this action. Check connector settings and branch access.") from None


def deliver(action, plan):
    if action=="slack":
        result = httpx.post(slack_url(),json={"text":plan["text"],"mrkdwn":False},
                            timeout=5,trust_env=False,follow_redirects=False)
        if result.raise_for_status().text.strip()!="ok":
            raise ValueError()
        return "Slack message sent"
    response = github("/pulls",plan["payload"],draft=True)
    number = int(response["number"])
    return f"https://github.com/{plan['repository']}/pull/{number}"
