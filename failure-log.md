# Failure log

Write entries **while** testing, not afterwards. Every call's transcript is in
`data/transcripts/` and every row in `data/checkins.csv`. Quote from them.

Format: **what happened → why → what I did → did it work**

---

## Found while building (before any real user)

### 1. A call that died from a service error left no record at all
- **What happened:** In a simulated call where the speech and LLM services couldn't connect, the
  pipeline shut itself down. The "call disconnected" handler never ran, so nothing was written
  and the family would never know the check-in didn't happen.
- **Why:** I only recorded unfinished calls on browser disconnect. A pipeline that ends on its own
  (e.g. Sarvam credits run out mid-call) never fires that event.
- **Fix:** record the call in a `finally` after the pipeline ends, whatever ended it, and log
  pipeline errors into the transcript. Status `failed` → family gets a "check-in didn't finish"
  message. Covered by `test_service_failure_is_recorded_and_family_told`.

### 2. "Not discussed" medicines could have looked fine
- **Risk:** If the LLM forgot to include a medicine in `save_checkin`, the family summary just
  wouldn't mention it, which reads as "nothing wrong".
- **Fix:** any configured medicine missing from the tool call is added as "unsure (not discussed)".

---

## Real tests

### Test 1: Local voice test (2026-12-15, ~2m 51s, `complete`)
- Recording / transcript: `data/transcripts/2026-12-15_22-19-38.txt` (row 1 in `data/checkins.csv`)
- What happened:
  - **Initial startup latency + premature silence reprompt:** Call connected at `22:19:42`, first greeting played at `22:19:57` (~15s). `silence #1` triggered at `22:20:09` (12s after greeting), causing the user's `"ठीक है।"` at `22:20:14` to interrupt the reprompt, followed by a ~25s pause before the agent resumed at `22:20:39`.
  - **Hindi STT homophones (`saaras` codemix):** `"भूल गई"` (forgot) was transcribed as `"बोल गई"` (`"वो दोपहर वाली बोल गई"`), and `"नयी मँगा देना"` (order new ones) was transcribed as `"नहीं मंगा देना"`. The LLM still inferred the right meaning from context (`"BP medicine is running low, please order more."`).
  - **Twice-daily dose collapsed into `taken`:** User clearly said they missed the afternoon sugar tablet (`Glycomet 500`) and only took the dinner one (`"हाँ, dinner के बाद ली"`). Because `patient.json` has a single entry for `Glycomet 500` (`"after lunch and after dinner"`), `save_checkin` logged `Telma 40`, `Glycomet 500 (took it after dinner)`, and `Shelcal` all under `taken`, losing the missed afternoon dose.
- What I kept / noted to change:
  - Split multi-dose medicines (e.g. `Glycomet 500 (lunch)` and `Glycomet 500 (dinner)`) into separate entries in `patient.json` so a missed afternoon dose isn't hidden under `taken`.

### Test 2: Urgent alert + Telegram + silence wrap-up (2026-12-15, ~2m 37s, `partial`)
- Recording / transcript: `data/transcripts/2026-12-15_22-43-03.txt` (row 2 in `data/checkins.csv`)
- What happened:
  - **Red-flag detection worked mid-call:** Reporting fast heartbeat and breathlessness immediately triggered `send_urgent_alert` at `22:44:26` (`"Sunita reports heart beating very fast and unable to breathe or catch breath"`), and the agent calmly instructed the user to wait for Rohit and call `112` or a neighbor.
  - **Silence fallback worked:** When the user stopped responding (`silence #1` → `silence #2` → `silence #3`), the pipeline automatically saved a `partial` check-in at `22:45:40` instead of losing the record.
  - **Missing `USER:` lines in transcript & Hindi tool arguments:** None of the `USER:` turns were written to `2026-12-15_22-43-03.txt` even though the LLM clearly heard and responded to the user (including logging `"BP की गोली खत्म हो गई है, refill चाहिए।"`). Also, Sarvam's LLM wrote the `save_checkin` CSV fields (`feeling`, `symptoms`, `summary`) in Hindi instead of English, and turn latency remained ~18–20s on the first turn and post-alert turn.

### Test 3: Walkthrough demo call (2026-12-16, ~1m 15s, `partial`)
- Recording / transcript: `data/transcripts/2026-12-16_03-07-57.txt` (row 3 in `data/checkins.csv`)
- What happened:
  - **Time-of-day gating worked:** Because the call ran at `03:08 AM` (before `due_by_hour` 10, 14, and 21), Saathi skipped asking about medicines (`"अभी आपकी कोई भी medicine due नहीं है"`) and marked all three `not_due_yet`.
  - **Refill + immediate urgent alert worked:** After capturing `"हाँ। मेरे BP की medicine खत्म हो गई है।"`, the user reported `"मुझे बहुत तेज."` (`03:09:06`) followed by `"heart attack types आ रहा है।"` (`03:09:08`). `URGENT ALERT` fired 1 second later at `03:09:09`, and `save_checkin status=partial` saved at `03:09:13`.
  - **Mid-sentence turn split:** A ~2s pause after `"मुझे बहुत तेज."` split one sentence into two user turns (`03:09:06` and `03:09:08`), though the LLM still combined both turns accurately.

---

## Checklist of things to watch for in real calls
- [x] Cut off mid-sentence during a thinking pause (observed split `"मुझे बहुत तेज."` / `"heart attack types आ रहा है।"` in Test 3)
- [x] Medicine names / Hindi words misheard (→ e.g. `"भूल गई"` → `"बोल गई"`, `"नयी मँगा देना"` → `"नहीं मंगा देना"` in Test 1)
- [ ] "Haan" recorded as taken when it meant "I'm listening"
- [ ] Agent heard its own voice through the speaker and interrupted itself (→ headphones)
- [ ] TV / kitchen noise triggered turns
- [ ] Speaking too fast / voice hard to understand (→ `voice.pace`, `voice.speaker`)
- [ ] Went off topic and never came back
- [ ] Gave anything that sounds like medical advice
- [ ] Said "I've told Rohit" when Telegram actually failed
- [x] Latency: long gaps before it answers (observed ~15–25s on initial greeting / post-alert turns in Tests 1 & 2)
