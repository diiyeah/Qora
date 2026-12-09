"""Optional LLM provider abstraction with offline deterministic fallback (Feature Group C3)."""

import json
import os
from typing import Protocol
from urllib.request import Request, urlopen


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    def enhance_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        deterministic_answer: str,
    ) -> tuple[str, str]: ...


class DeterministicProvider:
    """Offline primary provider returning verified deterministic explanations unchanged."""

    @property
    def name(self) -> str:
        return "deterministic"

    def enhance_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        deterministic_answer: str,
    ) -> tuple[str, str]:
        return deterministic_answer, self.name


class OpenAICompatibleProvider:
    """Optional external LLM provider that refines deterministic technical output when configured."""

    def __init__(self, api_key: str, endpoint: str, model: str) -> None:
        self._api_key = api_key
        self._endpoint = endpoint
        self._model = model

    @property
    def name(self) -> str:
        return f"llm:{self._model}"

    def enhance_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        deterministic_answer: str,
    ) -> tuple[str, str]:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": (
                        f"{user_prompt}\n\nVerified technical facts (preserve accuracy strictly):\n"
                        f"{deterministic_answer}"
                    ),
                },
            ],
            "temperature": 0.2,
        }
        try:
            req = Request(
                self._endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._api_key}",
                },
            )
            with urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = str(data["choices"][0]["message"]["content"]).strip()
            if text:
                return text, self.name
        except Exception:
            pass
        return deterministic_answer, "deterministic"


def get_llm_provider(*, use_llm: bool = False) -> LLMProvider:
    if use_llm:
        api_key = os.environ.get("QORA_LLM_API_KEY", "").strip()
        endpoint = os.environ.get("QORA_LLM_ENDPOINT", "").strip()
        if api_key and endpoint:
            return OpenAICompatibleProvider(
                api_key=api_key,
                endpoint=endpoint,
                model=os.environ.get("QORA_LLM_MODEL", "gpt-4o-mini"),
            )
    return DeterministicProvider()


def get_llm_provider_status() -> dict[str, str | bool | None]:
    """Report configuration readiness without exposing credentials or the endpoint URL."""
    configured = bool(
        os.environ.get("QORA_LLM_API_KEY", "").strip()
        and os.environ.get("QORA_LLM_ENDPOINT", "").strip()
    )
    return {
        "external_llm_configured": configured,
        "configured_model": os.environ.get("QORA_LLM_MODEL", "gpt-4o-mini") if configured else None,
        "default_provider": "deterministic",
        "message": (
            "An external provider is configured for opt-in requests; network or provider failures still use the deterministic fallback."
            if configured
            else "No external provider is configured. Tutor responses use the deterministic provider."
        ),
    }
