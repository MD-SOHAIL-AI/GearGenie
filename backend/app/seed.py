"""Starter data: accounts, machines, sample manuals and a synthetic maintenance log.

Run `python -m app.seed` (with the server stopped) to load the manuals in data/manuals and the demo logs.
"""
import logging
import random
import sys
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import services
from .auth import hash_password
from .config import get_settings
from .db import Asset, LogEntry, Machine, Manual, User, init_db, now, session

log = logging.getLogger("geargenie.seed")

MACHINES = [
    # brand, model, category, nameplate fragments, manual file in data/manuals
    ("Delta", "MS300", "VFD", "MS21,MS23,MS43,MS11,MS300 series", "delta_ms300.pdf"),
    ("ABB", "ACS355", "VFD", "ACS355-01,ACS355-03", "abb_acs355.pdf"),
    ("Siemens", "SINAMICS V20", "VFD", "V20,6SL3210-5B,SINAMICS V20", "siemens_v20.pdf"),
    ("Kirloskar", "Monoblock pump", "Pump", "KDS,KS,CHOTU,monoblock", "kirloskar.pdf"),
]
DEMO_PASSWORDS = {"admin": "admin12345", "supervisor": "super12345", "technician": "tech12345"}


def seed_basics(db: Session) -> None:
    """Accounts and machines on first start. In production, passwords must be set in the environment."""
    s = get_settings()
    if not db.scalar(select(func.count(User.id))):
        chosen = {"admin": s.admin_password, "supervisor": s.supervisor_password, "technician": s.technician_password}
        if s.app_env == "production" and not chosen["admin"]:
            raise RuntimeError("Set ADMIN_PASSWORD before the first start in production.")
        for role, password in chosen.items():
            if s.app_env == "production" and not password:
                continue
            db.add(User(username=role, name=f"Demo {role}", role=role,
                        password_hash=hash_password(password or DEMO_PASSWORDS[role])))
    if not db.scalar(select(func.count(Machine.id))):
        for brand, model, category, aliases, _file in MACHINES:
            db.add(Machine(brand=brand, model=model, category=category, aliases=aliases))
    db.commit()
    if s.app_env != "production" and not db.scalar(select(func.count(Asset.id))):
        models = {m.model: m.id for m in db.scalars(select(Machine))}
        for model, name, tag, location in SAMPLE_ASSETS:
            if model in models:
                db.add(Asset(machine_id=models[model], name=name, tag=tag, location=location,
                             notes="Sample machine record. Edit it to match your plant, or retire it."))
        db.commit()


# Example machines on a plant floor, so a new install has something to report faults against.
SAMPLE_ASSETS = [
    ("MS300", "Line 1 conveyor drive", "L1-CNV-01", "Line 1, packing bay"),
    ("MS300", "Mixer drive", "L2-MIX-01", "Line 2, mixing room"),
    ("ACS355", "Exhaust fan drive", "UT-FAN-03", "Utility room"),
    ("ACS355", "Crusher feeder drive", "L3-FDR-01", "Line 3, crushing"),
    ("SINAMICS V20", "Cooling tower pump drive", "CT-PMP-02", "Cooling tower"),
    ("Monoblock pump", "Boiler feed pump", "BH-PMP-01", "Boiler house"),
]


