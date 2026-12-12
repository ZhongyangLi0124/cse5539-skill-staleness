"""Model wrapper for the StressWeb agent loop.

`note_agent.py` does `from test_api import call_openai`, but the upstream
StressWeb release ships no such module -- it was the authors' internal
wrapper.  This file is ours.  It speaks the OpenAI chat-completions API, so
the same code path serves

  * a hosted OpenAI model (default), and
  * a locally served open model (vLLM / SGLang) by setting
    SW_BASE_URL=http://127.0.0.1:8000/v1 and SW_API_KEY=dummy.

Every call is logged to a JSONL ledger with token counts so we can report
real cost per episode instead of guessing.

Environment variables
---------------------
SW_BASE_URL   OpenAI-compatible endpoint (default: OpenAI itself)
SW_API_KEY    API key; if unset we look in the key files listed in _KEY_FILES
SW_LEDGER     path to the usage ledger (default: <project>/logs/api_usage.jsonl)
SW_MAX_IMAGES cap on how many images are sent per call (default: all)
"""

from __future__ import annotations

import json
import os
import pathlib
import threading
import time
from typing import Any, Dict, List, Optional

try:
    from openai import OpenAI
except ImportError as exc:  # pragma: no cover
    raise SystemExit("pip install openai") from exc

_PROJECT = pathlib.Path(__file__).resolve().parent.parent
_KEY_FILES = [
    pathlib.Path.home() / ".config" / "cse5539" / "openai.key",
    pathlib.Path.home() / "Downloads" / "api.txt",
]

_LEDGER = pathlib.Path(os.environ.get("SW_LEDGER", _PROJECT / "logs" / "api_usage.jsonl"))
_LEDGER.parent.mkdir(parents=True, exist_ok=True)
_LEDGER_LOCK = threading.Lock()

# rough USD per 1M tokens, only used for the running cost estimate in the
# ledger; billing is whatever OpenAI says it is.
_PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o": (2.50, 10.00),
    "gpt-5-mini": (0.25, 2.00),
}

_client: Optional[OpenAI] = None
_client_lock = threading.Lock()


def _read_key() -> str:
    key = os.environ.get("SW_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if key:
        return key.strip()
    for path in _KEY_FILES:
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line.startswith("sk-"):
                    return line
                if "=" in line:
                    _, _, tail = line.partition("=")
                    tail = tail.strip().strip('"').strip("'")
                    if tail.startswith("sk-"):
                        return tail
    raise RuntimeError(
        "No API key. Set SW_API_KEY, or put the key in "
        + " or ".join(str(p) for p in _KEY_FILES)
    )


def get_client() -> OpenAI:
    global _client
    with _client_lock:
        if _client is None:
            base_url = os.environ.get("SW_BASE_URL")
            kwargs: Dict[str, Any] = {"api_key": _read_key(), "timeout": 180.0, "max_retries": 0}
            if base_url:
                kwargs["base_url"] = base_url
                kwargs["api_key"] = os.environ.get("SW_API_KEY", "dummy")
            _client = OpenAI(**kwargs)
        return _client


def _trim_images(messages: List[Dict[str, Any]], keep: int) -> List[Dict[str, Any]]:
    """Keep only the last `keep` images, newest last (the current screenshot)."""
    if keep <= 0:
        return messages
    images = [
        (mi, ci)
        for mi, m in enumerate(messages)
        if isinstance(m.get("content"), list)
        for ci, c in enumerate(m["content"])
        if isinstance(c, dict) and c.get("type") == "image_url"
    ]
    if len(images) <= keep:
        return messages
    drop = set(images[: len(images) - keep])
    out = []
    for mi, m in enumerate(messages):
        if not isinstance(m.get("content"), list):
            out.append(m)
            continue
        content = [c for ci, c in enumerate(m["content"]) if (mi, ci) not in drop]
        out.append({**m, "content": content})
    return out


def _log(record: Dict[str, Any]) -> None:
    with _LEDGER_LOCK:
        with _LEDGER.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")


def call_openai(
    messages: List[Dict[str, Any]],
    model: str = "gpt-4o-mini",
    max_tokens: int = 16384,
    temperature: float = 0.0,
    **_: Any,
) -> str:
    """Return the assistant's text for one chat-completions call.

    Raises on failure -- note_agent.py owns the retry loop, but we add a short
    one here for transport-level flakiness so a single 429 does not burn one of
    its five attempts.
    """
    cap = int(os.environ.get("SW_MAX_IMAGES", "0"))
    if cap:
        messages = _trim_images(messages, cap)

    client = get_client()
    tag = os.environ.get("SW_RUN_TAG", "")
    last_exc: Optional[Exception] = None

    for attempt in range(3):
        t0 = time.time()
        try:
            kwargs: Dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
            }
            # reasoning-style models reject temperature / use max_completion_tokens
            if model.startswith(("o1", "o3", "o4", "gpt-5")):
                kwargs.pop("max_tokens")
                kwargs["max_completion_tokens"] = max_tokens
            else:
                kwargs["temperature"] = temperature

            resp = client.chat.completions.create(**kwargs)
            text = resp.choices[0].message.content or ""
            usage = getattr(resp, "usage", None)
            pin = getattr(usage, "prompt_tokens", 0) if usage else 0
            pout = getattr(usage, "completion_tokens", 0) if usage else 0
            pi, po = _PRICES.get(model, (0.0, 0.0))
            _log(
                {
                    "ts": time.time(),
                    "tag": tag,
                    "model": model,
                    "prompt_tokens": pin,
                    "completion_tokens": pout,
                    "usd": round(pin / 1e6 * pi + pout / 1e6 * po, 6),
                    "latency_s": round(time.time() - t0, 2),
                    "attempt": attempt,
                }
            )
            return text
        except Exception as exc:  # noqa: BLE001 - transport errors vary by SDK
            last_exc = exc
            _log(
                {
                    "ts": time.time(),
                    "tag": tag,
                    "model": model,
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                    "latency_s": round(time.time() - t0, 2),
                    "attempt": attempt,
                }
            )
            if attempt < 2:
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"call_openai failed after 3 attempts: {last_exc}")


if __name__ == "__main__":
    import sys

    m = sys.argv[1] if len(sys.argv) > 1 else "gpt-4o-mini"
    print(call_openai([{"role": "user", "content": "Reply with the single word OK."}], model=m))
