"""Saathi — a daily medicine check-in voice agent.

Run:  python bot.py      then open http://localhost:7860 and click Connect.

Pipeline (one per call):
  mic -> Sarvam speech-to-text -> LLM (Gemini or Sarvam) -> Sarvam text-to-speech -> speaker
                                     |
                                     +-> tools: save_checkin / send_urgent_alert / end_call
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.sarvam.stt import SarvamSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.turns.user_stop import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

from checkin.config import PatientConfig, load_config
from checkin.prompt import KICKOFF_INSTRUCTION, SILENCE_INSTRUCTION, build_system_prompt
from checkin.tools import CheckinSession, build_tool_schemas

load_dotenv(override=True)

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = os.getenv("PATIENT_CONFIG", str(ROOT / "patient.json"))

# How many times we re-prompt a silent user before wrapping up the call.
MAX_SILENCE_REPROMPTS = 2


transport_params = {
    "webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True),
}


def make_llm(system_prompt: str):
    """Gemini if GOOGLE_API_KEY is set, otherwise Sarvam's own LLM (one key for everything)."""
    provider = os.getenv("LLM_PROVIDER") or ("google" if os.getenv("GOOGLE_API_KEY") else "sarvam")
    if provider == "google":
        from pipecat.services.google.llm import GoogleLLMService

        kwargs = {"system_instruction": system_prompt}
        if os.getenv("GOOGLE_MODEL"):
            kwargs["model"] = os.environ["GOOGLE_MODEL"]
        logger.info(f"LLM: Google {kwargs.get('model', '(default model)')}")
        return GoogleLLMService(
            api_key=os.environ["GOOGLE_API_KEY"],
            settings=GoogleLLMService.Settings(**kwargs),
        )

    from pipecat.services.sarvam.llm import SarvamLLMService

    kwargs = {"system_instruction": system_prompt}
    if os.getenv("SARVAM_LLM_MODEL"):
        kwargs["model"] = os.environ["SARVAM_LLM_MODEL"]
    logger.info(f"LLM: Sarvam {kwargs.get('model', '(default model)')}")
    return SarvamLLMService(
        api_key=os.environ["SARVAM_API_KEY"],
        settings=SarvamLLMService.Settings(**kwargs),
    )


def make_stt(cfg: PatientConfig) -> SarvamSTTService:
    # keyterms bias recognition toward the medicine names, which are otherwise
    # the words most often misheard ("Telma" -> "थेल्मा", "Glycomet" -> "ग्लाइको मेट").
    keyterms = cfg.medicine_names + [m.purpose for m in cfg.medicines if m.purpose]
    return SarvamSTTService(
        api_key=os.environ["SARVAM_API_KEY"],
        mode=cfg.stt_mode,
        keyterms=keyterms[:50],
        settings=SarvamSTTService.Settings(language=Language(cfg.language_code)),
    )


def make_tts(cfg: PatientConfig) -> SarvamTTSService:
    return SarvamTTSService(
        api_key=os.environ["SARVAM_API_KEY"],
        settings=SarvamTTSService.Settings(
            model="bulbul:v3",
            voice=cfg.tts_speaker,
            language=Language(cfg.language_code),
            pace=cfg.tts_pace,  # slower than default: easier for older listeners
        ),
    )


def make_turn_strategies(cfg: PatientConfig) -> UserTurnStrategies | None:
    """'smart' (default) uses Pipecat's turn model, which listens to *how* you speak, so a
    long thinking pause mid-sentence is less likely to be cut off. 'timeout' is the simple
    fallback: the turn ends after pause_secs of silence."""
    if cfg.turn_mode == "timeout":
        return UserTurnStrategies(
            stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=cfg.pause_secs)]
        )
    return None  # Pipecat defaults: VAD start + smart-turn stop


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments):
    cfg = load_config(CONFIG_PATH)
    session = CheckinSession(cfg)
    system_prompt = build_system_prompt(cfg)
    logger.info(f"Starting check-in for {cfg.patient_name}")
    logger.debug(system_prompt)

    stt = make_stt(cfg)
    tts = make_tts(cfg)
    llm = make_llm(system_prompt)

    context = LLMContext(tools=build_tool_schemas(session))
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_turn_strategies=make_turn_strategies(cfg),
            user_idle_timeout=cfg.silence_reprompt_secs,
        ),
    )

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            assistant_aggregator,
        ]
    )

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        idle_timeout_secs=runner_args.pipeline_idle_timeout_secs,
        processor_unusable_policy=ProcessorUnusablePolicy.END,
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)

    # ---- transcript (saved to data/transcripts/ for the failure log) ----

    @user_aggregator.event_handler("on_user_turn_stopped")
    async def on_user_turn_stopped(aggregator, strategy, message):
        session.add_line("user", message.content)
        logger.info(f"USER: {message.content}")

    @assistant_aggregator.event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn_stopped(aggregator, message):
        text = message.content + (" [interrupted]" if message.interrupted else "")
        session.add_line("agent", text)
        logger.info(f"AGENT: {text}")

    # ---- silence handling ----

    silence_count = {"n": 0}

    @user_aggregator.event_handler("on_user_turn_started")
    async def on_user_turn_started(aggregator, strategy):
        silence_count["n"] = 0

    @user_aggregator.event_handler("on_user_turn_idle")
    async def on_user_turn_idle(aggregator):
        silence_count["n"] += 1
        session.add_event(f"silence #{silence_count['n']}")
        if silence_count["n"] <= MAX_SILENCE_REPROMPTS:
            context.add_message({"role": "developer", "content": SILENCE_INSTRUCTION})
        else:
            context.add_message(
                {
                    "role": "developer",
                    "content": "They are not responding. Call save_checkin with status "
                    "'partial' using only what they actually told you, then say a short "
                    "goodbye and call end_call.",
                }
            )
        await worker.queue_frames([LLMRunFrame()])

    # ---- service failures (e.g. out of credits, network drop) ----

    @worker.event_handler("on_pipeline_error")
    async def on_pipeline_error(worker, frame):
        session.add_error(str(frame.error))

    # ---- call start / end ----

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        session.add_event("call connected")
        context.add_message({"role": "developer", "content": KICKOFF_INSTRUCTION})
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        session.add_event("call disconnected")
        await runner.cancel()

    try:
        await runner.run()
    finally:
        # However the call ended (hang-up, end_call, or a service failing mid-call),
        # make sure there's a record. No-op if save_checkin already ran.
        await session.record_unfinished_call()


async def bot(runner_args: RunnerArguments):
    """Entry point used by the Pipecat runner."""
    transport = await create_transport(runner_args, transport_params)
    await run_bot(transport, runner_args)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