# (fault code, symptom, actions that fixed it)
FAULTS = {
    "MS300": [
        ("ocA", "Drive trips ocA while the conveyor starts", ["Increased acceleration time from 3 s to 10 s", "Found a damaged motor cable gland shorting one phase; replaced the cable", "Freed a jammed conveyor roller that was overloading the start"]),
        ("ocd", "ocd trip when the mixer stops", ["Lengthened deceleration time", "Re-terminated a loose motor lead in the terminal box"]),
        ("ocn", "ocn at constant speed under load", ["Cleared product build-up on the fan impeller", "Replaced a failing motor bearing that raised the load"]),
        ("GFF", "Ground fault right after start", ["Dried the motor terminal box after washdown and resealed it", "Replaced motor cable with low insulation resistance"]),
        ("ovd", "Overvoltage trip during deceleration of the centrifuge", ["Added a braking resistor", "Increased deceleration time to 20 s"]),
        ("ovA", "ovA when starting a downhill conveyor", ["Checked supply voltage and moved drive off the capacitor bank feeder"]),
        ("Lvn", "Low voltage trips on the evening shift", ["Tightened a burnt incoming terminal", "Replaced a pitted input contactor"]),
        ("OrP", "Phase loss alarm on the compressor drive", ["Replaced a blown input fuse on one phase"]),
        ("oH1", "Drive overheating by mid-afternoon", ["Cleaned heat sink and replaced the cooling fan", "Moved the panel filter mats to the weekly cleaning list"]),
        ("oL", "oL after running 20 minutes", ["Cleared a partially blocked pump suction", "Corrected the motor rated current parameter"]),
        ("EoL1", "Electronic thermal relay trip on the exhaust fan", ["Reset motor nameplate current in the drive parameters"]),
    ],
    "ACS355": [
        ("F0001", "F0001 overcurrent on crusher feeder start", ["Cleared jammed material and increased acceleration time", "Replaced shorted motor cable"]),
        ("F0002", "F0002 DC overvoltage while stopping the fan", ["Enabled the overvoltage controller and lengthened ramp down"]),
        ("F0003", "F0003 device overtemperature", ["Replaced the drive cooling fan", "Cleaned the heat sink and restored panel clearance"]),
        ("F0004", "F0004 short circuit trip", ["Replaced motor with failed winding insulation"]),
        ("F0006", "F0006 DC undervoltage during monsoon power dips", ["Replaced a weak incoming breaker and tightened terminals"]),
        ("F0009", "F0009 motor temperature trip", ["Cleaned the motor cooling fins and fan cover"]),
        ("F0014", "F0014 external fault with no obvious cause", ["Found a broken wire to the safety relay on the digital input"]),
        ("F0016", "F0016 earth fault after cable work", ["Repaired nicked cable insulation at the tray edge"]),
        ("F0022", "F0022 supply phase fault", ["Replaced a blown line fuse"]),
    ],
    "SINAMICS V20": [
        ("F1", "F1 overcurrent on packaging line start", ["Corrected motor data parameters and increased ramp-up time", "Replaced damaged motor cable"]),
        ("F2", "F2 overvoltage on deceleration", ["Increased ramp-down time", "Fitted a dynamic braking module"]),
        ("F3", "F3 undervoltage at random", ["Tightened loose supply terminal"]),
        ("F4", "F4 converter overtemperature", ["Replaced the converter fan", "Cleaned dust from the vents"]),
        ("F5", "F5 converter I2t under heavy cycle", ["Reduced duty cycle and lowered starting boost"]),
        ("F11", "F11 motor overtemperature on slow speed duty", ["Added forced cooling to the motor"]),
        ("F72", "F72 communication timeout from the PLC", ["Reseated the RS485 connector and fitted the termination resistor"]),
    ],
    "Monoblock pump": [
        ("", "Pump runs but delivers no water", ["Primed the casing and replaced a leaking foot valve", "Corrected motor rotation by swapping two phases"]),
        ("", "Low discharge pressure", ["Cleared debris from the impeller", "Replaced worn impeller and wear ring"]),
        ("", "Heavy vibration and noise", ["Re-levelled the base and tightened foundation bolts", "Replaced worn bearings"]),
        ("", "Mechanical seal leaking", ["Replaced the mechanical seal and flushed grit from the line"]),
        ("", "Motor trips on overload after a few minutes", ["Replaced a swollen run capacitor", "Freed a rubbing impeller"]),
        ("", "Humming but not starting", ["Replaced the starting capacitor", "Freed a seized shaft after a long shutdown"]),
    ],
}
PLACES = ["Line 1", "Line 2", "Utility room", "Boiler house", "Packing bay", "ETP", "Cooling tower", "Warehouse"]
NAMES = ["R. Kumar", "S. Iyer", "A. Sheikh", "P. Reddy", "J. Thomas", "M. Verma"]


def synthetic_logs(machines: dict[str, int], count: int = 200) -> list[LogEntry]:
    rng = random.Random(7)  # same data on every install
    entries = []
    models = [m for m in FAULTS if m in machines]
    for i in range(count):
        model = models[i % len(models)]
        code, symptom, actions = rng.choice(FAULTS[model])
        action = rng.choice(actions)
        entries.append(LogEntry(
            machine_id=machines[model], fault_code=code,
            symptom=f"{symptom} ({rng.choice(PLACES)}, unit {rng.randint(1, 12)}).",
            action=f"{action}. Ran {rng.choice([15, 30, 45, 60])} minutes without a repeat.",
            technician=rng.choice(NAMES), synthetic=True,
            status="approved" if rng.random() < 0.85 else "pending",
            created_at=now() - timedelta(days=rng.randint(1, 540))))
    return entries


def main() -> None:
    from .search import Retriever
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    init_db()
    retriever = Retriever()
    manual_dir = get_settings().data_dir / "manuals"
    with session() as db:
        seed_basics(db)
        machines = {m.model: m.id for m in db.scalars(select(Machine))}
        if not db.scalar(select(func.count(LogEntry.id))):
            entries = synthetic_logs(machines)
            db.add_all(entries)
            db.commit()
            retriever.index_logs(entries)
            log.info("Added %d synthetic maintenance log entries", len(entries))
        queued = []
        for brand, model, _category, _aliases, filename in MACHINES:
            source = manual_dir / filename
            if not source.exists() or model not in machines:
                log.info("No sample manual for %s %s (put one at %s or upload it in the app)", brand, model, source)
                continue
            path, digest = services.store_pdf(source.read_bytes())
            manual = db.scalar(select(Manual).where(Manual.machine_id == machines[model], Manual.sha256 == digest))
            if manual and manual.status == "ready":
                log.info("%s %s already loaded", brand, model)
                continue
            if manual is None:
                manual = Manual(machine_id=machines[model], title=f"{brand} {model} manual", path=str(path),
                                sha256=digest)
                db.add(manual)
                db.commit()
            queued.append(manual.id)
    for manual_id in queued:
        log.info("Processing manual %d (large manuals take several minutes)...", manual_id)
        services.process_manual(manual_id, retriever)
        with session() as db:
            manual = db.get(Manual, manual_id)
            log.info("  %s: %s %s", manual.title, manual.status, manual.error)
    retriever.client.close()


if __name__ == "__main__":
    sys.exit(main())
