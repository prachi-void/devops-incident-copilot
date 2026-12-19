from test_app import client
import knowledge


def test_local_semantics(client):
    for q,ref in [("pods keep dying after running out of RAM","RB-002"),
                  ("cannot download a docker image","RB-003"),
                  ("RedisConnectionException","RB-005")]:
        hits=client.post("/api/knowledge/search",json={"query":q}).json()
        assert hits and hits[0]["ref"]==ref
    assert knowledge.search("unrelated pineapple juice")==[]


def test_document_lifecycle(client):
    data={"kind":"Post-mortem","title":"Billing recovery"}
    file={"file":("billing.md","BILL7391 duplicate invoice detected\npassword=not-public\nCompare worker leases.")}
    def upload():
        return client.post("/api/knowledge",data=data,files=file).json()["ref"]
    ref=upload()
    assert ref==upload()
    assert len(client.get("/api/knowledge").json())==8
    knowledge._stamp=None
    hit=knowledge.search("BILL7391","Post-mortem")[0]
    assert hit["ref"]==ref and "not-public" not in hit["text"]
    item=client.post("/api/incidents",data={"evidence":"BILL7391 duplicate invoice","service":"billing"}).json()
    assert ref in item["tools"][-1]["output"]
    answer=client.post("/api/incidents/"+item["id"]+"/chat",json={"question":"Find BILL7391 post-mortem"}).json()
    assert ref in answer["chat"][-1]["content"]
    assert client.delete("/api/knowledge/"+ref).is_success
    assert knowledge.search("BILL7391","Post-mortem")==[]
    assert client.delete("/api/knowledge/RB-001").status_code==404


def test_history(client):
    a,b=[client.post("/api/incidents",data={"evidence":"ERROR OOMKilled memory pressure","service":s}).json() for s in ["svc-one","svc-two"]]
    query=client.post("/api/incidents/"+b["id"]+"/chat",json={"question":"Find similar incidents"}).json()
    response=query["chat"][-1]["content"]
    assert a["id"] in response and b["id"] not in response


def test_chunking_and_page_citations(client):
    ref=knowledge.add("Ops handbook","Runbook",["intro","Read the Kubernetes event stream for KUBE972."])
    row=knowledge.search("KUBE972")[0]
    assert row["ref"]==ref and row["page"]==2
    assert len(list(knowledge.split_pages(["hello "*280])))==3
