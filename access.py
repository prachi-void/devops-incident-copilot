"""Single-workspace accounts, revocable JWT sessions and an audit history."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
import jwt

router=APIRouter(prefix="/api/auth")
# A single worker owns the session key. Restarting it invalidates browser sessions.
KEY=secrets.token_bytes(32)
COOKIE="relay_session"
TTL=3600
HASH=PasswordHasher(time_cost=3,memory_cost=32768,parallelism=1)
DUMMY=HASH.hash(secrets.token_urlsafe(24))
ROLES=Literal["viewer","engineer","approver","admin"]
ALL={"viewer","engineer","approver","admin"}
ENGINEERS={"engineer","admin"}
APPROVERS={"approver","admin"}
ADMINS={"admin"}
PUBLIC={"home","live","ready","session","setup","login","webhook"}
POLICY={
    **dict.fromkeys(("logout","password","incidents","detail","library","find_sources",
                     "changes","status","monitoring","inference_status"),ALL),
    **dict.fromkeys(("upload","simulate","chat","evaluations","releases","summary",
                     "training_runs","preview","download","generate","validate"),ENGINEERS),
    "review":APPROVERS, "preview_action":APPROVERS, "send_action":APPROVERS,
    **dict.fromkeys(("connect","disconnect","add_source","remove_source","users",
                     "add_user","edit_user","audit","prometheus"),ADMINS),
}
LIMIT=threading.BoundedSemaphore(2)


@contextmanager
def connection(request):
    with closing(sqlite3.connect(request.app.state.database(),timeout=5)) as db, db:
        db.row_factory=sqlite3.Row
        yield db


def code_path(path):
    return Path(str(path)+".setup")


def initialize(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        create table if not exists accounts(
          name text primary key, password_hash text not null, role text not null, enabled integer not null);
        create table if not exists sessions(
          id text primary key, name text not null, expires integer not null);
        create table if not exists audit_log(
          id integer primary key, created text not null, actor text not null,
          action text not null, target text not null, status integer not null);
        create index if not exists audit_lookup on audit_log(action,created);
        """)
        db.execute("delete from sessions where expires<=?",(time.time(),))
        file=code_path(path)
        if not db.execute("select 1 from accounts limit 1").fetchone() and not file.exists():
            with os.fdopen(os.open(file,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as stream:
                stream.write(secrets.token_urlsafe(24))


def record(db,actor,action,target,status):
    db.execute("insert into audit_log(created,actor,action,target,status) values(?,?,?,?,?)",
               (datetime.now(timezone.utc).isoformat(),actor,action,target,status))


def finish(request,status):
    action=getattr(request.state,"action",None)
    if not action or action in ("live","ready","home") or getattr(request.state,"logged",False):
        return
    if request.method=="GET" and status<400 and action not in ("download","audit"):
        return
    with connection(request) as db:
        record(db,getattr(request.state,"actor","anonymous"),action,getattr(request.state,"target",""),status)


def current(request):
    token=request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        claims=jwt.decode(token,KEY,algorithms=["HS256"],issuer="relay",audience="relay-ui",
                          options={"require":["sub","exp","iat","jti"]})
    except jwt.InvalidTokenError:
        return None
    with connection(request) as db:
        row=db.execute("""select a.name,a.role from accounts a join sessions s on a.name=s.name
          where s.id=? and a.name=? and s.expires>? and a.enabled=1""",
          (claims["jti"],claims["sub"],time.time())).fetchone()
    if row:
        request.state.sid=claims["jti"]
        request.state.actor=row["name"]
        return dict(row)


def authorize(request:Request):
    name=request.scope["route"].name
    request.state.action=name
    if name in PUBLIC:
        return
    user=current(request)
    if not user:
        raise HTTPException(401,"Sign in to Relay.")
    if user["role"] not in POLICY.get(name,set()):
        raise HTTPException(403,"Your role does not allow this action.")
    request.state.user=user
    target=request.path_params.get("i") or request.path_params.get("ref") or ""
    if re.fullmatch(r"INC-\d{1,12}|DOC-[0-9a-f]{12}",target):
        request.state.target=target


class Credentials(BaseModel):
    name:str=Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,47}$")
    password:SecretStr=Field(min_length=12,max_length=256)


class Setup(Credentials):
    code:SecretStr


class NewUser(Credentials):
    role:ROLES


class Change(BaseModel):
    role:ROLES
    enabled:bool


class Password(BaseModel):
    current:SecretStr
    replacement:SecretStr=Field(min_length=12,max_length=256)


def matches(hashed,password):
    try:
        return HASH.verify(hashed,password.get_secret_value())
    except VerificationError:
        return False


def issue(request,response,db,name,role):
    sid=secrets.token_urlsafe(24)
    now=int(time.time())
    db.execute("delete from sessions where expires<=?",(now,))
    db.execute("insert into sessions values(?,?,?)",(sid,name,now+TTL))
    token=jwt.encode(dict(sub=name,iat=now,exp=now+TTL,iss="relay",aud="relay-ui",jti=sid),
                     KEY,algorithm="HS256")
    response.set_cookie(COOKIE,token,max_age=TTL,httponly=True,samesite="strict",
                        secure=request.url.scheme=="https" or os.getenv("RELAY_SECURE_COOKIE")=="1",path="/api")
    request.state.actor=name
    return dict(name=name,role=role)


@router.get("/session")
def session(request:Request):
    with connection(request) as db:
        pending=not db.execute("select 1 from accounts limit 1").fetchone()
    return {"setup":pending,"user":current(request)}


@router.post("/setup")
def setup(body:Setup,request:Request,response:Response):
    file=code_path(request.app.state.database())
    with connection(request) as db:
        db.execute("begin immediate")
        if db.execute("select 1 from accounts limit 1").fetchone():
            raise HTTPException(409,"Setup is already complete.")
        code=body.code.get_secret_value().strip().encode()
        if len(code)!=32 or not file.is_file() or not secrets.compare_digest(file.read_bytes(),code):
            raise HTTPException(403,"Invalid setup code.")
        name=body.name.lower()
        db.execute("insert into accounts values(?,?,?,1)",(name,HASH.hash(body.password.get_secret_value()),"admin"))
        user=issue(request,response,db,name,"admin")
    file.unlink(missing_ok=True)
    return user


@router.post("/login")
def login(body:Credentials,request:Request,response:Response):
    name=body.name.lower()
    with connection(request) as db:
        since=datetime.fromtimestamp(time.time()-60,timezone.utc).isoformat()
        if db.execute("select count(*) from audit_log where action='login' and status=401 and created>?",
                      (since,)).fetchone()[0]>=12:
            raise HTTPException(429,"Too many attempts. Try again in a minute.")
        row=db.execute("select * from accounts where name=?",(name,)).fetchone()
        with LIMIT:
            valid=matches(row["password_hash"] if row else DUMMY,body.password)
        if not valid or not row or not row["enabled"]:
            raise HTTPException(401,"Invalid username or password.")
        db.execute("begin immediate")
        fresh=db.execute("select role from accounts where name=? and enabled=1 and password_hash=?",
                         (name,row["password_hash"])).fetchone()
        if not fresh:
            raise HTTPException(401,"Sign in again.")
        return issue(request,response,db,name,fresh["role"])


@router.post("/logout")
def logout(request:Request,response:Response):
    with connection(request) as db:
        db.execute("delete from sessions where id=?",(request.state.sid,))
    response.delete_cookie(COOKIE,path="/api")
    return {"signed_out":True}


@router.post("/password")
def password(body:Password,request:Request,response:Response):
    name=request.state.actor
    with connection(request) as db:
        row=db.execute("select password_hash,role from accounts where name=?",(name,)).fetchone()
        with LIMIT:
            if not matches(row["password_hash"],body.current):
                raise HTTPException(400,"Current password is incorrect.")
            hashed=HASH.hash(body.replacement.get_secret_value())
        if not db.execute("update accounts set password_hash=? where name=? and password_hash=? and enabled=1",
                          (hashed,name,row["password_hash"])).rowcount:
            raise HTTPException(409,"Account changed. Sign in again.")
        db.execute("delete from sessions where name=?",(name,))
        return issue(request,response,db,name,row["role"])


@router.get("/users")
def users(request:Request):
    with connection(request) as db:
        return [dict(row) for row in db.execute("select name,role,enabled from accounts order by name")]


@router.post("/users")
def add_user(body:NewUser,request:Request):
    name=body.name.lower()
    request.state.target=name
    with connection(request) as db:
        if not db.execute("insert or ignore into accounts values(?,?,?,1)",
                          (name,HASH.hash(body.password.get_secret_value()),body.role)).rowcount:
            raise HTTPException(409,"Username is already taken.")
        record(db,request.state.actor,"add_user",name+" · "+body.role,200)
        request.state.logged=True
    return {"name":name}


@router.patch("/users/{name}")
def edit_user(name:str,body:Change,request:Request):
    if name==request.state.actor:
        raise HTTPException(409,"You cannot change your own role or disable yourself.")
    with connection(request) as db:
        db.execute("begin immediate")
        if not db.execute("select 1 from sessions where id=?",(request.state.sid,)).fetchone():
            raise HTTPException(401,"Sign in again.")
        if not db.execute("update accounts set role=?,enabled=? where name=?",
                          (body.role,body.enabled,name)).rowcount:
            raise HTTPException(404,"Account not found.")
        db.execute("delete from sessions where name=?",(name,))
        record(db,request.state.actor,"edit_user",name+" · "+body.role+(" · enabled" if body.enabled else " · disabled"),200)
        request.state.logged=True
    return {"name":name}


@router.get("/audit")
def audit(request:Request,before:int=0):
    with connection(request) as db:
        return [dict(row) for row in db.execute(
            "select * from audit_log where (?=0 or id<?) order by id desc limit 50",(before,before))]
