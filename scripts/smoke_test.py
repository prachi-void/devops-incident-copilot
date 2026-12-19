"""Check a disposable Relay deployment using a synthetic incident and a restart."""
import argparse
import json
from urllib.request import Request, urlopen


def request(url,body=None):
    req=Request(url,data=json.dumps(body).encode() if body else None,
                headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=60) as response:
        return json.load(response)


def smoke(base,previous=None):
    if request(base+"/health/live")["status"]!="alive" or request(base+"/health/ready")["status"]!="ready":
        raise RuntimeError("Probes failed")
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
    args=parser.parse_args()
    print(smoke(args.base,args.previous))
