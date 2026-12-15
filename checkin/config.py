"""Loads and checks patient.json, the one file you edit to set the agent up for a new person."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

# Symptoms that should never wait for the end-of-call summary. The agent sends an
# urgent alert to the family as soon as it hears any of these.
DEFAULT_RED_FLAGS = [
    "chest pain or pressure (seene mein dard, bhaari pan)",
    "trouble breathing (saans phoolna, saans nahi aa rahi)",
    "a fall, especially with injury or not able to get up (gir gaye)",
    "fainting, blacking out, or very dizzy (chakkar, behoshi, aankhon ke aage andhera)",
    "sudden weakness or numbness on one side, face drooping, or slurred speech",
    "confusion, not knowing where they are",
    "very high or very low sugar symptoms (sweating, shaking, extreme thirst)",
    "took a double dose or the wrong medicine by mistake",
    "vomiting blood or black stool",
    "saying they feel like giving up or harming themselves",
]


@dataclass
class Medicine:
    name: str
    purpose: str
    looks_like: str
    when: str
    due_by_hour: int  # 24h clock: by this hour the dose should have been taken


@dataclass
class PatientConfig:
    agent_name: str
    timezone: str
    patient_name: str
    address_as: str
    notes_for_agent: str
    family_names: str
    emergency_number: str
    language_code: str
    reply_style: str
    medicines: list[Medicine]
    tts_speaker: str
    tts_pace: float
    stt_mode: str
    turn_mode: str  # "smart" (model decides when you've finished) or "timeout"
    pause_secs: float  # only used when turn_mode == "timeout"
    silence_reprompt_secs: float
    red_flags: list[str] = field(default_factory=list)

    @property
    def medicine_names(self) -> list[str]:
        return [m.name for m in self.medicines]


class ConfigError(ValueError):
    pass


def load_config(path: str | Path) -> PatientConfig:
    path = Path(path)
    if not path.exists():
        raise ConfigError(
            f"{path} not found. Copy patient.example.json to patient.json and fill it in."
        )
    raw = json.loads(path.read_text(encoding="utf-8"))

    def need(obj: dict, key: str, where: str):
        if key not in obj or obj[key] in ("", None):
            raise ConfigError(f"{path}: missing '{key}' in {where}")
        return obj[key]

    patient = need(raw, "patient", "top level")
    family = need(raw, "family", "top level")
    language = need(raw, "language", "top level")
    meds_raw = need(raw, "medicines", "top level")
    if not isinstance(meds_raw, list) or not meds_raw:
        raise ConfigError(f"{path}: 'medicines' must be a non-empty list")

    medicines = []
    for i, m in enumerate(meds_raw):
        where = f"medicines[{i}]"
        hour = int(need(m, "due_by_hour", where))
        if not 0 <= hour <= 23:
            raise ConfigError(f"{path}: {where}.due_by_hour must be 0-23, got {hour}")
        medicines.append(
            Medicine(
                name=need(m, "name", where),
                purpose=m.get("purpose", ""),
                looks_like=m.get("looks_like", ""),
                when=need(m, "when", where),
                due_by_hour=hour,
            )
        )

    voice = raw.get("voice", {})
    stt = raw.get("speech_to_text", {})
    turns = raw.get("turn_taking", {})

    turn_mode = turns.get("mode", "smart")
    if turn_mode not in ("smart", "timeout"):
        raise ConfigError(f"{path}: turn_taking.mode must be 'smart' or 'timeout'")

    return PatientConfig(
        agent_name=raw.get("agent_name", "Saathi"),
        timezone=raw.get("timezone", "Asia/Kolkata"),
        patient_name=need(patient, "name", "patient"),
        address_as=patient.get("address_as") or patient["name"],
        notes_for_agent=patient.get("notes_for_agent", ""),
        family_names=need(family, "names", "family"),
        emergency_number=family.get("emergency_number", "112"),
        language_code=need(language, "code", "language"),
        reply_style=need(language, "reply_style", "language"),
        medicines=medicines,
        tts_speaker=voice.get("speaker", "priya"),
        tts_pace=float(voice.get("pace", 0.85)),
        stt_mode=stt.get("mode", "codemix"),
        turn_mode=turn_mode,
        pause_secs=float(turns.get("pause_secs", 1.6)),
        silence_reprompt_secs=float(turns.get("silence_reprompt_secs", 12)),
        red_flags=DEFAULT_RED_FLAGS + list(raw.get("extra_red_flags", [])),
    )
