"""Offline tests: no API keys, no network. Run with `pytest -q`."""

import csv
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

ROOT_EXAMPLE = __import__("pathlib").Path(__file__).resolve().parent.parent / "patient.example.json"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CHECKIN_DATA_DIR", str(tmp_path / "data"))
    for k in ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GOOGLE_SHEET_ID"]:
        monkeypatch.delenv(k, raising=False)
    import importlib

    import checkin.storage as storage

    importlib.reload(storage)
    import checkin.tools as tools

    importlib.reload(tools)

    sent = []

    async def fake_send(text):
        sent.append(text)
        return True

    monkeypatch.setattr(tools.notify, "send_family_message", fake_send)
    from checkin.config import load_config

    cfg = load_config(ROOT_EXAMPLE)
    return tools, storage, cfg, sent, tmp_path / "data"


def read_rows(data_dir):
    with open(data_dir / "checkins.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------- config ----------


def test_example_config_loads():
    from checkin.config import load_config

    cfg = load_config(ROOT_EXAMPLE)
    assert cfg.medicine_names == ["Telma 40", "Glycomet 500", "Shelcal"]
    assert cfg.turn_mode == "smart"


def test_bad_config_is_explained(tmp_path):
    from checkin.config import ConfigError, load_config

    raw = json.loads(ROOT_EXAMPLE.read_text())
    raw["medicines"][0]["due_by_hour"] = 30
    p = tmp_path / "p.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(ConfigError, match="due_by_hour"):
        load_config(p)


# ---------- prompt ----------


def test_prompt_marks_doses_due_by_time():
    from checkin.config import load_config
    from checkin.prompt import build_system_prompt

    cfg = load_config(ROOT_EXAMPLE)
    morning = datetime(2026, 12, 15, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    p = build_system_prompt(cfg, morning)
    assert "Telma 40 (for BP, small white round tablet)" in p
    assert "Telma 40" in p and "Status right now: DUE by now" in p
    # Shelcal is a night medicine: not due at 11am
    shelcal_line = [l for l in p.splitlines() if l.startswith("- Shelcal")][0]
    assert "NOT due yet" in shelcal_line


# ---------- tools ----------


async def test_save_checkin_writes_row_and_notifies(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    s.add_line("user", "हाँ BP वाली गोली ले ली")
    result = await s.save_checkin(
        medicines=[
            {"name": "Telma 40", "status": "taken"},
            {"name": "glycomet", "status": "not_taken", "note": "forgot after lunch"},
            {"name": "Shelcal", "status": "not_due_yet"},
        ],
        feeling="tired",
        symptoms="none",
        message_for_family="Telma is almost finished",
        summary="Took BP tablet, missed sugar tablet.",
    )
    assert result == {"saved": True, "family_notified": True}
    row = read_rows(data)[0]
    assert row["taken"] == "Telma 40"
    assert row["missed"] == "Glycomet 500 (forgot after lunch)"  # fuzzy-matched name
    assert row["not_due_yet"] == "Shelcal"
    assert (data / row["transcript_file"]).exists()
    assert sent[0].startswith("⚠️")  # missed dose -> needs attention
    assert "MISSED: Glycomet 500" in sent[0]
    assert "Telma is almost finished" in sent[0]


async def test_undiscussed_medicine_is_never_reported_as_fine(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    await s.save_checkin(
        medicines=[{"name": "Telma 40", "status": "taken"}],
        feeling="ok",
        summary="",
        status="partial",
    )
    row = read_rows(data)[0]
    assert "Glycomet 500 (not discussed)" in row["unsure"]
    assert "Shelcal (not discussed)" in row["unsure"]
    assert "incomplete" in sent[0]


async def test_all_good_gets_green_tick(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    await s.save_checkin(
        medicines=[{"name": m, "status": "taken"} for m in cfg.medicine_names],
        feeling="fine",
        symptoms="none",
        summary="All good.",
    )
    assert sent[0].startswith("✅")


async def test_urgent_alert_goes_out_immediately(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    r = await s.send_urgent_alert("Chest pain since morning", "seene mein dard hai")
    assert r["alert_sent"] is True
    assert sent[0].startswith("🚨 URGENT")
    assert "seene mein dard hai" in sent[0]
    # and the later summary is marked urgent too
    await s.save_checkin(
        medicines=[{"name": m, "status": "taken"} for m in cfg.medicine_names],
        feeling="chest pain",
        summary="",
    )
    assert sent[1].startswith("🚨")


async def test_failed_alert_tells_agent_to_escalate(env, monkeypatch):
    tools, storage, cfg, sent, data = env

    async def failing(text):
        return False

    monkeypatch.setattr(tools.notify, "send_family_message", failing)
    s = tools.CheckinSession(cfg)
    r = await s.send_urgent_alert("Fell in bathroom")
    assert r["alert_sent"] is False
    assert "112" in r["instruction"]


async def test_hangup_mid_call_is_recorded(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    s.add_line("user", "हेलो?")
    await s.record_unfinished_call()
    row = read_rows(data)[0]
    assert row["status"] == "incomplete"
    assert "did not finish" in sent[0]
    # second call (e.g. disconnect after end_call) is a no-op
    await s.record_unfinished_call()
    assert len(read_rows(data)) == 1


async def test_silent_hangup_does_not_alert_family(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    await s.record_unfinished_call()
    assert read_rows(data)[0]["status"] == "no_response"
    assert sent == []


async def test_service_failure_is_recorded_and_family_told(env):
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    s.add_error("Failed to connect to Sarvam")
    await s.record_unfinished_call()
    row = read_rows(data)[0]
    assert row["status"] == "failed"
    assert "technical problem" in sent[0]


async def test_end_call_refuses_before_save(env):
    pytest.importorskip("pipecat")
    tools, storage, cfg, sent, data = env
    s = tools.CheckinSession(cfg)
    end_call = [t for t in tools.build_tool_schemas(s) if t.name == "end_call"][0]

    got = {}

    class P:
        arguments = {}

        async def result_callback(self, r):
            got.update(r)

    await end_call.handler(P())
    assert got["ended"] is False
