# Saathi — a daily medicine check-in you can talk to

A voice agent that does a short, daily medicine check-in with an elderly parent in
their own language (Hindi/Hinglish by default). It asks about each medicine that is due,
how they feel, and whether they want to tell the family anything. Then it **logs the
check-in and sends the family a summary on Telegram**. If it hears a red-flag symptom
(chest pain, a fall, breathlessness…) it **alerts the family immediately**, mid-call.

**Why voice:** the person it's for won't open an app, type, or read small text. But they
will happily talk for two minutes, in Hindi, to someone who's patient with them.

---

## How it works

```
Browser (mic + speaker)
   │  WebRTC
   ▼
bot.py ── Pipecat pipeline, one per call
   mic → Sarvam STT (saaras) → LLM (Gemini, or Sarvam) → Sarvam TTS (bulbul) → speaker
                                  │
                                  ├─ save_checkin       → data/checkins.csv (+ Google Sheet) + Telegram summary
                                  ├─ send_urgent_alert  → Telegram, immediately
                                  └─ end_call           → hang up (refused until the check-in is saved)
```

| File | What it does |
|---|---|
| `bot.py` | Builds the pipeline: STT, LLM, TTS, turn-taking, silence handling, call start/end. |
| `checkin/prompt.py` | Builds the system prompt from `patient.json` + the current time (so it knows which doses are due). |
| `checkin/tools.py` | The three tools and the per-call state (`CheckinSession`). All the "what happens at the end" logic. |
| `checkin/config.py` | Loads and validates `patient.json`. Default red-flag list lives here. |
| `checkin/storage.py` | CSV (always) + Google Sheet (optional) + per-call transcripts. |
| `checkin/notify.py` | Telegram messages to the family. |
| `patient.example.json` | Everything specific to one person: name, language, medicines, voice, turn-taking. |
| `tests/` | Offline tests for the tool logic, prompt and config (no keys needed). |

### Things it does that a basic demo wouldn't
- **Asks by what the pill looks like**, not just the brand name ("the small white BP tablet after breakfast").
- **Only asks about doses that are due by now.** A night tablet isn't asked about at 10am.
- **Reads the summary back** before saving, so a misheard "haan" gets caught by the person, not the family.
- **A medicine that never came up is logged as "not discussed"**, never silently as fine.
- **No medical advice.** Missed a dose? It doesn't say "take two". Medical questions go to the family.
- **If the urgent alert fails to send**, the tool tells the agent, and the agent asks the person to call family or 112 themselves.
- **If the call ends early or a service fails mid-call** (out of credits, network drop), the call is still logged and the family is told the check-in didn't finish.
- **Silence handling:** if they go quiet, it re-asks gently twice, then saves what it has and ends.
- **Every call's transcript** is saved to `data/transcripts/`. That's your failure log material.

---

## Setup (about 15 minutes)

Needs Python 3.11–3.14.

```bash
git clone https://github.com/rohitt2008/Voice_agent.git
cd Voice_agent
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then fill in the keys (below)
cp patient.example.json patient.json   # then put in the real person's details
```

**Keys** (all have free tiers/credits):
1. **Sarvam**: https://dashboard.sarvam.ai → API key → `SARVAM_API_KEY`
2. **Gemini**: https://aistudio.google.com/apikey → `GOOGLE_API_KEY`
   (Optional: leave it empty to use Sarvam's own LLM, so you only need one key.)
3. **Telegram**:
   - Message **@BotFather** → `/newbot` → copy the token into `TELEGRAM_BOT_TOKEN`
   - Add the bot to your family group, send any message in the group
   - `python scripts/get_telegram_chat_id.py` → copy the ID into `TELEGRAM_CHAT_ID`
   - `python scripts/get_telegram_chat_id.py --test` → you should get a message

Without Telegram the app still runs; messages are printed in the terminal instead.

**Optional: Google Sheet.** Create a service account in Google Cloud, download its JSON
key, share your Sheet with the service account's email (Editor), and set
`GOOGLE_SHEET_ID` (the long ID in the Sheet URL) and `GOOGLE_SERVICE_ACCOUNT_FILE`.

## Run

```bash
python bot.py
```
Open **http://localhost:7860**, click **Connect**, allow the microphone, and start talking.

**Check the tests pass** (no keys needed): `pytest -q`

### Letting your parent use it
- **Easiest:** they sit at your laptop. Use headphones or a quiet room so the agent doesn't hear itself.
- **On their phone:** phone browsers only allow the mic on `https://` pages, so
  `http://<laptop-ip>:7860` won't work from a phone browser. Options:
  `python bot.py --host 0.0.0.0` prints a QR code for the Pipecat Playground mobile app,
  or put the laptop behind an HTTPS tunnel (e.g. `ngrok http 7860`). Phone access is untested;
  try it before the real session.

---

## Tuning for your tester (`patient.json`)

| Setting | What to change it for |
|---|---|
| `language.code` | e.g. `hi-IN`, `ta-IN`, `te-IN`, `bn-IN`, `mr-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN`, `or-IN`, `en-IN`. Speech recognition supports more languages than the voice does, so check Sarvam's TTS supports yours. |
| `language.reply_style` | How the agent should talk: script, formality, how much English. |
| `speech_to_text.mode` | `codemix` (Hindi + English words in one sentence) or `transcribe`. **Test both on a real voice clip from your tester.** |
| `voice.speaker` / `voice.pace` | Sarvam bulbul:v3 voices (e.g. `priya`, `ritu`, `neha`, `kavya`, `shubh`, `rahul`). Pace below 1.0 = slower. |
| `turn_taking.mode` | `smart` (default) lets a model decide when they've finished. If it keeps cutting them off, try `timeout` and raise `pause_secs`. |
| `turn_taking.silence_reprompt_secs` | How long to wait in silence before re-asking. |
| `medicines[].looks_like` | How *they* describe the pill. This matters more than the brand name. |
| `medicines[].due_by_hour` | 24h hour by which that dose should have been taken. |
| `extra_red_flags` | Anything specific to them (e.g. "swelling in feet" for a heart patient). |

---

## What I chose not to build (yet)
- **Calling them automatically every day.** It runs when someone opens the page. Scheduled
  outbound phone calls (Exotel/Twilio) is the obvious next step.
- **Real phone calls.** Browser-only, as the task allows.
- **More than one patient, login, a dashboard.** One `patient.json`, one family group.
- **Any medical judgement.** It records and escalates; it never advises.
- **WhatsApp.** The WhatsApp Business API takes days to get approved; Telegram takes 5 minutes.

## Known weak spots (test these first)
See `failure-log.md`. The biggest risks are mishearing medicine names, cutting off slow
speakers, and an ambiguous "haan".
