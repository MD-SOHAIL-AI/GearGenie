"""Retrieval and answer-quality evaluation. Runs are saved as JSON so the dashboard can compare them."""
import json
import logging
import threading
import time
from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answer import answer, gather
from .config import ROOT, get_settings
from .db import Machine, session
from .llm import LLMError, get_llm
from .search import MODES

log = logging.getLogger("geargenie.eval")
QUESTIONS = ROOT / "eval" / "questions.json"
state = {"running": False, "progress": "", "error": ""}
_lock = threading.Lock()

JUDGE = """You check an answer against its sources. Split the answer into factual claims (one per step is usual).
A claim is supported only if the sources state it or directly imply it. Be strict.
Restating what the technician reported in the QUESTION is not a claim; skip it.
Return every claim with supported true or false."""


class Claim(BaseModel):
    claim: str
    supported: bool


class Verdict(BaseModel):
    claims: list[Claim] = Field(default_factory=list)


def load_questions() -> list[dict]:
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))


def runs_dir():
    path = get_settings().data_dir / "eval_runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _usable(db: Session, questions: list[dict]) -> tuple[list[dict], int]:
    """Attach machine ids; drop questions whose manual is not loaded."""
    ready = {m.model: m.id for m in db.scalars(select(Machine)) if any(x.status == "ready" for x in m.manuals)}
    usable = [{**q, "machine_id": ready[q["machine"]]} for q in questions if q["machine"] in ready]
    return usable, len(questions) - len(usable)


def first_hit_rank(sources: list[dict], pages: list[int]) -> int:
    return next((s["n"] for s in sources if s["page"] in pages), 0)


def retrieval_eval(db: Session, retriever, questions: list[dict], modes=MODES, progress=None) -> dict:
    usable, skipped = _usable(db, questions)
    usable = [q for q in usable if q["answerable"]]
    summary, details = {}, {q["id"]: {"id": q["id"], "question": q["question"], "machine": q["machine"],
                                      "ranks": {}} for q in usable}
    for mode in modes:
        ranks, started = [], time.time()
        for i, q in enumerate(usable, start=1):
            rank = first_hit_rank(gather(db, retriever, q["question"], [q["machine_id"]], mode), q["pages"])
            ranks.append(rank)
            details[q["id"]]["ranks"][mode] = rank
            if progress and i % 5 == 0:
                progress(f"{mode}: {i} of {len(usable)}")
        count = len(ranks) or 1
        summary[mode] = {
            "hit_at_1": round(sum(r == 1 for r in ranks) / count, 3),
            "hit_at_5": round(sum(0 < r <= 5 for r in ranks) / count, 3),
            "mrr": round(sum(1 / r for r in ranks if r) / count, 3),
            "seconds_per_query": round((time.time() - started) / count, 2),
        }
    return {"kind": "retrieval", "questions": len(usable), "skipped": skipped, "summary": summary,
            "details": list(details.values())}


def answer_eval(db: Session, retriever, questions: list[dict], limit: int, llm=None, progress=None,
                pause: float = 4.0) -> dict:
    llm = llm or get_llm()
    usable, skipped = _usable(db, questions)
    # Keep the answerable / unanswerable mix when sampling.
    yes = [q for q in usable if q["answerable"]]
    no = [q for q in usable if not q["answerable"]]
    take_no = min(len(no), max(1, round(limit * len(no) / (len(usable) or 1)))) if no else 0
    take_yes = min(len(yes), max(0, limit - take_no))
    step = max(1, len(yes) // (take_yes or 1))
    sample = yes[::step][:take_yes] + no[:take_no]

    details, errors = [], 0
    for i, q in enumerate(sample, start=1):
        if progress:
            progress(f"Answering {i} of {len(sample)}")
        result = answer(db, retriever, q["question"], [q["machine_id"]], llm=llm)
        if result["mode"] != "answer":
            errors += 1
            if errors >= 3 and not details:
                raise LLMError(result["notice"] or "Gemini is unavailable.")
            continue
        row = {"id": q["id"], "question": q["question"], "machine": q["machine"], "answerable": q["answerable"],
               "found": result["found"], "faithfulness": None, "unsupported": []}
        if result["found"]:
            cited = "\n\n".join(f"[{s['n']}] {s['section']}\n{s['text']}" for s in result["sources"])
            claims_text = "\n".join([result["summary"], *(s["text"] for s in result["steps"]),
                                     *result["safety_warnings"][1:]])  # [0] is the app's own fixed warning
            try:
                verdict = llm.generate(JUDGE, f"QUESTION:\n{q['question']}\n\nSOURCES:\n{cited}\n\nANSWER:\n{claims_text}", Verdict)
            except LLMError:
                errors += 1
                continue
            if verdict.claims:
                row["faithfulness"] = round(sum(c.supported for c in verdict.claims) / len(verdict.claims), 3)
                row["unsupported"] = [c.claim for c in verdict.claims if not c.supported]
            row["cited_expected_page"] = any(
                s["page"] in q["pages"] for s in result["sources"]
                if any(s["n"] in st["sources"] for st in result["steps"])) if q["answerable"] else None
        details.append(row)
        time.sleep(pause)  # stay inside free-tier rate limits

    def mean(values):
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 3) if values else None

    judged = [d for d in details if d["faithfulness"] is not None]
    summary = {
        "faithfulness": mean(d["faithfulness"] for d in judged),
        "hallucination_rate": mean(bool(d["unsupported"]) for d in judged),
        "answered_when_answerable": mean(d["found"] for d in details if d["answerable"]),
        "refused_when_unanswerable": mean(not d["found"] for d in details if not d["answerable"]),
        "cited_the_right_page": mean(d.get("cited_expected_page") for d in details),
    }
    return {"kind": "answers", "questions": len(details), "skipped": skipped, "errors": errors,
            "summary": summary, "details": details}


def save_run(result: dict, label: str = "") -> str:
    stamp = datetime.now(timezone.utc)
    run_id = f"{stamp:%Y%m%d-%H%M%S}-{result['kind']}"
    result.update(id=run_id, label=label[:80], created_at=stamp.isoformat())
    (runs_dir() / f"{run_id}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return run_id


def list_runs() -> list[dict]:
    runs = []
    for path in sorted(runs_dir().glob("*.json"), reverse=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        runs.append({k: data.get(k) for k in ("id", "kind", "label", "created_at", "questions", "summary", "errors")})
    return runs


def start_run(retriever, kind: str, limit: int, label: str) -> bool:
    with _lock:
        if state["running"]:
            return False
        state.update(running=True, progress="Starting", error="")

    def work():
        try:
            with session() as db:
                report = lambda text: state.update(progress=text)
                if kind == "retrieval":
                    result = retrieval_eval(db, retriever, load_questions(), progress=report)
                else:
                    result = answer_eval(db, retriever, load_questions(), limit, progress=report)
            if result["questions"]:
                save_run(result, label)
            else:
                state["error"] = "No test questions match the loaded manuals."
        except LLMError as error:
            state["error"] = str(error)
        except Exception:
            log.exception("Evaluation failed")
            state["error"] = "Evaluation failed. See the server log."
        finally:
            state.update(running=False, progress="")

    threading.Thread(target=work, daemon=True).start()
    return True
