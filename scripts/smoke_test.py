"""Check a disposable Relay deployment using a synthetic incident and a restart."""
import argparse
import json
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPCookieProcessor

browser=build_opener(HTTPCookieProcessor())


def request(url,body=None):
    req=Request(url,data=json.dumps(body).encode() if body else None,
                headers={"Content-Type":"application/json"})
    with browser.open(req,timeout=60) as response:
        return json.load(response)


def smoke(base,previous=None,setup=False):
    if request(base+"/health/live")["status"]!="alive" or request(base+"/health/ready")["status"]!="ready":
        raise RuntimeError("Probes failed")
    try:
        request(base+"/api/incidents")
    except HTTPError as exc:
        if exc.code!=401:
            raise
    else:
        raise RuntimeError("Anonymous access allowed")
    body=dict(name="runner",password=os.environ["RELAY_SMOKE_PASSWORD"])
    if setup:
        body["code"]=sys.stdin.read().strip()
    request(base+"/api/auth/"+("setup" if setup else "login"),body)
    record=previous or request(base+"/api/simulations",{"scenario":"pool"})["incident"]
    item=request(base+"/api/incidents/"+record)
    if (item["source"]!="Simulation" or item["signature"]!="Database connection pool exhaustion"
            or len(item["tools"])!=3 or not all(t["ok"] for t in item["tools"])
            or "RB-001" not in item["tools"][-1]["output"]):
        raise RuntimeError("Simulation or retrieval failed")
    return record


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--base",default="http://127.0.0.1:8791")
    parser.add_argument("--previous")
    parser.add_argument("--setup",action="store_true")
    args=parser.parse_args()
    print(smoke(args.base,args.previous,args.setup))
