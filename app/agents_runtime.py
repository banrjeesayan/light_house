import asyncio
import json
import logging
import os
import uuid

from agents import Agent, Model, OpenAIChatCompletionsModel, RunConfig, Runner
from agents.exceptions import AgentsException
from agents.items import ModelResponse
from agents.usage import Usage
from dotenv import dotenv_values
from openai import AsyncOpenAI, OpenAIError
from openai.types.responses import ResponseOutputMessage, ResponseOutputText

from .settings import ROOT, canonical

log = logging.getLogger(__name__)
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class FixtureModel(Model):
    def __init__(self, respond):
        self.respond = respond

    async def get_response(self, system_instructions, input, *args, **kwargs):
        payload = json.loads(input if isinstance(input, str) else input[-1]["content"])
        result = self.respond(payload)
        message = ResponseOutputMessage(id="msg_" + uuid.uuid4().hex, type="message", role="assistant",
                                        status="completed", content=[ResponseOutputText(
                                            type="output_text", text=canonical(result), annotations=[])])
        return ModelResponse(output=[message], usage=Usage(requests=1), response_id=None)

    async def stream_response(self, *args, **kwargs):
        raise NotImplementedError("The Lighthouse workers return structured results.")
        yield


def gemini_settings():
    local = dotenv_values(ROOT / ".env", interpolate=False)
    raw_keys = os.getenv("GEMINI_API_KEYS", local.get("GEMINI_API_KEYS") or "")
    keys = tuple(dict.fromkeys(key.strip() for key in raw_keys.split(",") if key.strip()))
    model = os.getenv("LIGHTHOUSE_GEMINI_MODEL", local.get("LIGHTHOUSE_GEMINI_MODEL") or "").strip()
    return keys, model or DEFAULT_GEMINI_MODEL


async def run_gemini(name, invoke, *, model=None, timeout=20):
    keys, default_model = gemini_settings()
    model = model or default_model
    try:
        async with asyncio.timeout(timeout):
            for key in keys:
                try:
                    async with AsyncOpenAI(api_key=key, base_url=GEMINI_ENDPOINT, timeout=12, max_retries=0) as client:
                        adapter = OpenAIChatCompletionsModel(model=model, openai_client=client)
                        return await invoke(adapter), f"Gemini · {model}"
                except (OpenAIError, AgentsException) as error:
                    log.warning("%s request failed (%s).", name, type(error).__name__)
    except TimeoutError:
        log.warning("%s request timed out.", name)
    return None, None


async def run_agent(name, output_type, instructions, payload, fixture=None, *, allow_hosted=True):
    async def invoke(model):
        agent = Agent(name=name, instructions=instructions, output_type=output_type, model=model)
        result = await Runner.run(agent, canonical(payload), run_config=RunConfig(tracing_disabled=True), max_turns=1)
        return result.final_output

    if allow_hosted:
        result, runtime = await run_gemini(name, invoke)
        if result is not None:
            return result, runtime
    if fixture is None:
        return None, None
    return await invoke(FixtureModel(fixture)), "Agents SDK fixture"
