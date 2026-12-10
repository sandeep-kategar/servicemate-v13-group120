"""Thin client for a local Ollama server. Every call is logged.

Keeping all model access in this one file means we can swap the model, or the
whole provider, without touching the rest of the system.
"""
import json
import os
import time
import urllib.request

# Where the Ollama server runs. Set OLLAMA_URL if it is not on this machine (see .env.example).
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")


class OllamaLLM:
    def __init__(self, logger, model="qwen2.5:3b"):
        self.logger = logger
        self.model = model

    def chat(self, messages, purpose, schema=None, temperature=0.0, max_tokens=250, seed=42):
        """Send messages to the model and return {"text", "in", "out", "latency_s"}.

        purpose:     why we call the model ('understand', ...), stored in the log
        schema:      a JSON schema; Ollama then forces the reply to match it
        temperature: 0 = same answer every time, best for structured output
        in / out:    prompt tokens and generated tokens, as counted by the model
        On any error the text is empty and 'error' is set; the caller must handle it.
        """
        body = {"model": self.model, "messages": messages, "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens, "seed": seed}}
        if schema:
            body["format"] = schema
        started = time.perf_counter()
        try:
            req = urllib.request.Request(OLLAMA_URL + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            out = {"text": d["message"]["content"],
                   "in": d.get("prompt_eval_count", 0), "out": d.get("eval_count", 0)}
        except Exception as e:
            out = {"text": "", "in": 0, "out": 0, "error": f"{type(e).__name__}: {e}"}
        out["latency_s"] = round(time.perf_counter() - started, 3)
        self.logger.log("llm", model=self.model, purpose=purpose, temperature=temperature,
                        prompt_tokens=out["in"], output_tokens=out["out"],
                        latency_s=out["latency_s"], error=out.get("error"),
                        messages=messages, output=out["text"])
        return out