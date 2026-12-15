"""Saved conversations: a chat history per user, with answers streamed stage by stage."""
import json
from typing import Literal
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from . import auth
from .answer import compose, plain_text, retrieve
from .db import Conversation, Machine, Message, User, get_db, session
from .cases import case_context
from .llm import get_llm_or_reason

log = logging.getLogger("geargenie.chats")
router = APIRouter(prefix="/api")
TARGET = r"^(m:\d+|b:.{1,80})$"
HISTORY_TURNS = 6


def _retriever():
    from .main import retriever  # imported late: main includes this router
    return retriever()


def target_ids(db: Session, target: str) -> list[int]:
    """Machine ids that a conversation searches. An unknown machine searches nothing."""
    kind, _, value = target.partition(":")
    if kind == "m":
        return [int(value)] if value.isdigit() and db.get(Machine, int(value)) else []
    return list(db.scalars(select(Machine.id).where(Machine.brand == value)))


def target_label(db: Session, target: str) -> str:
    kind, _, value = target.partition(":")
    if kind == "m" and value.isdigit():
        machine = db.get(Machine, int(value))
        return f"{machine.brand} {machine.model}" if machine else "Removed machine"
    return f"All {value} manuals"


def conversation_dict(c: Conversation, label: str = "") -> dict:
    return {"id": c.id, "title": c.title, "target": c.target, "target_label": label, "case_id": c.case_id,
            "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}


def message_dict(m: Message) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "answer": json.loads(m.data) if m.data else None,
            "feedback": m.feedback, "created_at": m.created_at.isoformat()}


def own(db: Session, conversation_id: int, user: User) -> Conversation:
    """A conversation of this user. Other users' chats are reported as missing, not forbidden."""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(404, "Conversation not found.")
    return conversation


def title_from(question: str) -> str:
    text = " ".join(question.split())
    return text if len(text) <= 60 else text[:57].rsplit(" ", 1)[0] + "…"


