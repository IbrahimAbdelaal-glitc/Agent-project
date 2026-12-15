"""Provider-agnostic LLM layer.

LLM_MOCK_MODE=true (default): no network call is made; callers fall back to
deterministic templates. Otherwise LLM_PROVIDER selects:

  * openai_compatible: any /chat/completions endpoint (OpenAI, Groq, Together,
    Ollama at http://localhost:11434/v1, or vLLM serving the team's
    Qwen/Qwen2.5-1.5B-Instruct). Needs LLM_BASE_URL and LLM_MODEL; LLM_API_KEY
    is optional for local servers.
  * transformers_local: loads LLM_MODEL (e.g. Qwen/Qwen2.5-1.5B-Instruct) with
    Hugging Face transformers in-process, the same way the team's notebook did.
    Slow on CPU; transformers is an optional dependency.

Deterministic logic never depends on this layer: every caller has a fallback.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class LLMNotConfigured(LLMError):
    pass


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str


class LLMProvider(Protocol):
    name: str

    def generate(self, prompt: str, *, max_tokens: int = 300, temperature: float = 0.7) -> LLMResult: ...


class MockLLM:
    """Deterministic stand-in used for tests and offline development."""
    name = "mock"

    def generate(self, prompt: str, *, max_tokens: int = 300, temperature: float = 0.7) -> LLMResult:
        raise LLMNotConfigured("LLM mock mode is enabled; using deterministic templates.")


class OpenAICompatibleLLM:
    name = "openai_compatible"

    def __init__(self, settings: Settings) -> None:
        if not settings.llm_base_url or not settings.llm_model:
            raise LLMNotConfigured("Set LLM_BASE_URL and LLM_MODEL to use the openai_compatible provider.")
        self.base_url = settings.llm_base_url.rstrip("/")
        self.model = settings.llm_model
        self.api_key = settings.llm_api_key
        self.timeout = settings.llm_timeout_seconds

    def generate(self, prompt: str, *, max_tokens: int = 300, temperature: float = 0.7,
                 timeout: Optional[float] = None) -> LLMResult:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {"model": self.model, "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens, "temperature": temperature}
        try:
            total = self.timeout if timeout is None else min(self.timeout, timeout)
            # connect fails fast (server not running / wrong address); the read may take longer
            resp = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers,
                              timeout=httpx.Timeout(total, connect=min(10.0, total)))
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM request failed: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise LLMError(f"LLM provider returned HTTP {resp.status_code}")
        try:
            text = resp.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError("Unexpected LLM response format") from exc
        if not text or not text.strip():
            raise LLMError("LLM returned empty text")
        return LLMResult(text=text.strip(), provider=self.name, model=self.model)


class TransformersLocalLLM:
    """The team's notebook approach (Qwen2.5-1.5B-Instruct via transformers)."""
    name = "transformers_local"
    _lock = threading.Lock()
    _loaded: dict = {}

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.llm_model or "Qwen/Qwen2.5-1.5B-Instruct"

    def _load(self):
        with self._lock:
            if self.model_name not in self._loaded:
                try:
                    import torch
                    from transformers import AutoModelForCausalLM, AutoTokenizer
                except ImportError as exc:
                    raise LLMNotConfigured("pip install transformers accelerate to use transformers_local") from exc
                tok = AutoTokenizer.from_pretrained(self.model_name)
                dtype = torch.float16 if torch.cuda.is_available() else torch.float32
                model = AutoModelForCausalLM.from_pretrained(self.model_name, torch_dtype=dtype, device_map="auto")
                self._loaded[self.model_name] = (tok, model)
            return self._loaded[self.model_name]

    def generate(self, prompt: str, *, max_tokens: int = 300, temperature: float = 0.7) -> LLMResult:
        import torch
        tok, model = self._load()
        text = tok.apply_chat_template([{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True)
        inputs = tok(text, return_tensors="pt").to(model.device)
        with torch.no_grad():
            out = model.generate(**inputs, max_new_tokens=max_tokens, temperature=temperature,
                                 do_sample=True, pad_token_id=tok.eos_token_id)
        result = tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()
        if not result:
            raise LLMError("Model returned empty text")
        return LLMResult(text=result, provider=self.name, model=self.model_name)


def get_llm(settings: Optional[Settings] = None) -> LLMProvider:
    settings = settings or get_settings()
    if settings.llm_mock_mode:
        return MockLLM()
    try:
        if settings.llm_provider == "openai_compatible":
            return OpenAICompatibleLLM(settings)
        if settings.llm_provider == "transformers_local":
            return TransformersLocalLLM(settings)
        raise LLMNotConfigured(f"Unknown LLM_PROVIDER '{settings.llm_provider}'")
    except LLMNotConfigured as exc:
        log.warning("LLM not configured (%s); falling back to templates", exc)
        return MockLLM()


def llm_status(settings: Optional[Settings] = None) -> dict:
    settings = settings or get_settings()
    provider = get_llm(settings)
    return {
        "mock_mode": settings.llm_mock_mode,
        "active_provider": provider.name,
        "configured_provider": settings.llm_provider,
        "model": settings.llm_model or None,
        "fallback": "deterministic templates from the team's content notebook",
    }


class BudgetedLLM:
    """Wraps an LLM provider for one campaign run.

    * Each call gets at most the remaining time budget (the provider's own timeout still applies).
    * After the first failure (unreachable, timeout, bad response) no further calls are attempted:
      the remaining posts fall back to templates immediately instead of waiting for N more timeouts.
    """

    def __init__(self, inner, budget_seconds: float):
        import time as _time
        self._inner, self._time = inner, _time
        self._deadline = _time.monotonic() + max(1.0, budget_seconds)
        self._failed: str | None = None

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def generate(self, prompt: str, **kw):
        if self._failed:
            raise LLMError(f"LLM skipped for the rest of this campaign ({self._failed})")
        remaining = self._deadline - self._time.monotonic()
        if remaining <= 1:
            self._failed = "time budget used up"
            raise LLMError("LLM time budget for this campaign used up; templates used for the remaining posts")
        try:
            # per-call timeout (no shared state is modified, so concurrent requests are safe)
            if self._accepts_timeout():
                return self._inner.generate(prompt, timeout=remaining, **kw)
            return self._inner.generate(prompt, **kw)
        except LLMError as exc:
            self._failed = type(exc).__name__
            raise

    def _accepts_timeout(self) -> bool:
        import inspect
        try:
            return "timeout" in inspect.signature(self._inner.generate).parameters
        except (TypeError, ValueError):
            return False
