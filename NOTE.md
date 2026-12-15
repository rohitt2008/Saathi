# Submission note — Saathi (Option 1: voice agent)

> Draft. Everything in _italics_ is a placeholder. Rewrite it in your own words before
> submitting: they asked for *your* words, and they will ask you about all of it.

**Demo video:** _link_ · **Code:** https://github.com/rohitt2008/Voice_agent

## Who it's for and why
_My mother/father_ takes _N_ medicines a day. _I/my family_ call to ask whether
they took them, and the answer is usually "haan haan". Nobody writes it down, and missed doses
only come up weeks later. _They_ won't use an app or type, but will talk in Hindi for two
minutes. Saathi does that check-in by voice, then puts the answer where the family will see it
(a Telegram group + a log), and raises an alarm immediately if they mention something serious.

Who else would want it: anyone looking after an older parent from another city; home-care
agencies; clinics doing follow-up for chronic patients (BP, diabetes).

## What broke, and what I did
_See failure-log.md. Pick the 2–3 most interesting ones, e.g._
- _Cut-offs during pauses → …_
- _Medicine names misheard → …_
- _A call that died from a service error wasn't recorded → now logged and the family is told._

## What happened when _they_ tried it
_What they said, where they got confused, what surprised you. Quote the transcript._

## Next week
- Call them automatically at a set time each day (outbound phone call through Exotel/Twilio), with
  retries if they don't pick up.
- Weekly adherence summary to the family ("missed sugar tablet 3 times this week, always after lunch").
- Refill tracking from what they say ("goli khatam ho gayi").
- _Something you learned from testing_.

## Tools and AI used
- Pipecat (voice pipeline, WebRTC runner + prebuilt browser UI), Silero VAD + Smart Turn (turn-taking)
- Sarvam AI: saaras (speech-to-text), bulbul (text-to-speech)
- Google Gemini (LLM with tool calls), with Sarvam's LLM as a one-key fallback
- Telegram Bot API, CSV / Google Sheets
- _AI assistants you used for building it (e.g. Claude)_
