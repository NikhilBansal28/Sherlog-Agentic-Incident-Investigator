"""Optional alert to a chat webhook (Slack, Discord and Teams accept a JSON body with "text")."""

from __future__ import annotations

import httpx

from .config import Settings


async def notify(text: str) -> bool:
    """Post `text` to SHERLOG_WEBHOOK_URL. Returns False when unset or when the post fails."""
    url = Settings().webhook_url
    if not url:
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, json={"text": text, "content": text})
        return response.is_success
    except httpx.HTTPError:
        return False  # an alerting failure must never break an investigation
