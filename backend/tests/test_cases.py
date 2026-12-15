"""Machine records and fault cases through the API, with fake models (no network)."""
from app import llm as llm_module
from app.answer import Draft, Step
from test_app import HEAD, FakeLLM, client, load_manual, login, stream  # noqa: F401  (client is a fixture)


def make_asset(client, machine_id, tag="L9-TST-01"):
    login(client, "supervisor")
    response = client.post("/api/assets", headers=HEAD, json={
        "machine_id": machine_id, "name": "Test conveyor drive", "tag": tag.lower(), "location": "Line 9"})
    assert response.status_code == 201, response.text
    return response.json()


def test_machine_records(client, tmp_path):
    machine_id, _ = load_manual(client, tmp_path)
    asset = make_asset(client, machine_id)
    assert asset["tag"] == "L9-TST-01" and asset["state"] == "ok" and asset["machine"] == "Delta MS300"
    duplicate = client.post("/api/assets", headers=HEAD, json={"machine_id": machine_id, "name": "Other", "tag": "l9-tst-01"})
    assert duplicate.status_code == 409
    login(client, "technician")
    assert client.post("/api/assets", headers=HEAD, json={"machine_id": machine_id, "name": "X", "tag": "X1"}).status_code == 403
    assert any(a["id"] == asset["id"] for a in client.get("/api/assets?q=line 9").json())
    svg = client.get("/api/qr", params={"text": f"http://plant/assets?id={asset['id']}"})
    assert svg.status_code == 200 and svg.text.lstrip().startswith("<svg")

    # A model in use on the floor cannot be deleted from the library.
    login(client, "admin")
    assert client.delete(f"/api/machines/{machine_id}", headers=HEAD).status_code == 409


def test_case_lifecycle_feeds_the_fix_log(client, tmp_path):
    machine_id, _ = load_manual(client, tmp_path)
    asset = make_asset(client, machine_id)
    login(client, "technician")
    me = client.get("/api/auth/me").json()
    case = client.post("/api/cases", headers=HEAD, json={
        "asset_id": asset["id"], "fault_code": "F1", "symptom": "Trips on start", "priority": "high",
        "machine_stopped": True}).json()
    assert case["status"] == "open" and case["title"] == "F1 Trips on start" and case["events"][0]["kind"] == "opened"
    assert client.get(f"/api/assets/{asset['id']}").json()["state"] == "down"
    assert client.get("/api/cases/summary").json()["stopped"] == 1

    # Recording a reading starts the work.
    case = client.post(f"/api/cases/{case['id']}/events", headers=HEAD, json={
        "kind": "reading", "label": "Insulation resistance", "value": "0.4", "unit": "MΩ"}).json()
    assert case["status"] == "in_progress"
    case = client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"assigned_to_id": me["id"]}).json()
    assert case["assigned_to"] == me["name"]
    supervisor = next(p for p in client.get("/api/people").json() if p["role"] == "supervisor")
    assert client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"assigned_to_id": supervisor["id"]}).status_code == 403

    # Resolving needs a cause and a fix; then it lands in the fix log for review.
    assert client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"status": "resolved"}).status_code == 422
    case = client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={
        "status": "resolved", "root_cause": "Wet motor terminal box", "action_taken": "Dried and resealed the box"}).json()
    assert case["status"] == "resolved" and case["downtime_minutes"] is not None and not case["machine_stopped"]
    entry = next(l for l in client.get("/api/logs").json() if l["id"] == case["log_entry_id"])
    assert entry["status"] == "pending" and "Wet motor terminal box" in entry["action"]

    assert client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"status": "verified"}).status_code == 403
    login(client, "supervisor")
    case = client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"status": "verified"}).json()
    assert case["status"] == "verified"
    entry = next(l for l in client.get("/api/logs").json() if l["id"] == case["log_entry_id"])
    assert entry["status"] == "approved"
    assert client.patch(f"/api/cases/{case['id']}", headers=HEAD, json={"status": "resolved"}).status_code == 409
    assert [e["kind"] for e in case["events"]].count("status") >= 3


def test_repeat_faults_and_case_chat_uses_case_notes(client, tmp_path, monkeypatch):
    machine_id, _ = load_manual(client, tmp_path)
    asset = make_asset(client, machine_id)
    login(client, "technician")
    first = client.post("/api/cases", headers=HEAD, json={"asset_id": asset["id"], "fault_code": "F0001", "symptom": "trip"}).json()
    client.patch(f"/api/cases/{first['id']}", headers=HEAD, json={
        "status": "resolved", "root_cause": "Ramp too short", "action_taken": "Raised ramp-up time to 10 s"})
    second = client.post("/api/cases", headers=HEAD, json={"asset_id": asset["id"], "fault_code": "F1", "symptom": "trip again"}).json()
    assert second["repeats"]["same_code"] == 1 and second["repeats"]["recent"][0]["id"] == first["id"]
    assert client.get(f"/api/assets/{asset['id']}").json()["stats"]["top_codes"] == [["F0001", 2]]

    client.post(f"/api/cases/{second['id']}/events", headers=HEAD, json={
        "kind": "reading", "label": "DC bus voltage", "value": "610", "unit": "V"})
    llm = FakeLLM(Draft(found=True, summary="ok", steps=[Step(text="Check", sources=[1])]))
    monkeypatch.setattr(llm_module, "get_llm", lambda: llm)
    chat = client.post(f"/api/cases/{second['id']}/chat", headers=HEAD).json()
    assert chat["suggested_question"].startswith("F1")
    again = client.post(f"/api/cases/{second['id']}/chat", headers=HEAD).json()
    assert again["conversation_id"] == chat["conversation_id"]  # one chat per case and person
    detail = client.get(f"/api/conversations/{chat['conversation_id']}").json()
    assert detail["case_id"] == second["id"] and detail["target"] == f"m:{machine_id}"
    stream(client, chat["conversation_id"], question="F1 what next?")
    prompt = llm.prompts[-1]
    assert "Measured DC bus voltage: 610 V" in prompt and "Raised ramp-up time to 10 s" in prompt
    assert client.get(f"/api/cases/{second['id']}").json()["conversation_id"] == chat["conversation_id"]


def test_admin_can_delete_a_fix_log_entry(client, tmp_path):
    machine_id, _ = load_manual(client, tmp_path)
    login(client, "technician")
    entry = client.post("/api/logs", headers=HEAD, json={"machine_id": machine_id, "fault_code": "F1",
                                                         "symptom": "trip", "action": "made up fix"}).json()
    assert client.delete(f"/api/logs/{entry['id']}", headers=HEAD).status_code == 403
    login(client, "admin")
    assert client.delete(f"/api/logs/{entry['id']}", headers=HEAD).status_code == 200
    assert all(l["id"] != entry["id"] for l in client.get("/api/logs").json())
