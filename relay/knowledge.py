"""Local hybrid retrieval. SQLite owns source text and cached embeddings."""
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from functools import lru_cache

import numpy as np
import onnxruntime as ort
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from tokenizers import Tokenizer

from relay import PROJECT_ROOT
from relay.download_models import ROOT
from relay.triage import BOOK, clean

LOCK = threading.RLock()
DEFAULT_DB = str(PROJECT_ROOT / "relay.db")
KINDS = ("Runbook","Post-mortem","Incident")


class Model:
    def __init__(self, role):
        folder = ROOT / role
        self.tokenizer = Tokenizer.from_file(str(folder/"tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256 if role=="encoder" else 384)
        self.tokenizer.enable_padding()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        self.session = ort.InferenceSession(str(folder/"model_quantized.onnx"), opts,
                                            providers=["CPUExecutionProvider"])

    def __call__(self, texts):
        enc = self.tokenizer.encode_batch(texts)
        feed = {k:np.array([getattr(e,attr) for e in enc],dtype=np.int64)
                for k,attr in [("input_ids","ids"),("attention_mask","attention_mask"),("token_type_ids","type_ids")]}
        out = self.session.run(None,{x.name:feed[x.name] for x in self.session.get_inputs()})[0]
        if out.ndim == 2:
            return out[:,0]
        mask = feed["attention_mask"][:,:,None]
        pooled = (out*mask).sum(axis=1)/mask.sum(axis=1)
        return (pooled / np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-8)).astype("float32")


@lru_cache(maxsize=2)
def model(role):
    return Model(role)


def terms(text):
    return Counter(re.findall(r"[\w-]{2,}", text.lower()))


def split_pages(pages):
    for page, text in enumerate(pages,1):
        words = text.split()
        for start in range(0,len(words),125):
            yield page, " ".join(words[start:start+150])
            if start+150 >= len(words):
                break


def sources(db):
    for i, (pattern,title,description,checks,_) in enumerate(BOOK[:-1],1):
        aliases = pattern.replace("|"," ").replace(".*","")
        yield dict(ref=f"RB-{i:03}",title=title,kind="Runbook",origin="Built-in",
                   pages=[f"{aliases}. {description} "+" ".join(checks)])
    for ref,title,kind,pages in db.execute("select ref,title,kind,pages from knowledge order by rowid desc"):
        yield dict(ref=ref,title=title,kind=kind,origin="Upload",pages=json.loads(pages))
    if db.execute("select 1 from sqlite_master where name='incidents'").fetchone():
        for (data,) in db.execute("select data from incidents order by id desc"):
            item=json.loads(data)
            yield dict(ref=item["id"],title=item["service"]+" / "+item["signature"],
                       origin=item["source"],kind="Incident",
                       pages=[item["created"][:10]+" · "+ " ".join(item["findings"])[:850]])


def database():
    return os.getenv("RELAY_DB",DEFAULT_DB)


def connect():
    db=sqlite3.connect(database(),timeout=15)
    db.execute("create table if not exists knowledge(ref text primary key,title text,kind text,pages text)")
    db.execute("create table if not exists embedding_cache(hash text primary key,vector blob)")
    return db


def catalog():
    with LOCK, closing(connect()) as db:
        return [{k:v for k,v in doc.items() if k!="pages"} for doc in sources(db)]


def add(title,kind,pages):
    pages=[clean(text.strip()) for text in pages]
    if kind not in KINDS[:2] or not 0 < sum(map(len,pages)) <= 100000:
        raise ValueError("Choose a runbook or post-mortem with 1–100,000 readable characters.")
    title=clean(title.strip())[:120] or "Untitled"
    data=json.dumps(pages)
    ref="DOC-"+hashlib.sha256((kind+data).encode()).hexdigest()[:12]
    with LOCK, closing(connect()) as db, db:
        db.execute("insert or ignore into knowledge values(?,?,?,?)",(ref,title,kind,data))
        db.commit()
        index(db)
    return ref


def remove(ref):
    global _stamp
    with LOCK, closing(connect()) as db, db:
        deleted=db.execute("delete from knowledge where ref=?",(ref,)).rowcount
        if deleted:
            db.execute("delete from embedding_cache")
            _stamp=None
        return bool(deleted)


_stamp=None
_client=None


def index(db):
    global _stamp,_client,_vocab,_idf
    docs=list(sources(db))
    stamp=(database(),tuple(doc["ref"] for doc in docs))
    if stamp==_stamp:
        return _client
    records=[]
    for d in docs:
        pages=d.pop("pages")
        for chunk,(page,text) in enumerate(split_pages(pages),1):
            records.append(dict(**d,page=page,chunk=chunk,text=text))
    texts=[r["title"]+"\n"+r["text"] for r in records]
    keys=[hashlib.sha256(("minilm-v1:"+x).encode()).hexdigest() for x in texts]
    vectors={k:np.frombuffer(v,dtype=np.float32) for k,v in db.execute("select hash,vector from embedding_cache")}
    missing=[i for i,k in enumerate(keys) if k not in vectors]
    for start in range(0,len(missing),12):
        ids=missing[start:start+12]
        for i,vec in zip(ids,model("encoder")([texts[i] for i in ids])):
            vectors[keys[i]]=vec
            db.execute("insert or replace into embedding_cache values(?,?)",(keys[i],vec.tobytes()))
        db.commit()
    counts=[terms(x) for x in texts]
    freq=Counter(term for doc in counts for term in doc)
    vocab={word:i for i,word in enumerate(freq)}
    idf={w:math.log(1+(len(records)-n+.5)/(n+.5)) for w,n in freq.items()}
    average=sum(c.total() for c in counts)/len(records)
    client=QdrantClient(":memory:")
    client.create_collection("relay",vectors_config={"dense":qm.VectorParams(size=384,distance=qm.Distance.COSINE)},
                             sparse_vectors_config={"bm25":qm.SparseVectorParams()})
    points=[]
    for n,(r,c) in enumerate(zip(records,counts)):
        norm=1.2*(.25+.75*c.total()/average)
        sparse=qm.SparseVector(indices=[vocab[w] for w in c],values=[2.2*f/(f+norm) for f in c.values()])
        points.append(qm.PointStruct(id=n,payload=r,vector={"dense":vectors[keys[n]].tolist(),"bm25":sparse}))
    client.upsert("relay",points)
    if _client is not None:
        _client.close()
    _stamp,_client,_vocab,_idf=stamp,client,vocab,idf
    return client


def search(query,kind="All",exclude="",limit=5):
    query=clean(query.strip())[:1000]
    if not query or not terms(query):
        return []
    with LOCK, closing(connect()) as db:
        client=index(db)
        allowed=KINDS[:2] if kind=="Documents" else KINDS if kind=="All" else [kind]
        filt=qm.Filter(must=[qm.FieldCondition(key="kind",match=qm.MatchAny(any=list(allowed)))],
                       must_not=[qm.FieldCondition(key="ref",match=qm.MatchValue(value=exclude))])
        dense=model("encoder")([query])[0].tolist()
        def retrieve(vector,field):
            return client.query_points("relay",query=vector,using=field,query_filter=filt,limit=18).points
        semantic=retrieve(dense,"dense")
        words=[w for w in terms(query) if w in _vocab]
        keyword=retrieve(qm.SparseVector(indices=[_vocab[w] for w in words],
                                         values=[_idf[w] for w in words]),"bm25") if words else []
        fused=Counter()
        by_id={}
        for hits in (semantic,keyword):
            for rank,hit in enumerate(hits,1):
                fused[hit.id]+=1/(20+rank)
                by_id[hit.id]=hit.payload
        ids=[n for n,_ in fused.most_common(12)]
        if not ids:
            return []
        scores=model("reranker")([(query,by_id[n]["title"]+"\n"+by_id[n]["text"]) for n in ids])
        cosine={p.id:p.score for p in semantic}
        ranked=[]
        for n,score in zip(ids,scores):
            row=by_id[n]
            exact=set(terms(row["title"]+" "+row["text"])) & set(words)
            boost=any(re.search(r"[a-z]\d|\d[a-z]|killed|backoff|hikaripool|exception",w) for w in exact)
            sim=cosine.get(n,0)
            if sim<.28 and not boost and score < -4:
                continue
            weight=float(score)+4*sim+18*fused[n]+3*boost
            ranked.append(dict(**row,score=round(weight,3)))
        seen=set()
        output=[]
        for row in sorted(ranked,key=lambda x:-x["score"]):
            if row["score"] < max(-7.2, max(r["score"] for r in ranked)-10):
                continue
            if row["ref"] not in seen:
                output.append(row)
                seen.add(row["ref"])
        return output[:limit]


def cite(row):
    return f"[{row['ref']} · p.{row['page']} · §{row['chunk']}] {row['title']} ({row['origin']})\n{row['text']}"
