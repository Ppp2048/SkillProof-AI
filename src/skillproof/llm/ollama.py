"""Stdlib Ollama transport with loopback-only, proxy-free requests."""

import json
import base64
import math
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Ollama redirects are disabled")


class OllamaClient:
    def __init__(self, base_url="http://127.0.0.1:11434", model="gemma3:4b",
                 timeout_seconds=180, num_ctx=4096, num_predict=512,
                 temperature=0, seed=42, keep_alive="0"):
        parsed = urlsplit(base_url)
        if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("Ollama must use a local HTTP loopback URL without credentials or a path")
        if not isinstance(model, str) or not re.fullmatch(r"[\w./:-]+", model) or "cloud" in model.casefold():
            raise ValueError("A local Ollama model identifier is required; cloud models are disabled")
        if timeout_seconds <= 0 or num_ctx < 1 or num_predict < 1:
            raise ValueError("Ollama timeout and token limits must be positive")
        if not isinstance(temperature, (int, float)) or not math.isfinite(temperature) or temperature < 0:
            raise ValueError("temperature must be finite and nonnegative")
        if type(seed) is not int:
            raise ValueError("seed must be an integer")
        host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
        self.url = f"http://{host}:{parsed.port or 11434}/api/chat"
        self.model, self.timeout = model, timeout_seconds
        self.options = {"temperature": temperature, "seed": seed, "num_ctx": num_ctx, "num_predict": num_predict}
        self.keep_alive = keep_alive
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def model_info(self):
        """Read-only preflight: identify an installed local model, never pull one."""
        def get(endpoint):
            with self.opener.open(self.url.rsplit("/", 1)[0] + "/" + endpoint,
                                  timeout=min(self.timeout, 10)) as response:
                return json.load(response)
        version, tags = get("version"), get("tags")
        matches = [m for m in tags.get("models", []) if m.get("name") == self.model]
        if len(matches) != 1 or matches[0].get("size", 0) <= 0 or any(
            matches[0].get(key) for key in ("remote_host", "remote_model")
        ):
            raise RuntimeError("Configured model must already exist locally; no download or remote inference is allowed")
        return {"ollama_version": version.get("version"), "model": matches[0]}

    def chat_capture(self, messages: list[dict], schema: dict, *, raw_sink=None, request_sink=None) -> dict:
        """Capture raw bytes, parsed output and failures without hiding bad responses."""
        payload = {"model": self.model, "messages": messages, "format": schema,
                   "stream": False, "options": self.options, "keep_alive": self.keep_alive}
        request = Request(self.url, data=json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type": "application/json"}, method="POST")
        if request_sink is not None:
            request_sink(request.data)
        started = time.monotonic()
        capture = {"raw_response": "", "raw_response_base64": "", "content": None,
                   "parsed": None, "error": None, "envelope": None}
        raw = b""
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
            if raw_sink is not None:
                raw_sink(raw)  # Persist transport bytes BEFORE any decoding or parsing.
            envelope = strict_json(raw.decode("utf-8"))
            capture["envelope"] = envelope
            if isinstance(envelope, dict) and isinstance(envelope.get("message"), dict):
                capture["content"] = envelope["message"].get("content")
            if (not isinstance(envelope, dict) or envelope.get("error")
                    or envelope.get("done") is not True or envelope.get("done_reason") == "length"):
                raise ValueError("Incomplete or rejected Ollama response")
            result = strict_json(envelope["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError("Expected an object")
            capture["parsed"] = result
        except HTTPError as exc:
            raw = exc.read()
            if raw_sink is not None:
                raw_sink(raw)
            capture["error"] = f"HTTPError:{exc.code}"
        except (URLError, OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            capture["error"] = type(exc).__name__
        capture["raw_response"] = raw.decode("utf-8", errors="replace")
        capture["raw_response_base64"] = base64.b64encode(raw).decode("ascii")
        capture["elapsed_seconds"] = round(time.monotonic() - started, 3)
        return capture

    def chat_json(self, messages: list[dict], schema: dict) -> dict:
        """Preserve the original small-client interface."""
        capture = self.chat_capture(messages, schema)
        if capture["error"]:
            raise RuntimeError("Local Ollama request failed or returned invalid JSON; check service, model and token limits")
        return capture["parsed"]


def strict_json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    def reject(value):
        raise ValueError("Non-finite JSON constant")

    def finite_float(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("Non-finite JSON number")
        return parsed

    return json.loads(text, object_pairs_hook=unique, parse_constant=reject, parse_float=finite_float)
