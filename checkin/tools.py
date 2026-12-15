"""The three things the agent can *do*, plus the per-call state they share.

- save_checkin:       record the check-in (CSV / Sheet) and send the family a summary
- send_urgent_alert:  message the family immediately when a red-flag symptom comes up
- end_call:           say goodbye and hang up

The logic lives in plain methods on CheckinSession (easy to unit test). The
FunctionSchema objects at the bottom describe those tools to the LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from loguru import logger

from checkin import notify, storage
from checkin.config import PatientConfig

MED_STATUSES = ["taken", "not_taken", "unsure", "not_due_yet"]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


@dataclass
class CheckinSession:
    """Everything that happens during one call."""

    config: PatientConfig
    started_at: datetime = field(default_factory=datetime.now)
    transcript: list[str] = field(default_factory=list)
    urgent_alerts: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    saved: bool = False
    user_spoke: bool = False

    def __post_init__(self):
        self.tz = ZoneInfo(self.config.timezone)
        self.started_at = datetime.now(self.tz)
        self.stamp = self.started_at.strftime("%Y-%m-%d_%H-%M-%S")

    # ---------- transcript ----------

    def add_line(self, speaker: str, text: str | None):
        if not text or not text.strip():
            return
        if speaker == "user":
            self.user_spoke = True
        t = datetime.now(self.tz).strftime("%H:%M:%S")
        self.transcript.append(f"[{t}] {speaker.upper()}: {text.strip()}")

    def add_event(self, text: str):
        t = datetime.now(self.tz).strftime("%H:%M:%S")
        self.transcript.append(f"[{t}] -- {text}")

    def add_error(self, text: str):
        self.errors.append(text)
        self.add_event(f"ERROR: {text}")

    # ---------- medicine name matching ----------

    def match_medicine(self, spoken_name: str) -> str | None:
        """Map whatever name the LLM used back to the configured medicine name."""
        n = _norm(spoken_name)
        if not n:
            return None
        for m in self.config.medicines:
            if _norm(m.name) == n:
                return m.name
        for m in self.config.medicines:
            cn = _norm(m.name)
            if cn in n or n in cn or (m.purpose and _norm(m.purpose) == n):
                return m.name
        return None

    # ---------- tool logic ----------

    async def save_checkin(
        self,
        medicines: list[dict],
        feeling: str,
        symptoms: str = "none",
        message_for_family: str = "",
        summary: str = "",
        status: str = "complete",
    ) -> dict:
        buckets: dict[str, list[str]] = {s: [] for s in MED_STATUSES}
        seen = set()
        for item in medicines or []:
            raw_name = str(item.get("name", "")).strip()
            name = self.match_medicine(raw_name) or f"{raw_name} (not in list)"
            st = item.get("status", "unsure")
            if st not in MED_STATUSES:
                st = "unsure"
            note = str(item.get("note", "")).strip()
            buckets[st].append(f"{name} ({note})" if note else name)
            seen.add(name)

        # Anything the agent never asked about is "unsure", never silently "fine".
        for m in self.config.medicines:
            if m.name not in seen:
                buckets["unsure"].append(f"{m.name} (not discussed)")

        self.add_event(f"save_checkin status={status} buckets={buckets}")
        transcript_file = storage.save_transcript(self.stamp, self.transcript)

        row = {
            "timestamp": self.started_at.isoformat(timespec="seconds"),
            "patient": self.config.patient_name,
            "status": status,
            "taken": "; ".join(buckets["taken"]),
            "missed": "; ".join(buckets["not_taken"]),
            "unsure": "; ".join(buckets["unsure"]),
            "not_due_yet": "; ".join(buckets["not_due_yet"]),
            "feeling": feeling,
            "symptoms": symptoms,
            "urgent_alerts": " | ".join(self.urgent_alerts),
            "message_for_family": message_for_family,
            "summary": summary,
            "transcript_file": transcript_file,
        }
        where = await storage.save_row(row)
        notified = await notify.send_family_message(self.family_summary(row, buckets))
        self.saved = True
        logger.info(f"Check-in saved: {where}, family notified: {notified}")
        return {"saved": bool(where["csv"] or where["sheet"]), "family_notified": notified}

    def family_summary(self, row: dict, buckets: dict[str, list[str]]) -> str:
        needs_attention = bool(
            buckets["not_taken"]
            or buckets["unsure"]
            or (row["symptoms"] and row["symptoms"].strip().lower() not in ("none", "no", "-"))
        )
        icon = "🚨" if self.urgent_alerts else ("⚠️" if needs_attention else "✅")
        when = self.started_at.strftime("%d %b, %I:%M %p")
        lines = [f"{icon} {self.config.address_as}'s check-in — {when}"]
        if row["status"] != "complete":
            lines.append("(Call ended early — this check-in is incomplete.)")
        for label, key in [
            ("Taken", "taken"),
            ("MISSED", "not_taken"),
            ("Not sure", "unsure"),
            ("Not due yet", "not_due_yet"),
        ]:
            if buckets[key]:
                lines.append(f"{label}: {', '.join(buckets[key])}")
        lines.append(f"Feeling: {row['feeling'] or '-'}")
        lines.append(f"Symptoms: {row['symptoms'] or 'none'}")
        if self.urgent_alerts:
            lines.append(f"Urgent alerts during call: {' | '.join(self.urgent_alerts)}")
        if row["message_for_family"]:
            lines.append(f"They asked to tell you: {row['message_for_family']}")
        if row["summary"]:
            lines.append(f"\n{row['summary']}")
        return "\n".join(lines)

    async def send_urgent_alert(self, reason: str, their_words: str = "") -> dict:
        self.urgent_alerts.append(reason)
        self.add_event(f"URGENT ALERT: {reason}")
        text = (
            f"🚨 URGENT — {self.config.address_as} ({self.config.patient_name}) "
            f"during today's check-in: {reason}"
        )
        if their_words:
            text += f'\nThey said: "{their_words}"'
        text += "\nPlease call them now."
        sent = await notify.send_family_message(text)
        return {
            "alert_sent": sent,
            "instruction": (
                "Tell them calmly that the family has been informed and will call."
                if sent
                else "The alert could NOT be delivered. Ask them to call family or "
                f"{self.config.emergency_number} themselves right now."
            ),
        }

    async def record_unfinished_call(self) -> None:
        """Called when the call ends without save_checkin having run."""
        if self.saved:
            return
        self.add_event("call ended before the check-in was saved")
        transcript_file = storage.save_transcript(self.stamp, self.transcript)
        if self.errors:
            status = "failed"
            summary = f"Technical problem ended the call: {self.errors[0][:200]}"
        elif self.user_spoke:
            status = "incomplete"
            summary = "Call ended before the check-in was finished."
        else:
            status = "no_response"
            summary = "Nobody spoke on the call."
        row = {
            "timestamp": self.started_at.isoformat(timespec="seconds"),
            "patient": self.config.patient_name,
            "status": status,
            "unsure": "; ".join(self.config.medicine_names),
            "urgent_alerts": " | ".join(self.urgent_alerts),
            "summary": summary,
            "transcript_file": transcript_file,
        }
        await storage.save_row(row)
        # Tell the family when a real conversation started or the system broke.
        # Silent hang-ups with no errors are usually you testing, or a mis-tap.
        if status in ("failed", "incomplete"):
            why = "a technical problem" if status == "failed" else "the call ending early"
            await notify.send_family_message(
                f"⚠️ {self.config.address_as}'s check-in did not finish "
                f"({self.started_at.strftime('%I:%M %p')}) because of {why}. "
                "Medicines were not confirmed — you may want to call."
            )
        self.saved = True


# ---------- tool descriptions for the LLM ----------


def build_tool_schemas(session: CheckinSession):
    """Return FunctionSchema objects wired to this call's session."""
    # Imported here so the logic above can be unit tested without pipecat installed.
    from pipecat.adapters.llm.schemas.direct_function import tool_options
    from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
    from pipecat.frames.frames import EndWorkerFrame
    from pipecat.services.llm_service import FunctionCallParams

    med_names = session.config.medicine_names

    # cancel_on_interruption=False: if she starts talking while we're saving or
    # alerting, the save/alert must still finish.
    @tool_options(cancel_on_interruption=False, timeout_secs=30)
    async def save_checkin_handler(params: FunctionCallParams):
        a = dict(params.arguments)
        result = await session.save_checkin(
            medicines=a.get("medicines", []),
            feeling=a.get("feeling", ""),
            symptoms=a.get("symptoms", "none"),
            message_for_family=a.get("message_for_family", ""),
            summary=a.get("summary", ""),
            status=a.get("status", "complete"),
        )
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False, timeout_secs=30)
    async def urgent_handler(params: FunctionCallParams):
        a = dict(params.arguments)
        result = await session.send_urgent_alert(a.get("reason", ""), a.get("their_words", ""))
        await params.result_callback(result)

    @tool_options(cancel_on_interruption=False)
    async def end_call_handler(params: FunctionCallParams):
        if not session.saved:
            await params.result_callback(
                {
                    "ended": False,
                    "error": "Call save_checkin first (use status 'partial' if they want to stop early).",
                }
            )
            return
        session.add_event("end_call")
        await params.result_callback({"ended": True})
        # Flushes the goodbye audio, then shuts the pipeline down.
        await params.llm.push_frame(EndWorkerFrame())

    save_checkin = FunctionSchema(
        name="save_checkin",
        description=(
            "Save today's check-in and send the family a summary. Call this ONCE, only after "
            "you have read the summary back and they confirmed it (or corrected it). Write all "
            "text fields in short, plain English for the family."
        ),
        properties={
            "medicines": {
                "type": "array",
                "description": f"One entry per medicine. Configured medicines: {', '.join(med_names)}.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": med_names},
                        "status": {"type": "string", "enum": MED_STATUSES},
                        "note": {
                            "type": "string",
                            "description": "Optional, e.g. 'took it late at 11am', 'tablets finished'.",
                        },
                    },
                    "required": ["name", "status"],
                },
            },
            "feeling": {"type": "string", "description": "How they said they feel, in a few words."},
            "symptoms": {"type": "string", "description": "Any symptoms mentioned, or 'none'."},
            "message_for_family": {
                "type": "string",
                "description": "Anything they asked you to pass on (refill needed, call me, etc.). Empty if none.",
            },
            "summary": {"type": "string", "description": "One or two sentence summary for the family."},
            "status": {
                "type": "string",
                "enum": ["complete", "partial"],
                "description": "'partial' if they ended the call before all medicines were covered.",
            },
        },
        required=["medicines", "feeling", "symptoms", "summary", "status"],
        handler=save_checkin_handler,
    )

    send_urgent_alert = FunctionSchema(
        name="send_urgent_alert",
        description=(
            "Immediately message the family about a red-flag symptom or a medicine mistake. "
            "Call it the moment you hear one; do not wait for the end of the call."
        ),
        properties={
            "reason": {"type": "string", "description": "What happened, in plain English."},
            "their_words": {"type": "string", "description": "What they actually said, as heard."},
        },
        required=["reason"],
        handler=urgent_handler,
    )

    end_call = FunctionSchema(
        name="end_call",
        description=(
            "Hang up. Only after save_checkin has succeeded. Say your short goodbye in the same turn; "
            "it is played before the call ends."
        ),
        properties={},
        required=[],
        handler=end_call_handler,
    )

    return [save_checkin, send_urgent_alert, end_call]