@router.get("/conversations")
def list_conversations(q: str = "", db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        in_messages = select(Message.conversation_id).where(Message.text.ilike(like), Message.replaced.is_(False))
        stmt = stmt.where(or_(Conversation.title.ilike(like), Conversation.id.in_(in_messages)))
    rows = db.scalars(stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(200))
    return [conversation_dict(c, target_label(db, c.target)) for c in rows]


class Carried(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


class NewConversation(BaseModel):
    target: str = Field(pattern=TARGET)
    # The visible messages of a chat that was deleted elsewhere, so the conversation can carry on with its context.
    carry: list[Carried] = Field(default_factory=list, max_length=20)


@router.post("/conversations", status_code=201)
def create_conversation(body: NewConversation, db: Session = Depends(get_db),
                        user: User = Depends(auth.current_user)):
    if not target_ids(db, body.target):
        raise HTTPException(404, "That machine or brand is not in the library.")
    conversation = Conversation(user_id=user.id, target=body.target)
    db.add(conversation)
    for m in body.carry:
        if m.text.strip():
            conversation.messages.append(Message(role=m.role, text=m.text.strip()))
    if body.carry:
        conversation.title = title_from(next((m.text for m in body.carry if m.role == "user"), "Chat"))
    db.commit()
    return conversation_dict(conversation, target_label(db, conversation.target))


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    conversation = own(db, conversation_id, user)
    return {**conversation_dict(conversation, target_label(db, conversation.target)),
            "messages": [message_dict(m) for m in conversation.messages if not m.replaced]}


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: Rename, db: Session = Depends(get_db),
                        user: User = Depends(auth.current_user)):
    conversation = own(db, conversation_id, user)
    conversation.title = body.title.strip() or conversation.title
    db.commit()
    return conversation_dict(conversation, target_label(db, conversation.target))


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    db.delete(own(db, conversation_id, user))
    db.commit()
    return {"ok": True}


@router.delete("/conversations")
def delete_all_conversations(db: Session = Depends(get_db), user: User = Depends(auth.current_user)):
    ids = select(Conversation.id).where(Conversation.user_id == user.id)
    db.execute(delete(Message).where(Message.conversation_id.in_(ids)))
    db.execute(delete(Conversation).where(Conversation.user_id == user.id))
    db.commit()
    return {"ok": True}


class Send(BaseModel):
    question: str = Field("", max_length=1000)
    regenerate: bool = False


def _event(**data) -> str:
    return json.dumps(data) + "\n"


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: int, body: Send, db: Session = Depends(get_db),
                 user: User = Depends(auth.current_user)):
    """Answer a question. The response is a stream of JSON lines:
    user (the saved question), status, sources (passages found), message (the saved answer) or error."""
    conversation = own(db, conversation_id, user)
    question = body.question.strip()
    if body.regenerate:
        if not any(m.role == "user" and not m.replaced for m in conversation.messages):
            raise HTTPException(400, "There is no question to answer again.")
    elif len(question) < 2:
        raise HTTPException(422, "Type a question first.")
    retriever = _retriever()

    def events():
        with session() as db:
            conversation = db.get(Conversation, conversation_id)
            messages = [m for m in conversation.messages if not m.replaced]
            if body.regenerate:
                # Drop the answers after the last question, then answer that question again.
                last_user = max(i for i, m in enumerate(messages) if m.role == "user")
                for m in messages[last_user + 1:]:
                    m.replaced = True
                question_text = messages[last_user].text
                earlier = messages[:last_user]
            else:
                question_text = question
                earlier = messages
                asked = Message(conversation_id=conversation.id, role="user", text=question_text)
                db.add(asked)
                if not messages:
                    conversation.title = title_from(question_text)
                conversation.updated_at = datetime.now(timezone.utc)
                db.commit()
                yield _event(type="user", message=message_dict(asked), title=conversation.title)
            db.commit()
            history = [{"role": m.role, "text": m.text[:4000]} for m in earlier][-HISTORY_TURNS:]
            try:
                yield _event(type="status", stage="search", text="Searching the manuals")
                sources, logs = retrieve(db, retriever, question_text, target_ids(db, conversation.target), history)
                yield _event(type="sources", sources=[
                    {k: s[k] for k in ("n", "manual_id", "manual", "page", "section")} for s in sources])
                yield _event(type="status", stage="write", text="Writing the answer")
                result = compose(question_text, history, sources, logs, get_llm_or_reason(),
                                 case_context(db, conversation.case_id))
            except Exception:
                log.exception("Answer failed")
                yield _event(type="error", text="Something went wrong while answering. Try again.")
                return
            reply = Message(conversation_id=conversation.id, role="assistant", text=plain_text(result),
                            data=json.dumps(result))
            db.add(reply)
            conversation.updated_at = datetime.now(timezone.utc)
            db.commit()
            yield _event(type="message", message=message_dict(reply))

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


class Feedback(BaseModel):
    feedback: int = Field(ge=-1, le=1)
    note: str = Field("", max_length=1000)


@router.patch("/messages/{message_id}")
def rate_message(message_id: int, body: Feedback, db: Session = Depends(get_db),
                 user: User = Depends(auth.current_user)):
    message = db.get(Message, message_id)
    if message is None or message.role != "assistant":
        raise HTTPException(404, "Message not found.")
    own(db, message.conversation_id, user)
    message.feedback, message.feedback_note = body.feedback, body.note.strip()
    db.commit()
    return message_dict(message)


@router.get("/feedback")
def feedback_report(db: Session = Depends(get_db), _=Depends(auth.require("supervisor"))):
    """Thumbs up and down across all users, with the recent unhelpful answers to look at."""
    counts = dict(db.execute(select(Message.feedback, func.count()).where(
        Message.role == "assistant").group_by(Message.feedback)).all())
    bad = db.scalars(select(Message).where(Message.feedback == -1).order_by(Message.id.desc()).limit(30)).all()
    items = []
    for m in bad:
        question = db.scalar(select(Message.text).where(
            Message.conversation_id == m.conversation_id, Message.role == "user", Message.id < m.id
        ).order_by(Message.id.desc()).limit(1))
        conversation = db.get(Conversation, m.conversation_id)
        owner = db.get(User, conversation.user_id)
        items.append({"id": m.id, "question": question or "", "answer": m.text[:600], "note": m.feedback_note,
                      "machine": target_label(db, conversation.target), "user": owner.name if owner else "",
                      "date": m.created_at.date().isoformat()})
    return {"helpful": counts.get(1, 0), "not_helpful": counts.get(-1, 0), "unrated": counts.get(0, 0),
            "recent_not_helpful": items}
