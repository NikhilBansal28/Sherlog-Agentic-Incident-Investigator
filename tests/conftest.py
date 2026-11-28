from __future__ import annotations

from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from sherlog.simulator import SCENARIOS_BY_ID, generate


class ScriptedModel(BaseChatModel):
    """A chat model that replays a fixed list of replies, so agent tests need no API key."""

    replies: list[AIMessage]
    cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedModel:
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        reply = self.replies[min(self.cursor, len(self.replies) - 1)]
        reply = reply.model_copy(update={"id": None})  # a fresh message each time, like a real model
        self.cursor += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def call(name: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{name}-{id(args)}"}])


def report(service: str = "payments-service", category: str = "bad_deploy", tool: str = "search_logs") -> AIMessage:
    return call("submit_report", root_cause_service=service, category=category,
                summary="KeyError after release v2.14.0.",
                evidence=[{"source_tool": tool, "finding": "KeyError 'currency_code' since 13 minutes ago"}],
                recommended_action="rollback_deploy", confidence=0.9)


@pytest.fixture
def incident_db(tmp_path):
    return generate(SCENARIOS_BY_ID["payments-bad-deploy"], tmp_path / "incident.db")


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Keep history and checkpoints written by the API out of the working tree."""
    monkeypatch.setenv("SHERLOG_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SHERLOG_PROMETHEUS_URL", "")  # no metrics server in tests unless one is faked
    monkeypatch.setenv("SHERLOG_API_TOKEN", "")  # no access token unless a test sets one
    monkeypatch.setenv("SHERLOG_MODE", "single")  # scripted models play one agent unless a test asks for a team
