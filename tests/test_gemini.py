import asyncio
import json

import httpx
from openai import AsyncOpenAI

from app import agents_runtime, worker


def test_gemini_reads_local_env_and_validates_structured_output(monkeypatch, tmp_path):
    monkeypatch.setattr(agents_runtime, "ROOT", tmp_path)
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
    monkeypatch.delenv("LIGHTHOUSE_GEMINI_MODEL", raising=False)
    monkeypatch.delenv("LIGHTHOUSE_ANALYSIS_MODEL", raising=False)
    calls = []

    def complete(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(401, json={"error": {"message": "Invalid fixture key"}})
        return httpx.Response(200, json={
            "id": "completion-fixture", "object": "chat.completion", "created": 1,
            "model": agents_runtime.DEFAULT_GEMINI_MODEL,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps({"chart": "ranking", "table": rows, "narrative": [headline]}),
            }}],
        })

    def mocked_client(**options):
        return AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(complete)), **options)

    monkeypatch.setattr(agents_runtime, "AsyncOpenAI", mocked_client)
    config = tmp_path / ".env"
    config.write_text("GEMINI_API_KEYS=\n")
    headline = "The reported {metric} was ₹14.00."
    rows = [{"row": 0, "current": 14, "previous": 10, "change": 4}]
    payload = {"days": 7, "facts": [{"kind": "headline", "values": {"value": "₹14.00"}}], "optional": None, "rows": rows}
    offline, runtime = asyncio.run(worker.sdk_analysis(payload, allow_hosted=True))
    assert offline.chart == "trend" and runtime == "Agents SDK fixture" and not calls

    config.write_text("GEMINI_API_KEYS=invalid-fixture,working-fixture\n")
    choice, runtime = asyncio.run(worker.sdk_analysis(payload, allow_hosted=True))
    assert choice.chart == "ranking" and runtime == f"Gemini · {agents_runtime.DEFAULT_GEMINI_MODEL}"
    assert choice.table[0].current == 14 and choice.narrative == [headline]
    assert [request.headers["Authorization"] for request in calls] == ["Bearer invalid-fixture", "Bearer working-fixture"]
    request = calls[-1]
    assert str(request.url) == agents_runtime.GEMINI_ENDPOINT + "chat/completions"
    body = json.loads(request.content)
    assert body["model"] == agents_runtime.DEFAULT_GEMINI_MODEL
    assert json.loads(body["messages"][-1]["content"]) == payload
    assert body["response_format"]["type"] == "json_schema"

    _, runtime = asyncio.run(worker.sdk_analysis(payload, allow_hosted=False))
    assert runtime == "Agents SDK fixture" and len(calls) == 2
