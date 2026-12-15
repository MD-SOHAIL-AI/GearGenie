"""Machine records (one per physical machine) and fault cases, from report to verified fix."""
import io
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import auth
from . import codes as fault_codes
from .db import Asset, Case, CaseEvent, Conversation, LogEntry, Machine, User, get_db

router = APIRouter(prefix="/api")
ACTIVE = ("open", "in_progress")
PRIORITY_ORDER = {"critical": 0, "high": 1, "normal": 2, "low": 3}
REPEAT_DAYS = 30
# Who may move a case from one status to the next. Verifying, and reopening a verified case, need a supervisor.
TRANSITIONS = {
    "open": {"in_progress": "technician", "resolved": "technician"},
    "in_progress": {"open": "technician", "resolved": "technician"},
    "resolved": {"in_progress": "technician", "verified": "supervisor"},
    "verified": {"in_progress": "supervisor"},
}
STATUS_TEXT = {"open": "Reopened", "in_progress": "Work started", "resolved": "Marked resolved", "verified": "Fix verified"}


def _retriever():
    from .main import retriever  # imported late: main includes this router
    return retriever()


def utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def iso(dt: datetime | None) -> str | None:
    return utc(dt).isoformat() if dt else None


def now() -> datetime:
    return datetime.now(timezone.utc)


def is_at_least(user: User, role: str) -> bool:
    return auth.ROLES.index(user.role) >= auth.ROLES.index(role)


# ---------- machine records ----------

def machine_label(m: Machine | None) -> str:
    return f"{m.brand} {m.model}" if m else "Unknown model"


def asset_state(active_cases: list[Case]) -> str:
    if any(c.machine_stopped for c in active_cases):
        return "down"
    return "fault" if active_cases else "ok"


def asset_dict(a: Asset, machine: Machine | None, active_cases: list[Case], last_fault: datetime | None) -> dict:
    return {"id": a.id, "name": a.name, "tag": a.tag, "serial": a.serial, "location": a.location,
            "installed_on": a.installed_on, "notes": a.notes, "retired": a.retired, "machine_id": a.machine_id,
            "machine": machine_label(machine), "has_manual": bool(machine and any(x.status == "ready" for x in machine.manuals)),
            "open_cases": len(active_cases), "state": "retired" if a.retired else asset_state(active_cases),
            "last_fault": iso(last_fault)}


def _asset_rows(db: Session, assets: list[Asset]) -> list[dict]:
    ids = [a.id for a in assets]
    active: dict[int, list[Case]] = {}
    for c in db.scalars(select(Case).where(Case.asset_id.in_(ids), Case.status.in_(ACTIVE))):
        active.setdefault(c.asset_id, []).append(c)
    last = dict(db.execute(select(Case.asset_id, func.max(Case.created_at)).where(Case.asset_id.in_(ids))
                           .group_by(Case.asset_id)).all())
    machines = {m.id: m for m in db.scalars(select(Machine))}
    return [asset_dict(a, machines.get(a.machine_id), active.get(a.id, []), last.get(a.id)) for a in assets]


@router.get("/assets")
def list_assets(q: str = "", include_retired: bool = False, db: Session = Depends(get_db), _=Depends(auth.current_user)):
    stmt = select(Asset)
    if not include_retired:
        stmt = stmt.where(Asset.retired.is_(False))
    if q.strip():
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(or_(Asset.name.ilike(like), Asset.tag.ilike(like), Asset.location.ilike(like),
                              Asset.serial.ilike(like)))
    rows = _asset_rows(db, list(db.scalars(stmt.order_by(Asset.location, Asset.name))))
    order = {"down": 0, "fault": 1, "ok": 2, "retired": 3}
    return sorted(rows, key=lambda r: order[r["state"]])


