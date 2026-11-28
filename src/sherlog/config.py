from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODELS = {
    "gemini": "gemini-flash-latest",
    "groq": "openai/gpt-oss-120b",
    "ollama": "qwen3:8b",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SHERLOG_", env_file=".env", extra="ignore")

    provider: Literal["gemini", "groq", "ollama"] = "gemini"
    model: str | None = None  # defaults to DEFAULT_MODELS[provider]
    api_key: str | None = None
    requests_per_second: float = 0.25  # average rate, to stay under free-tier limits (15 requests a minute)
    request_burst: int = 4  # requests allowed at once after a quiet spell, so investigators really run in parallel
    max_tool_calls: int = 12
    mode: Literal["team", "single"] = "team"  # team: lead + parallel investigators + reviewer
    use_runbooks: bool = True  # give the agent the search_runbooks tool
    data_dir: Path = Path("data")  # investigation history and paused runs
    prometheus_url: str | None = None  # metric history for the agents and early warnings for watch mode
    repo: Path | None = None  # git repository of the application, for proposed code fixes
    fix_max_tool_calls: int = 10
    docker_project: str | None = None  # limit live mode to one Compose project
    verify_delay: float = 10  # seconds to wait after a fix before checking whether it worked
    use_memory: bool = True  # show the agent similar past incidents as hints
    watch_interval: float = 10  # seconds between watch-mode checks
    watch_settle: float = 15  # seconds between detecting a failure and investigating it
    watch_cooldown: float = 600  # do not re-investigate the same container within this many seconds
    watch_max_per_hour: int = 6  # cap on automatic investigations, to protect a free model quota
    webhook_url: str | None = None  # Slack-compatible webhook that receives watch-mode diagnoses
    api_token: str | None = None  # when set, the HTTP API and UI require it; needed to listen beyond localhost

    @property
    def model_name(self) -> str:
        return self.model or DEFAULT_MODELS[self.provider]
