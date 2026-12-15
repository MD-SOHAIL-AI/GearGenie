"""Database tables. SQLite by default, Postgres when DATABASE_URL is set."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(20))  # technician | supervisor | admin
    password_hash: Mapped[str] = mapped_column(String(300))


class Machine(Base):
    __tablename__ = "machines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    brand: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(40), default="VFD")
    # Comma-separated fragments that appear on nameplates, used by photo lookup.
    aliases: Mapped[str] = mapped_column(Text, default="")
    manuals: Mapped[list["Manual"]] = relationship(back_populates="machine", cascade="all, delete-orphan")


class Manual(Base):
    __tablename__ = "manuals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"))
    title: Mapped[str] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    pages: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="processing")  # processing | ready | failed
    error: Mapped[str] = mapped_column(Text, default="")
    machine: Mapped[Machine] = relationship(back_populates="manuals")
    chunks: Mapped[list["Chunk"]] = relationship(cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    manual_id: Mapped[int] = mapped_column(ForeignKey("manuals.id"), index=True)
    machine_id: Mapped[int] = mapped_column(Integer, index=True)
    page: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(500), default="")
    kind: Mapped[str] = mapped_column(String(10))  # text | table | fault
    text: Mapped[str] = mapped_column(Text)
    codes: Mapped[str] = mapped_column(String(200), default="")  # space-separated fault codes
    has_figure: Mapped[bool] = mapped_column(Boolean, default=False)


class LogEntry(Base):
    __tablename__ = "logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    fault_code: Mapped[str] = mapped_column(String(40), default="")
    symptom: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    technician: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | rejected
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class Conversation(Base):
    """A saved chat. Each one belongs to one user and searches one machine ("m:<id>") or brand ("b:<brand>")."""
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New chat")
    target: Mapped[str] = mapped_column(String(100))
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # chat opened from a fault case
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    messages: Mapped[list["Message"]] = relationship(cascade="all, delete-orphan", order_by="Message.id")


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))  # user | assistant
    text: Mapped[str] = mapped_column(Text)
    data: Mapped[str] = mapped_column(Text, default="")  # the full answer as JSON, for assistant messages
    feedback: Mapped[int] = mapped_column(Integer, default=0)  # 1 helpful, -1 not helpful
    feedback_note: Mapped[str] = mapped_column(Text, default="")
    # An answer replaced by "answer again" is kept (with its rating) but no longer shown or used as history.
    replaced: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Asset(Base):
    """One physical machine on the floor ("Line 2 conveyor drive"), of a model in the library."""
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    tag: Mapped[str] = mapped_column(String(40), unique=True)  # printed on the QR label, e.g. L2-CNV-01
    serial: Mapped[str] = mapped_column(String(80), default="")
    location: Mapped[str] = mapped_column(String(120), default="")
    installed_on: Mapped[str] = mapped_column(String(10), default="")  # YYYY-MM-DD
    notes: Mapped[str] = mapped_column(Text, default="")
    retired: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Case(Base):
    """A fault on one machine, from report to verified fix."""
    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    fault_code: Mapped[str] = mapped_column(String(40), default="")
    symptom: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | in_progress | resolved | verified
    priority: Mapped[str] = mapped_column(String(10), default="normal")  # low | normal | high | critical
    machine_stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_by: Mapped[str] = mapped_column(String(120), default="")
    assigned_to_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assigned_to: Mapped[str] = mapped_column(String(120), default="")
    root_cause: Mapped[str] = mapped_column(Text, default="")
    action_taken: Mapped[str] = mapped_column(Text, default="")
    downtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    log_entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the fix log entry made on resolve
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    asset: Mapped[Asset] = relationship()
    events: Mapped[list["CaseEvent"]] = relationship(cascade="all, delete-orphan", order_by="CaseEvent.id")


class CaseEvent(Base):
    """One entry on a case's timeline: opened, status change, note, measured reading, assignment."""
    __tablename__ = "case_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # opened | status | note | reading | assigned | chat
    text: Mapped[str] = mapped_column(Text, default="")
    label: Mapped[str] = mapped_column(String(80), default="")  # reading name, e.g. "DC bus voltage"
    value: Mapped[str] = mapped_column(String(40), default="")
    unit: Mapped[str] = mapped_column(String(20), default="")
    user: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


_engine = None
_Session = None


def init_db(url: str | None = None):
    global _engine, _Session
    url = url or get_settings().db_url
    if url.startswith("sqlite:///"):
        get_settings().data_dir.mkdir(parents=True, exist_ok=True)
    args = {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
    _engine = create_engine(url, connect_args=args)
    _Session = sessionmaker(_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    _add_missing_columns(_engine)
    return _engine


def _add_missing_columns(engine) -> None:
    """create_all makes new tables but never alters old ones; add columns introduced since."""
    added = {("messages", "replaced"): "BOOLEAN NOT NULL DEFAULT FALSE",
             ("conversations", "case_id"): "INTEGER"}
    found = inspect(engine)
    for (table, column), ddl in added.items():
        if found.has_table(table) and column not in {c["name"] for c in found.get_columns(table)}:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def session():
    if _Session is None:
        init_db()
    return _Session()


def get_db():
    with session() as db:
        yield db
