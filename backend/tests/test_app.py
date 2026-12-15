"""Search, answering, roles and logs through the real API with fake models (no network)."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app import codes, db, evaluate, main, vision
from app import llm as llm_module
from app.answer import Draft, PastFix, Step
from app.config import get_settings
from app.search import Retriever
from conftest import FakeEmbedder, FakeReranker, make_manual

HEAD = {"X-Requested-With": "geargenie"}


class FakeLLM:
    def __init__(self, draft=None, reading=None, verdict=None):
        self.draft, self.reading, self.verdict, self.prompts = draft, reading, verdict, []

    def generate(self, _system, contents, schema):
        self.prompts.append(contents)
        return {"Draft": self.draft, "Reading": self.reading, "Verdict": self.verdict}[schema.__name__]

    def image_part(self, data, mime):
        return (mime, len(data))


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "admin_password", "")
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    engine = db.init_db()
    retriever = Retriever(QdrantClient(":memory:"), FakeEmbedder(), FakeReranker())
    monkeypatch.setattr(main, "_retriever", retriever)
    from app import auth
    auth._failures.clear()
    with TestClient(main.app) as c:
        c.retriever = retriever
        yield c
    engine.dispose()


def login(client, role):
    passwords = {"admin": "admin12345", "supervisor": "super12345", "technician": "tech12345"}
    response = client.post("/api/auth/login", json={"username": role, "password": passwords[role]}, headers=HEAD)
    assert response.status_code == 200, response.text


def load_manual(client, tmp_path, model="MS300"):
    login(client, "admin")
    machine = next(m for m in client.get("/api/machines").json() if m["model"] == model)
    pdf = make_manual(tmp_path / f"{model}.pdf")
    response = client.post("/api/manuals", headers=HEAD, data={"machine_id": machine["id"], "title": "Demo"},
                           files={"file": ("a.pdf", pdf.read_bytes(), "application/pdf")})
    assert response.status_code == 202, response.text
    for _ in range(100):
        status = client.get("/api/manuals").json()[-1]
        if status["status"] != "processing":
            break
        time.sleep(0.1)
    assert status["status"] == "ready", status
    return machine["id"], status["id"]


def test_code_matching():
    known = {"1", "f1", "oca", "ocd", "ol"}
    assert codes.match("drive shows OC fault", known) == {"oca", "ocd"}
    assert codes.match("F0001 on start", known) == {"f1"}
    assert codes.match("fault 0001", known) == {"1"}
    assert codes.match("1 phase 230 V supply", known) == set()


def test_login_required_and_csrf_header(client):
    assert client.get("/api/machines").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "admin12345"}).status_code == 403
    assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}, headers=HEAD).status_code == 401


def test_roles(client):
    login(client, "technician")
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/eval/runs").status_code == 403
    assert client.post("/api/machines", json={"brand": "X", "model": "Y"}, headers=HEAD).status_code == 403
    login(client, "supervisor")
    assert client.get("/api/eval/runs").status_code == 200
    assert client.post("/api/eval/runs", json={"kind": "retrieval"}, headers=HEAD).status_code == 403
    login(client, "admin")
    assert len(client.get("/api/users").json()) == 3


def test_upload_rejects_non_pdf_and_duplicates(client, tmp_path):
    machine_id, _ = load_manual(client, tmp_path)
    bad = client.post("/api/manuals", headers=HEAD, data={"machine_id": machine_id, "title": "x"},
                      files={"file": ("a.pdf", b"hello", "application/pdf")})
    assert bad.status_code == 415
    again = client.post("/api/manuals", headers=HEAD, data={"machine_id": machine_id, "title": "x"},
                        files={"file": ("a.pdf", (tmp_path / "MS300.pdf").read_bytes(), "application/pdf")})
    assert again.status_code == 409


def test_answer_cites_pages_drops_unsupported_steps_and_filters_by_machine(client, tmp_path, monkeypatch):
    machine_id, manual_id = load_manual(client, tmp_path)
    llm = FakeLLM(Draft(found=True, summary="Overcurrent.", steps=[
        Step(text="Check the motor cable [1]", sources=[1]), Step(text="Invented step", sources=[99])],
        safety_warnings=[Step(text="Cited warning", sources=[1]), Step(text="Invented warning", sources=[])]))
    monkeypatch.setattr(llm_module, "get_llm", lambda: llm)
    result = client.post("/api/chat", headers=HEAD, json={"question": "F1 fault what to check?",
                                                          "machine_id": machine_id}).json()
    assert result["found"] and [s["text"] for s in result["steps"]] == ["Check the motor cable"]
    assert result["sources"][0]["page"] == 2 and "Overcurrent" in result["sources"][0]["text"]
    assert result["safety_warnings"][1:] == ["Cited warning (manual p.2)"]
    assert client.get(f"/api/manuals/{manual_id}/pages/2").content[:4] == b"\x89PNG"

    other = next(m for m in client.get("/api/machines").json() if m["model"] == "ACS355")
    empty = client.post("/api/chat", headers=HEAD, json={"question": "F1 fault", "machine_id": other["id"]}).json()
    assert empty["sources"] == [] and not empty["found"]
    assert client.post("/api/chat", headers=HEAD, json={"question": "F1 fault"}).status_code == 400


def test_answer_without_valid_citations_is_not_shown(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(Draft(found=True, summary="Guess",
                                                               steps=[Step(text="Do magic", sources=[])])))
    result = client.post("/api/chat", headers=HEAD, json={"question": "F2", "machine_id": machine_id}).json()
    assert not result["found"] and result["steps"] == []


def test_without_gemini_the_manual_passages_are_still_returned(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    from app import llm
    monkeypatch.setattr(llm, "_llm", None)
    result = client.post("/api/chat", headers=HEAD, json={"question": "F3", "machine_id": machine_id}).json()
    assert result["mode"] == "search_only" and result["sources"] and "API key" in result["notice"]


def test_log_memory_and_review(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    login(client, "technician")
    entry = client.post("/api/logs", headers=HEAD, json={
        "machine_id": machine_id, "fault_code": "F1", "symptom": "F1 on start",
        "action": "replaced capacitor"}).json()
    assert entry["status"] == "pending"
    assert client.patch(f"/api/logs/{entry['id']}", json={"status": "approved"}, headers=HEAD).status_code == 403

    llm = FakeLLM(Draft(found=True, summary="x", steps=[Step(text="Check", sources=[1])],
                        past_fixes=[PastFix(text="Capacitor replaced before", log_ids=[entry["id"]]),
                                    PastFix(text="Made up", log_ids=[12345])]))
    monkeypatch.setattr(llm_module, "get_llm", lambda: llm)
    ask = lambda: client.post("/api/chat", headers=HEAD, json={"question": "F1 again", "machine_id": machine_id}).json()
    result = ask()
    assert [l["id"] for l in result["logs"]] == [entry["id"]] and len(result["past_fixes"]) == 1
    assert "replaced capacitor" in llm.prompts[-1]

    login(client, "supervisor")
    assert client.patch(f"/api/logs/{entry['id']}", json={"status": "rejected"}, headers=HEAD).status_code == 200
    assert ask()["logs"] == []


def test_photo_matches_nameplate(client, monkeypatch):
    login(client, "technician")
    reading = vision.Reading(brand="DELTA", model="VFD2A8MS21ANSAA", error_code="ocA", confidence="high")
    monkeypatch.setattr(vision, "get_llm", lambda: FakeLLM(reading=reading))
    result = client.post("/api/photo", headers=HEAD, files={"file": ("p.jpg", b"jpeg", "image/jpeg")}).json()
    assert result["matches"][0]["model"] == "MS300" and result["matches"][0]["model_matched"]
    assert result["error_code"] == "ocA"
    assert client.post("/api/photo", headers=HEAD,
                       files={"file": ("p.gif", b"x", "image/gif")}).status_code == 415


def test_evaluation_metrics(client, tmp_path):
    load_manual(client, tmp_path)
    questions = [{"id": 1, "machine": "MS300", "question": "F1 Overcurrent remedy", "pages": [2], "answerable": True},
                 {"id": 2, "machine": "MS300", "question": "paint colour", "pages": [], "answerable": False},
                 {"id": 3, "machine": "ACS355", "question": "not loaded", "pages": [1], "answerable": True}]
    with db.session() as s:
        retrieval = evaluate.retrieval_eval(s, client.retriever, questions)
        assert retrieval["questions"] == 1 and retrieval["skipped"] == 1
        assert retrieval["summary"]["hybrid_rerank"]["hit_at_5"] == 1.0
        llm = FakeLLM(Draft(found=True, summary="s", steps=[Step(text="t", sources=[1])]),
                      verdict=evaluate.Verdict(claims=[evaluate.Claim(claim="a", supported=True),
                                                       evaluate.Claim(claim="b", supported=False)]))
        answers = evaluate.answer_eval(s, client.retriever, questions, limit=2, llm=llm, pause=0)
    assert answers["summary"]["faithfulness"] == 0.5 and answers["summary"]["hallucination_rate"] == 1.0
    assert answers["summary"]["refused_when_unanswerable"] == 0.0
    run_id = evaluate.save_run(answers, "test")
    login(client, "supervisor")
    assert client.get(f"/api/eval/runs/{run_id}").json()["label"] == "test"
    assert client.get("/api/eval/runs/..%2Fjwt_secret").status_code == 404


def test_delete_manual_removes_it_from_search(client, tmp_path):
    machine_id, manual_id = load_manual(client, tmp_path)
    assert client.delete(f"/api/manuals/{manual_id}", headers=HEAD).status_code == 200
    with db.session() as s:
        assert client.retriever.search(s, "F1", [machine_id]) == []


def test_web_app_files_for_client_side_navigation(client, tmp_path, monkeypatch):
    out = tmp_path / "out"
    (out / "users" / "__next.users").mkdir(parents=True)
    (out / "users.html").write_text("<p>users</p>")
    (out / "users" / "__next.users" / "__PAGE__.txt").write_text("segment")
    (out / "404.html").write_text("missing")
    (tmp_path / "secret.txt").write_text("secret")
    monkeypatch.setattr(get_settings(), "static_dir", out)
    assert client.get("/users").text == "<p>users</p>"
    assert client.head("/users").status_code == 200
    assert client.get("/users/__next.users.__PAGE__.txt").text == "segment"
    assert client.get("/%2e%2e/secret.txt").status_code == 404


def test_exact_code_match_is_not_pinned_when_reranker_rejects_it(client, tmp_path):
    """A row that merely shares a number ("Code: 01" in a Modbus table) must not outrank relevant passages."""
    machine_id, _ = load_manual(client, tmp_path)

    class Picky(FakeReranker):
        def scores(self, query, texts):
            return [-11.0 if "F1" in t else 3.0 for t in texts]

    client.retriever._reranker = Picky()
    with db.session() as s:
        hits = client.retriever.search(s, "F1 overcurrent", [machine_id], k=6)
    assert hits and not hits[0].exact_code
    assert all(not h.exact_code for h in hits if h.score < -5)


def stream(client, conversation_id, **body):
    response = client.post(f"/api/conversations/{conversation_id}/messages", headers=HEAD, json=body)
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line]


def test_conversations_are_saved_streamed_and_private(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    llm = FakeLLM(Draft(found=True, summary="Overcurrent.", steps=[Step(text="Check the motor cable", sources=[1])]))
    monkeypatch.setattr(llm_module, "get_llm", lambda: llm)
    login(client, "technician")
    assert client.post("/api/conversations", headers=HEAD, json={"target": "m:9999"}).status_code == 404
    chat = client.post("/api/conversations", headers=HEAD, json={"target": f"m:{machine_id}"}).json()
    assert chat["target_label"] == "Delta MS300"

    events = stream(client, chat["id"], question="F1 fault on start, what should I check?")
    assert [e["type"] for e in events] == ["user", "status", "sources", "status", "message"]
    assert events[0]["title"] == "F1 fault on start, what should I check?"
    assert events[2]["sources"][0]["page"] == 2
    answer = events[-1]["message"]
    assert answer["answer"]["found"] and answer["text"] == "Overcurrent.\n1. Check the motor cable"

    # A follow-up carries the earlier turns to the model.
    stream(client, chat["id"], question="and then?")
    assert "Check the motor cable" in llm.prompts[-1]

    # Regenerating replaces the last answer instead of adding a question.
    events = stream(client, chat["id"], regenerate=True)
    assert [e["type"] for e in events] == ["status", "sources", "status", "message"]
    saved = client.get(f"/api/conversations/{chat['id']}").json()
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "user", "assistant"]

    rated = client.patch(f"/api/messages/{answer['id']}", headers=HEAD, json={"feedback": -1, "note": "too vague"})
    assert rated.json()["feedback"] == -1
    assert client.get("/api/feedback").status_code == 403
    assert [c["id"] for c in client.get("/api/conversations?q=motor cable").json()] == [chat["id"]]
    assert client.get("/api/conversations?q=nothing-like-this").json() == []

    # Another user cannot see, answer in, rate or delete this chat.
    login(client, "supervisor")
    assert client.get("/api/conversations").json() == []
    assert client.get(f"/api/conversations/{chat['id']}").status_code == 404
    assert client.post(f"/api/conversations/{chat['id']}/messages", headers=HEAD, json={"question": "hi there"}).status_code == 404
    assert client.patch(f"/api/messages/{answer['id']}", headers=HEAD, json={"feedback": 1}).status_code == 404
    report = client.get("/api/feedback").json()
    assert report["not_helpful"] == 1 and report["recent_not_helpful"][0]["note"] == "too vague"
    assert report["recent_not_helpful"][0]["question"].startswith("F1 fault")

    login(client, "technician")
    assert client.patch(f"/api/conversations/{chat['id']}", headers=HEAD, json={"title": "Line 2 drive"}).json()["title"] == "Line 2 drive"
    assert client.delete(f"/api/conversations/{chat['id']}", headers=HEAD).status_code == 200
    assert client.get("/api/conversations").json() == []


def test_brand_conversation_and_answer_error_is_reported(client, tmp_path, monkeypatch):
    load_manual(client, tmp_path)

    class Broken:
        def generate(self, *_):
            raise RuntimeError("boom")

    monkeypatch.setattr(llm_module, "get_llm", lambda: Broken())
    chat = client.post("/api/conversations", headers=HEAD, json={"target": "b:Delta"}).json()
    assert chat["target_label"] == "All Delta manuals"
    events = stream(client, chat["id"], question="F1 fault")
    assert events[-1]["type"] == "error"
    assert client.post(f"/api/conversations/{chat['id']}/messages", headers=HEAD, json={"question": " "}).status_code == 422


def test_general_advice_only_when_manual_does_not_cover_it(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    ask = lambda q: client.post("/api/chat", headers=HEAD, json={"question": q, "machine_id": machine_id}).json()

    covered = Draft(found=True, summary="Overcurrent.", steps=[Step(text="Check cable", sources=[1])],
                    general_advice=["Something from outside the manual"])
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(covered))
    assert ask("F1 fault")["general_advice"] == []

    uncovered = Draft(found=False, summary="The loaded manual does not list F0235.",
                      general_advice=["Confirm the exact code on the display", "Check encoder wiring"],
                      follow_up="What does the display show exactly?")
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(uncovered))
    result = ask("F0235 motor will not enable")
    assert not result["found"] and result["general_advice"] == ["Confirm the exact code on the display", "Check encoder wiring"]
    assert result["follow_up"] and result["safety_warnings"]  # general advice always comes with the lock-out warning

    monkeypatch.setattr(get_settings(), "general_advice", False)
    assert ask("F0235 motor will not enable")["general_advice"] == []

    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(Draft(found=False, summary="Hi! Tell me the fault.", small_talk=True)))
    chat = ask("hello there")
    assert chat["mode"] == "chat" and chat["sources"] == [] and chat["summary"].startswith("Hi")


def test_regenerating_keeps_the_rating_of_the_replaced_answer(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(Draft(found=True, summary="x", steps=[Step(text="Check", sources=[1])])))
    chat = client.post("/api/conversations", headers=HEAD, json={"target": f"m:{machine_id}"}).json()
    first = stream(client, chat["id"], question="F1 fault")[-1]["message"]
    client.patch(f"/api/messages/{first['id']}", headers=HEAD, json={"feedback": -1, "note": "wrong page"})
    stream(client, chat["id"], regenerate=True)
    shown = client.get(f"/api/conversations/{chat['id']}").json()["messages"]
    assert len(shown) == 2 and shown[1]["id"] != first["id"]
    login(client, "supervisor")
    assert client.get("/api/feedback").json()["recent_not_helpful"][0]["note"] == "wrong page"


def test_related_pages_are_not_called_an_exact_match(client, tmp_path, monkeypatch):
    """The screenshot bug: a code missing from the manual was badged "From your manual"."""
    machine_id, _ = load_manual(client, tmp_path)
    related = Draft(found=False, coverage="related", summary="F0235 isn't listed, but the encoder faults point to the same checks.",
                    steps=[Step(text="Check encoder wiring", sources=[1])], general_advice=["Confirm the code on the display"])
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(related))
    result = client.post("/api/chat", headers=HEAD, json={"question": "F0235 motor will not enable", "machine_id": machine_id}).json()
    assert result["coverage"] == "related" and not result["found"]
    assert result["steps"][0]["sources"] == [1] and result["general_advice"] == ["Confirm the code on the display"]

    # A claimed match with no traceable step is downgraded, never shown as covered.
    bogus = Draft(found=True, coverage="direct", summary="It means X.", steps=[Step(text="Do Y", sources=[99])])
    monkeypatch.setattr(llm_module, "get_llm", lambda: FakeLLM(bogus))
    result = client.post("/api/chat", headers=HEAD, json={"question": "F9 fault", "machine_id": machine_id}).json()
    assert result["coverage"] == "none" and result["steps"] == []


def test_a_deleted_chat_can_carry_on_with_its_context(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    llm = FakeLLM(Draft(found=True, summary="ok", steps=[Step(text="Check", sources=[1])]))
    monkeypatch.setattr(llm_module, "get_llm", lambda: llm)
    chat = client.post("/api/conversations", headers=HEAD, json={"target": f"m:{machine_id}", "carry": [
        {"role": "user", "text": "F0235 motor won't enable"}, {"role": "assistant", "text": "Check the encoder."}]}).json()
    assert chat["title"].startswith("F0235")
    assert [m["role"] for m in client.get(f"/api/conversations/{chat['id']}").json()["messages"]] == ["user", "assistant"]
    stream(client, chat["id"], question="what can we do for this")
    assert "Check the encoder." in llm.prompts[-1] and "F0235 motor won't enable" in llm.prompts[-1]
