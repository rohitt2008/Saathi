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

### Test 1: _(who, date, how long the call was)_
- Recording / transcript: `data/transcripts/...`
- What went wrong:
  - ...
- What they said or did:
  - ...
- What I changed:
  - ...

### Test 2: _(after fixes)_
- ...

---

## Checklist of things to watch for in real calls
- [ ] Cut off mid-sentence during a thinking pause (→ `turn_taking`)
- [ ] Medicine names misheard (→ check transcript; `looks_like`; STT `mode`)
- [ ] "Haan" recorded as taken when it meant "I'm listening"
- [ ] Agent heard its own voice through the speaker and interrupted itself (→ headphones)
- [ ] TV / kitchen noise triggered turns
- [ ] Speaking too fast / voice hard to understand (→ `voice.pace`, `voice.speaker`)
- [ ] Went off topic and never came back
- [ ] Gave anything that sounds like medical advice
- [ ] Said "I've told Rohit" when Telegram actually failed
- [ ] Latency: long gaps before it answers (note roughly how long)