class AssetIn(BaseModel):
    machine_id: int
    name: str = Field(min_length=2, max_length=120)
    tag: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
    serial: str = Field("", max_length=80)
    location: str = Field("", max_length=120)
    installed_on: str = Field("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    notes: str = Field("", max_length=2000)
    retired: bool = False


def _save_asset(db: Session, asset: Asset, body: AssetIn) -> Asset:
    if db.get(Machine, body.machine_id) is None:
        raise HTTPException(404, "Machine model not found.")
    tag = body.tag.strip().upper()
    clash = db.scalar(select(Asset).where(func.upper(Asset.tag) == tag, Asset.id != (asset.id or 0)))
    if clash:
        raise HTTPException(409, f"The tag {tag} is already used by {clash.name}.")
    for key, value in body.model_dump().items():
        setattr(asset, key, value.strip() if isinstance(value, str) else value)
    asset.tag = tag
    return asset


@router.post("/assets", status_code=201)
def add_asset(body: AssetIn, db: Session = Depends(get_db), _=Depends(auth.require("supervisor"))):
    asset = _save_asset(db, Asset(), body)
    db.add(asset)
    db.commit()
    return _asset_rows(db, [asset])[0]


@router.put("/assets/{asset_id}")
def edit_asset(asset_id: int, body: AssetIn, db: Session = Depends(get_db), _=Depends(auth.require("supervisor"))):
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(404, "Machine record not found.")
    _save_asset(db, asset, body)
    db.commit()
    return _asset_rows(db, [asset])[0]


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: int, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(404, "Machine record not found.")
    if db.scalar(select(func.count(Case.id)).where(Case.asset_id == asset_id)):
        raise HTTPException(409, "This machine has fault history. Mark it retired instead of deleting it.")
    db.delete(asset)
    db.commit()
    return {"ok": True}


@router.get("/assets/{asset_id}")
def get_asset(asset_id: int, db: Session = Depends(get_db), _=Depends(auth.current_user)):
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(404, "Machine record not found.")
    cases = list(db.scalars(select(Case).where(Case.asset_id == asset_id).order_by(Case.created_at.desc(), Case.id.desc())))
    since = now() - timedelta(days=90)
    recent = [c for c in cases if utc(c.created_at) >= since]
    # Count "ocA" and "OCA" as one code, shown as first written.
    shown: dict[str, str] = {}
    codes = Counter()
    for c in reversed(recent):
        if c.fault_code.strip():
            key = fault_codes.norm(c.fault_code)
            shown.setdefault(key, c.fault_code.strip())
            codes[key] += 1
    titles = {c.id: c.title for c in cases}
    events = db.scalars(select(CaseEvent).where(CaseEvent.case_id.in_(list(titles)))
                        .order_by(CaseEvent.created_at.desc(), CaseEvent.id.desc()).limit(60))
    return {
        **_asset_rows(db, [asset])[0],
        "stats": {"cases_90d": len(recent), "downtime_90d": sum(c.downtime_minutes or 0 for c in recent),
                  "top_codes": [(shown[k], n) for k, n in codes.most_common(3)]},
        "cases": [case_dict(c, db) for c in cases[:50]],
        "timeline": [{**event_dict(e), "case_id": e.case_id, "case_title": titles[e.case_id]} for e in events],
    }


@router.get("/qr")
def qr_code(text: str = Query(max_length=400), _=Depends(auth.current_user)):
    """An SVG QR code, for machine labels."""
    if not 1 <= len(text) <= 400:
        raise HTTPException(422, "Text for the QR code must be 1 to 400 characters.")
    buffer = io.BytesIO()
    segno.make(text, error="m").save(buffer, kind="svg", scale=8, border=2, xmldecl=False)
    return Response(buffer.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/people")
def people(db: Session = Depends(get_db), _=Depends(auth.current_user)):
    """Names for assigning cases. No usernames or other account details."""
    return [{"id": u.id, "name": u.name, "role": u.role} for u in db.scalars(select(User).order_by(User.name))]


# ---------- fault cases ----------

def event_dict(e: CaseEvent) -> dict:
    return {"id": e.id, "kind": e.kind, "text": e.text, "label": e.label, "value": e.value, "unit": e.unit,
            "user": e.user, "created_at": iso(e.created_at)}


def case_dict(c: Case, db: Session) -> dict:
    asset = c.asset
    machine = db.get(Machine, asset.machine_id) if asset else None
    return {"id": c.id, "title": c.title, "fault_code": c.fault_code, "symptom": c.symptom, "status": c.status,
            "priority": c.priority, "machine_stopped": c.machine_stopped, "opened_by": c.opened_by,
            "assigned_to": c.assigned_to, "assigned_to_id": c.assigned_to_id, "root_cause": c.root_cause,
            "action_taken": c.action_taken, "downtime_minutes": c.downtime_minutes, "log_entry_id": c.log_entry_id,
            "created_at": iso(c.created_at), "resolved_at": iso(c.resolved_at), "updated_at": iso(c.updated_at),
            "asset": {"id": asset.id, "name": asset.name, "tag": asset.tag, "location": asset.location,
                      "machine_id": asset.machine_id, "machine": machine_label(machine)} if asset else None}


def repeats(db: Session, case: Case) -> dict:
    """Earlier faults on the same machine in the last 30 days: a repeat usually means the first fix missed the cause."""
    since = utc(case.created_at) - timedelta(days=REPEAT_DAYS)
    earlier = [c for c in db.scalars(select(Case).where(Case.asset_id == case.asset_id, Case.id != case.id)
                                     .order_by(Case.created_at.desc())) if since <= utc(c.created_at) <= utc(case.created_at)]
    code = fault_codes.norm(case.fault_code) if case.fault_code.strip() else ""
    same = [c for c in earlier if code and fault_codes.norm(c.fault_code) == code]
    return {"days": REPEAT_DAYS, "same_code": len(same), "any": len(earlier),
            "recent": [{"id": c.id, "title": c.title, "fault_code": c.fault_code, "status": c.status,
                        "created_at": iso(c.created_at), "root_cause": c.root_cause, "action_taken": c.action_taken}
                       for c in (same or earlier)[:5]]}


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found.")
    return case


def _event(case: Case, user: User, kind: str, text: str = "", **extra) -> None:
    case.events.append(CaseEvent(kind=kind, text=text, user=user.name, **extra))
    case.updated_at = now()


@router.get("/cases/summary")
def cases_summary(db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    active = list(db.scalars(select(Case).where(Case.status.in_(ACTIVE))))
    return {"active": len(active), "stopped": sum(c.machine_stopped for c in active),
            "mine": sum(c.assigned_to_id == user.id for c in active),
            "to_verify": db.scalar(select(func.count(Case.id)).where(Case.status == "resolved"))}


@router.get("/cases")
def list_cases(status: str = "active", asset_id: int | None = None, mine: bool = False, q: str = "",
               db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    stmt = select(Case)
    if status == "active":
        stmt = stmt.where(Case.status.in_(ACTIVE))
    elif status != "all":
        stmt = stmt.where(Case.status == status)
    if asset_id is not None:
        stmt = stmt.where(Case.asset_id == asset_id)
    if mine:
        stmt = stmt.where(Case.assigned_to_id == user.id)
    if q.strip():
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.join(Asset).where(or_(Case.title.ilike(like), Case.fault_code.ilike(like), Case.symptom.ilike(like),
                                          Asset.name.ilike(like), Asset.tag.ilike(like)))
    rows = list(db.scalars(stmt.order_by(Case.created_at.desc()).limit(300)))
    if status in ("active", "open", "in_progress"):  # the most urgent work first
        rows.sort(key=lambda c: (not c.machine_stopped, PRIORITY_ORDER.get(c.priority, 2), -c.id))
    return [case_dict(c, db) for c in rows]


class CaseIn(BaseModel):
    asset_id: int
    title: str = Field("", max_length=200)
    fault_code: str = Field("", max_length=40)
    symptom: str = Field("", max_length=2000)
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    machine_stopped: bool = False


@router.post("/cases", status_code=201)
def open_case(body: CaseIn, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    asset = db.get(Asset, body.asset_id)
    if asset is None or asset.retired:
        raise HTTPException(404, "Machine record not found.")
    title = body.title.strip() or " ".join(x for x in (body.fault_code.strip(), body.symptom.strip()[:80]) if x)
    if len(title) < 2:
        raise HTTPException(422, "Give the fault a code or a short description.")
    case = Case(asset_id=asset.id, title=title[:200], fault_code=body.fault_code.strip(), symptom=body.symptom.strip(),
                priority=body.priority, machine_stopped=body.machine_stopped, opened_by=user.name)
    db.add(case)
    _event(case, user, "opened", "Machine stopped" if body.machine_stopped else "Machine still running")
    db.commit()
    return get_case(case.id, db, user)


@router.get("/cases/{case_id}")
def get_case(case_id: int, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    case = _case(db, case_id)
    chat = db.scalar(select(Conversation.id).where(Conversation.case_id == case.id, Conversation.user_id == user.id)
                     .order_by(Conversation.id.desc()).limit(1))
    return {**case_dict(case, db), "events": [event_dict(e) for e in case.events], "repeats": repeats(db, case),
            "conversation_id": chat}


class CaseUpdate(BaseModel):
    status: Literal["open", "in_progress", "resolved", "verified"] | None = None
    priority: Literal["low", "normal", "high", "critical"] | None = None
    machine_stopped: bool | None = None
    assigned_to_id: int | None = Field(None, ge=0)  # 0 removes the assignment
    root_cause: str | None = Field(None, max_length=2000)
    action_taken: str | None = Field(None, max_length=2000)
    downtime_minutes: int | None = Field(None, ge=0, le=525_600)


def _log_from_case(db: Session, case: Case, user: User) -> None:
    """A resolved case becomes a fix log entry, so later answers can learn from it."""
    action = case.action_taken + (f" Root cause: {case.root_cause}" if case.root_cause else "")
    entry = db.get(LogEntry, case.log_entry_id) if case.log_entry_id else None
    if entry is None:
        entry = LogEntry(machine_id=case.asset.machine_id, technician=user.name)
        db.add(entry)
    entry.fault_code = case.fault_code[:40]
    entry.symptom = (case.symptom or case.title)[:1000]
    entry.action = action[:2000]
    entry.status = "approved" if is_at_least(user, "supervisor") else "pending"
    db.flush()
    case.log_entry_id = entry.id
    db.commit()
    _retriever().index_logs([entry])


@router.patch("/cases/{case_id}")
def update_case(case_id: int, body: CaseUpdate, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    case = _case(db, case_id)
    if body.priority and body.priority != case.priority:
        _event(case, user, "status", f"Priority set to {body.priority}")
        case.priority = body.priority
    if body.machine_stopped is not None and body.machine_stopped != case.machine_stopped:
        case.machine_stopped = body.machine_stopped
        _event(case, user, "status", "Machine stopped" if body.machine_stopped else "Machine running again")
    if body.assigned_to_id is not None:
        if body.assigned_to_id == 0:
            case.assigned_to_id, case.assigned_to = None, ""
            _event(case, user, "assigned", "Unassigned")
        else:
            if body.assigned_to_id != user.id and not is_at_least(user, "supervisor"):
                raise HTTPException(403, "Only a supervisor can assign a case to someone else.")
            person = db.get(User, body.assigned_to_id)
            if person is None:
                raise HTTPException(404, "Person not found.")
            case.assigned_to_id, case.assigned_to = person.id, person.name
            _event(case, user, "assigned", f"Assigned to {person.name}")
    if body.root_cause is not None:
        case.root_cause = body.root_cause.strip()
    if body.action_taken is not None:
        case.action_taken = body.action_taken.strip()
    if body.downtime_minutes is not None:
        case.downtime_minutes = body.downtime_minutes

    if body.status and body.status != case.status:
        needed = TRANSITIONS[case.status].get(body.status)
        if needed is None:
            raise HTTPException(409, f"A {case.status.replace('_', ' ')} case cannot go to {body.status.replace('_', ' ')}.")
        if not is_at_least(user, needed):
            raise HTTPException(403, "Only a supervisor can do that.")
        if body.status == "resolved":
            if len(case.root_cause) < 3 or len(case.action_taken) < 3:
                raise HTTPException(422, "Say what caused the fault and what fixed it before resolving.")
            case.resolved_at = now()
            if case.downtime_minutes is None and case.machine_stopped:
                case.downtime_minutes = int((case.resolved_at - utc(case.created_at)).total_seconds() // 60)
            case.machine_stopped = False
        if body.status in ACTIVE:
            case.resolved_at = None
        case.status = body.status
        _event(case, user, "status", STATUS_TEXT[body.status])
        db.commit()
        if body.status == "resolved":
            _log_from_case(db, case, user)
        elif body.status == "verified" and case.log_entry_id:
            entry = db.get(LogEntry, case.log_entry_id)
            if entry:
                entry.status = "approved"
    elif case.status in ("resolved", "verified") and case.log_entry_id and (body.root_cause or body.action_taken):
        _log_from_case(db, case, user)
    db.commit()
    return get_case(case.id, db, user)


class EventIn(BaseModel):
    kind: Literal["note", "reading"]
    text: str = Field("", max_length=2000)
    label: str = Field("", max_length=80)
    value: str = Field("", max_length=40)
    unit: str = Field("", max_length=20)


@router.post("/cases/{case_id}/events", status_code=201)
def add_event(case_id: int, body: EventIn, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    case = _case(db, case_id)
    if body.kind == "note" and len(body.text.strip()) < 2:
        raise HTTPException(422, "Write a note first.")
    if body.kind == "reading" and (not body.label.strip() or not body.value.strip()):
        raise HTTPException(422, "A reading needs a name and a value.")
    _event(case, user, body.kind, body.text.strip(), label=body.label.strip(), value=body.value.strip(),
           unit=body.unit.strip())
    if case.status == "open":  # recording findings means work has started
        case.status = "in_progress"
        _event(case, user, "status", STATUS_TEXT["in_progress"])
    db.commit()
    return get_case(case.id, db, user)


@router.delete("/cases/{case_id}")
def delete_case(case_id: int, db: Session = Depends(get_db), _=Depends(auth.require("admin"))):
    case = _case(db, case_id)
    for chat in db.scalars(select(Conversation).where(Conversation.case_id == case_id)):
        chat.case_id = None
    db.delete(case)
    db.commit()
    return {"ok": True}


@router.post("/cases/{case_id}/chat")
def case_chat(case_id: int, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    """This user's GearGenie chat for the case, made on first use. It searches the machine's own manuals."""
    case = _case(db, case_id)
    chat = db.scalar(select(Conversation).where(Conversation.case_id == case.id, Conversation.user_id == user.id)
                     .order_by(Conversation.id.desc()).limit(1))
    if chat is None:
        chat = Conversation(user_id=user.id, target=f"m:{case.asset.machine_id}", case_id=case.id,
                            title=f"#{case.id} {case.title}"[:200])
        db.add(chat)
        _event(case, user, "chat", "Asked GearGenie about this fault")
        db.commit()
    question = f"{case.fault_code} {case.symptom or case.title}".strip()
    return {"conversation_id": chat.id, "suggested_question": question[:1000]}


def case_context(db: Session, case_id: int | None) -> str:
    """What has been found so far on a case, for the answer prompt (treated as data, like the sources)."""
    case = db.get(Case, case_id) if case_id else None
    if case is None:
        return ""
    lines = [f"Machine: {case.asset.name} ({case.asset.tag}), at {case.asset.location or 'unknown location'}",
             f"Reported fault: {case.fault_code} {case.symptom or case.title}".strip(),
             f"Machine is {'stopped' if case.machine_stopped else 'running'}"]
    for e in case.events:
        if e.kind == "reading":
            lines.append(f"Measured {e.label}: {e.value} {e.unit}".strip() + (f" ({e.text})" if e.text else ""))
        elif e.kind == "note":
            lines.append(f"Note: {e.text}")
    rep = repeats(db, case)
    if rep["same_code"]:
        lines.append(f"Same fault {rep['same_code']} time(s) before on this machine in {REPEAT_DAYS} days. Earlier fixes: "
                     + "; ".join(r["action_taken"] or "unknown" for r in rep["recent"]))
    return "\n".join(lines)[:3000]
