"""HTTP API, and the built web app when frontend/out exists."""
import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import auth, cases, chats, evaluate, services
from .answer import answer
from .config import get_settings
from .db import Asset, Case, Chunk, Conversation, LogEntry, Machine, Manual, User, get_db, init_db, session
from .ingest import render_page
from .llm import LLMError, get_llm_or_reason
from .search import Retriever
from .seed import seed_basics
from .vision import read_photo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_retriever: Retriever | None = None


def retriever() -> Retriever:
    global _retriever
    if _retriever is None:
        _retriever = Retriever()
    return _retriever


@asynccontextmanager
async def lifespan(_app):
    init_db()
    with session() as db:
        seed_basics(db)
    services.resume_unfinished(retriever())
    yield


app = FastAPI(title="GearGenie", lifespan=lifespan)
app.include_router(chats.router)
app.include_router(cases.router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Cross-site form posts cannot add this header, which blocks request forgery on the cookie session.
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-requested-with") != "geargenie" and "authorization" not in request.headers:
            return JSONResponse({"detail": "Missing request header."}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


# ---------- accounts ----------

class Login(BaseModel):
    username: str = Field(max_length=60)
    password: str = Field(max_length=200)


def public_user(u: User) -> dict:
    return {"id": u.id, "username": u.username, "name": u.name, "role": u.role}


@app.get("/api/health")
def health():
    s = get_settings()
    return {"ok": True, "gemini": s.has_gemini, "demo_accounts": s.app_env != "production" and not s.admin_password}


@app.post("/api/auth/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    name = body.username.strip().lower()
    auth.check_rate(name)
    user = db.scalar(select(User).where(User.username == name))
    if user is None or not auth.verify_password(body.password, user.password_hash):
        auth.record_failure(name)
        raise HTTPException(401, "Wrong username or password.")
    response.set_cookie(auth.COOKIE, auth.make_token(user), httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", max_age=auth.SESSION_HOURS * 3600)
    return public_user(user)


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(auth.current_user)):
    return public_user(user)


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_.-]{3,40}$")
    name: str = Field("", max_length=120)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["technician", "supervisor", "admin"]


@app.get("/api/users")
def users(db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    return [public_user(u) for u in db.scalars(select(User).order_by(User.username))]


@app.post("/api/users", status_code=201)
def add_user(body: NewUser, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "That username is taken.")
    user = User(username=body.username, name=body.name or body.username, role=body.role,
                password_hash=auth.hash_password(body.password))
    db.add(user)
    db.commit()
    return public_user(user)


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), actor: User = Depends(auth.require("admin"))):
    if user_id == actor.id:
        raise HTTPException(400, "You cannot delete your own account.")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found.")
    for case in db.scalars(select(Case).where(Case.assigned_to_id == user_id)):
        case.assigned_to_id = None
    for conversation in db.scalars(select(Conversation).where(Conversation.user_id == user_id)):
        db.delete(conversation)
    db.delete(user)
    db.commit()
    return {"ok": True}


# ---------- machines and manuals ----------

class NewMachine(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    category: str = Field("VFD", max_length=40)
    aliases: str = Field("", max_length=500)


def machine_dict(m: Machine) -> dict:
    return {"id": m.id, "brand": m.brand, "model": m.model, "category": m.category, "aliases": m.aliases,
            "manuals": sum(x.status == "ready" for x in m.manuals)}


@app.get("/api/machines")
def machines(db: Session = Depends(get_db), _=Depends(auth.current_user)):
    return [machine_dict(m) for m in db.scalars(select(Machine).order_by(Machine.brand, Machine.model))]


@app.post("/api/machines", status_code=201)
def add_machine(body: NewMachine, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    machine = Machine(**{k: v.strip() for k, v in body.model_dump().items()})
    db.add(machine)
    db.commit()
    return machine_dict(machine)


@app.delete("/api/machines/{machine_id}")
def delete_machine(machine_id: int, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    machine = db.get(Machine, machine_id)
    if machine is None:
        raise HTTPException(404, "Machine not found.")
    if any(m.status == "processing" for m in machine.manuals):
        raise HTTPException(409, "A manual for this machine is still processing.")
    if db.scalar(select(Asset.id).where(Asset.machine_id == machine_id).limit(1)):
        raise HTTPException(409, "Machine records on the floor use this model. Remove or move them first.")
    for manual in machine.manuals:
        retriever().delete_manual(manual.id)
    for entry in db.scalars(select(LogEntry).where(LogEntry.machine_id == machine_id)):
        retriever().delete_log(entry.id)
    db.execute(delete(LogEntry).where(LogEntry.machine_id == machine_id))
    db.delete(machine)
    db.commit()
    return {"ok": True}


def manual_dict(m: Manual) -> dict:
    return {"id": m.id, "machine_id": m.machine_id, "machine": f"{m.machine.brand} {m.machine.model}",
            "title": m.title, "pages": m.pages, "status": m.status, "error": m.error,
            "progress": services.progress.get(m.id, "")}


@app.get("/api/manuals")
def manuals(db: Session = Depends(get_db), _=Depends(auth.current_user)):
    return [manual_dict(m) for m in db.scalars(select(Manual).order_by(Manual.id))]


@app.post("/api/manuals", status_code=202)
def upload_manual(machine_id: int = Form(), title: str = Form(max_length=200), file: UploadFile = File(),
                  db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {get_settings().max_upload_mb} MB.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "Only PDF files can be uploaded.")
    if db.get(Machine, machine_id) is None:
        raise HTTPException(404, "Machine not found.")
    path, digest = services.store_pdf(data)
    if db.scalar(select(Manual).where(Manual.machine_id == machine_id, Manual.sha256 == digest,
                                      Manual.status != "failed")):
        raise HTTPException(409, "This manual is already uploaded for that machine.")
    manual = Manual(machine_id=machine_id, title=title.strip() or "Manual", path=str(path), sha256=digest)
    db.add(manual)
    db.commit()
    db.refresh(manual)
    result = manual_dict(manual)
    services.queue_manual(manual.id, retriever())
    return result


@app.delete("/api/manuals/{manual_id}")
def delete_manual(manual_id: int, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    manual = db.get(Manual, manual_id)
    if manual is None:
        raise HTTPException(404, "Manual not found.")
    if manual.status == "processing":
        raise HTTPException(409, "Wait for processing to finish before deleting.")
    retriever().delete_manual(manual_id)
    db.execute(delete(Chunk).where(Chunk.manual_id == manual_id))
    db.delete(manual)
    db.commit()
    return {"ok": True}


@app.get("/api/manuals/{manual_id}/pages/{number}")
def manual_page(manual_id: int, number: int, db: Session = Depends(get_db), _=Depends(auth.current_user)):
    manual = db.get(Manual, manual_id)
    if manual is None:
        raise HTTPException(404, "Manual not found.")
    try:
        png = render_page(manual.path, number)
    except (IndexError, FileNotFoundError, RuntimeError):
        raise HTTPException(404, "Page not found.") from None
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---------- chat and photo ----------

class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    machine_id: int | None = None
    brand: str | None = Field(None, max_length=80)
    history: list[Turn] = Field(default_factory=list, max_length=12)


@app.post("/api/chat")
def chat(body: Question, db: Session = Depends(get_db), _=Depends(auth.current_user)):
    if body.machine_id is not None:
        if db.get(Machine, body.machine_id) is None:
            raise HTTPException(404, "Machine not found.")
        ids = [body.machine_id]
    elif body.brand:
        ids = list(db.scalars(select(Machine.id).where(Machine.brand == body.brand)))
    else:
        raise HTTPException(400, "Choose a machine or brand first.")
    history = [t.model_dump() for t in body.history]
    return answer(db, retriever(), body.question.strip(), ids, history, llm=get_llm_or_reason())


@app.post("/api/photo")
def photo(file: UploadFile = File(), db: Session = Depends(get_db), _=Depends(auth.current_user)):
    if file.content_type not in IMAGE_TYPES:
        raise HTTPException(415, "Send a JPEG, PNG or WebP photo.")
    data = file.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "The photo is larger than 10 MB.")
    try:
        return read_photo(data, file.content_type, list(db.scalars(select(Machine))))
    except LLMError as error:
        raise HTTPException(503, str(error)) from None


# ---------- maintenance log ----------

class NewLog(BaseModel):
    machine_id: int
    fault_code: str = Field("", max_length=40)
    symptom: str = Field(min_length=3, max_length=1000)
    action: str = Field(min_length=3, max_length=2000)


def log_dict(e: LogEntry, names: dict[int, str]) -> dict:
    return {"id": e.id, "machine_id": e.machine_id, "machine": names.get(e.machine_id, ""), "fault_code": e.fault_code,
            "symptom": e.symptom, "action": e.action, "technician": e.technician, "status": e.status,
            "synthetic": e.synthetic, "date": e.created_at.date().isoformat()}


def machine_names(db: Session) -> dict[int, str]:
    return {m.id: f"{m.brand} {m.model}" for m in db.scalars(select(Machine))}


@app.get("/api/logs")
def logs(machine_id: int | None = None, status: str | None = None, db: Session = Depends(get_db),
         _=Depends(auth.current_user)):
    stmt = select(LogEntry).order_by(LogEntry.created_at.desc(), LogEntry.id.desc()).limit(200)
    if machine_id is not None:
        stmt = stmt.where(LogEntry.machine_id == machine_id)
    if status:
        stmt = stmt.where(LogEntry.status == status)
    names = machine_names(db)
    return [log_dict(e, names) for e in db.scalars(stmt)]


@app.post("/api/logs", status_code=201)
def add_log(body: NewLog, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    if db.get(Machine, body.machine_id) is None:
        raise HTTPException(404, "Machine not found.")
    entry = LogEntry(machine_id=body.machine_id, fault_code=body.fault_code.strip(), symptom=body.symptom.strip(),
                     action=body.action.strip(), technician=user.name,
                     status="pending" if user.role == "technician" else "approved")
    db.add(entry)
    db.commit()
    retriever().index_logs([entry])
    return log_dict(entry, machine_names(db))


class Review(BaseModel):
    status: Literal["approved", "rejected", "pending"]


@app.delete("/api/logs/{log_id}")
def delete_log(log_id: int, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    entry = db.get(LogEntry, log_id)
    if entry is None:
        raise HTTPException(404, "Log entry not found.")
    for case in db.scalars(select(Case).where(Case.log_entry_id == log_id)):
        case.log_entry_id = None
    retriever().delete_log(log_id)
    db.delete(entry)
    db.commit()
    return {"ok": True}


@app.patch("/api/logs/{log_id}")
def review_log(log_id: int, body: Review, db: Session = Depends(get_db), _=Depends(auth.require("supervisor"))):
    entry = db.get(LogEntry, log_id)
    if entry is None:
        raise HTTPException(404, "Log entry not found.")
    entry.status = body.status
    db.commit()
    return log_dict(entry, machine_names(db))


# ---------- evaluation ----------

class NewRun(BaseModel):
    kind: Literal["retrieval", "answers"]
    limit: int = Field(20, ge=1, le=100)
    label: str = Field("", max_length=80)


@app.get("/api/eval/runs")
def eval_runs(_=Depends(auth.require("supervisor"))):
    return {"runs": evaluate.list_runs(), "state": evaluate.state}


@app.get("/api/eval/runs/{run_id}")
def eval_run(run_id: str, _=Depends(auth.require("supervisor"))):
    path = next((p for p in evaluate.runs_dir().glob("*.json") if p.stem == run_id), None)
    if path is None:
        raise HTTPException(404, "Run not found.")
    return FileResponse(path, media_type="application/json")


@app.post("/api/eval/runs", status_code=202)
def start_eval(body: NewRun, _=Depends(auth.require("admin"))):
    if body.kind == "answers" and not get_settings().has_gemini:
        raise HTTPException(503, "Answer evaluation needs a Gemini API key.")
    if not evaluate.start_run(retriever(), body.kind, body.limit, body.label):
        raise HTTPException(409, "An evaluation is already running.")
    return {"ok": True}


# ---------- web app ----------

@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def web(path: str):
    root = get_settings().static_dir.resolve()
    if path.startswith("api/") or not root.is_dir():
        raise HTTPException(404, "Not found. Build the web app with: pnpm run build (in frontend).")
    # Next.js asks for "__next.users.__PAGE__.txt" but exports it as "__next.users/__PAGE__.txt".
    nested = path.replace(".__PAGE__.txt", "/__PAGE__.txt")
    for candidate in (root / path, root / f"{path}.html", root / path / "index.html", root / nested):
        target = candidate.resolve()
        if target.is_file() and target.is_relative_to(root):
            return FileResponse(target)
    return FileResponse(root / "404.html", status_code=404)
