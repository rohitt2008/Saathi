# Submission note — Saathi (Option 1: voice agent)



**Demo video:** https://drive.google.com/file/d/10IA-Std4urw7IMn8tsFycMUYijwqqDrL/view?usp=sharing · **Code:** https://github.com/rohitt2008/Voice_agent

## Who it's for and why
My mother takes 4 medicines a day. I call to ask whether she took them, and the answer is usually
"haan haan". Nobody writes it down, and missed doses only come up weeks later. She won't use an app
or type, but will talk in Hindi for two minutes. Saathi does that check-in by voice, then puts the
answer where the family will see it (a Telegram group + a CSV/Sheet log), and raises an alarm
immediately if she mentions something serious.

Who else would want it: anyone looking after an older parent from another city; home-care
agencies; clinics doing follow-up for chronic patients (BP, diabetes).

## What broke, and what I did
- **A call that died from a service error wasn't recorded:** Originally only browser disconnect
  logged unfinished calls. Moving the fallback into a `finally` block in `bot.py` ensures failed
  or dropped calls are always saved and the family is notified.
- **Hindi STT homophones (`saaras` codemix):** In testing (`2026-12-15_22-19-38.txt`), `"भूल गई"`
  (forgot) was transcribed as `"बोल गई"` and `"नयी मँगा देना"` (order new ones) as `"नहीं मंगा देना"`.
  Contextual prompting + summary read-back caught intent (`"BP medicine is running low, please order more"`).
- **Twice-daily doses collapsed into `taken`:** When a single medicine entry covered both lunch and
  dinner (`Glycomet 500`), missing the afternoon dose while taking the dinner dose still logged the
  medicine under `taken`. Splitting morning/afternoon/night doses into separate entries fixes this.
- **15–20s initial/turn latency & premature `silence #1`:** Triggered a reprompt 12s after greeting
  and caused an interruption; raising `silence_reprompt_secs` and tuning `turn_taking` helps.

## What happened when they tried it
- In the recorded walkthrough (`data/transcripts/2026-12-16_03-07-57.txt`), running at 3:08 AM meant
  Saathi skipped asking about daytime/evening doses (`"अभी आपकी कोई भी medicine due नहीं है"`),
  moved directly to feeling & family messages, and captured the refill request (`"हाँ। मेरे BP की
  medicine खत्म हो गई है।"`).
- When a chest-symptom red flag came up (`"मुझे बहुत तेज."` / `"heart attack types आ रहा है।"`),
  `turn_taking` split the sentence across two turns 2 seconds apart, yet `send_urgent_alert` still
  fired within 1 second and saved a `partial` check-in (`Telma 40; Glycomet 500; Shelcal` under
  `not_due_yet`) with the urgent alert attached for Telegram.

## Next week
- Call them automatically at a set time each day (outbound phone call through Exotel/Twilio), with
  retries if they don't pick up.
- Weekly adherence summary to the family ("missed sugar tablet 3 times this week, always after lunch").
- Refill tracking from what they say ("goli khatam ho gayi").
- Support per-dose slots (morning/afternoon/night) natively in `patient.json`, and debug why
  `USER:` lines weren't captured in `2026-12-15_22-43-03.txt` alongside lowering response latency.

## Tools and AI used
- Pipecat (voice pipeline, WebRTC runner + prebuilt browser UI), Silero VAD + Smart Turn (turn-taking)
- Sarvam AI: `saaras` (speech-to-text), `bulbul:v3` (text-to-speech), and Sarvam LLM (with optional Google Gemini support)
- Telegram Bot API, CSV / Google Sheets
- Claude Code & Antigravity (used for scaffolding, debugging, and testing)
