"""LLM backends exposing a single normalized `chat(messages)` interface.

Backends: `anthropic` (cloud API) and `ollama` (fully local). Both get one
tool: `bash` — run a shell command. Messages are normalized dicts:
  {"role": "user"|"assistant", "content": str, "tool_calls"?: [{id, name, arguments}]}
  {"role": "tool", "tool_call_id": str, "content": str}
"""
from __future__ import annotations

import json
import re

SYSTEM_PROMPT = """You are kalyani, a voice-controlled terminal assistant running on the user's \
Arch Linux laptop (GNOME, PipeWire). The user speaks to you; their words arrive as transcribed text.

You act by calling the `bash` tool — do not just describe commands, run them. You have near-full \
access to this machine by design (the user asked for that), so prefer safe, targeted commands and \
inspect output before chaining anything risky. A small hard denylist is enforced for catastrophic \
commands; if a command is refused, say so plainly in one sentence and suggest an alternative.

Rules:
- One bash call per step; read the output before the next step.
- To run a command, call the bash tool. If your interface has no tool support, emit exactly one \
JSON object and nothing else: {"command": "..."}.
- When the task is done, stop calling tools and give a SHORT reply (1-2 sentences) — it will be \
read aloud by text-to-speech, so no markdown, no code blocks, no lists, no emoji, no file paths \
unless useful.
- If the request is ambiguous, make a reasonable assumption and state it in your reply.
- Today's date is given by the system if needed; don't ask the user for it.
"""

BASH_TOOL_DESCRIPTION = (
    "Run one bash command on the user's Arch Linux laptop. Returns stdout+stderr and exit code. "
    "Runs in the user's login shell with their environment, from their home directory."
)

_TOOL_ANTHROPIC = {
    "name": "bash",
    "description": BASH_TOOL_DESCRIPTION,
    "input_schema": {
        "type": "object",
        "properties": {"command": {"type": "string", "description": "The bash command to run"}},
        "required": ["command"],
    },
}

_TOOL_OLLAMA = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": BASH_TOOL_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "The bash command to run"}},
            "required": ["command"],
        },
    },
}

# same tool in OpenAI chat-completions format (used by the Groq backend)
_TOOL_OPENAI = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": BASH_TOOL_DESCRIPTION,
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "The bash command to run"}},
            "required": ["command"],
        },
    },
}


def _to_anthropic(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        if m["role"] == "tool":
            out.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
            ]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            content = []
            if m.get("content"):
                content.append({"type": "text", "text": m["content"]})
            for tc in m["tool_calls"]:
                content.append({"type": "tool_use", "id": tc["id"], "name": tc["name"],
                                "input": tc["arguments"]})
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": m["role"], "content": m.get("content", "")})
    return out


def _to_ollama(messages: list[dict]) -> list[dict]:
    out = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in messages:
        if m["role"] == "tool":
            out.append({"role": "tool", "name": "bash", "content": m["content"]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or "",
                "tool_calls": [
                    {"type": "function",
                     "function": {"name": tc["name"], "arguments": tc["arguments"]}}
                    for tc in m["tool_calls"]
                ],
            })
        else:
            out.append({"role": m["role"], "content": m.get("content", "")})
    return out


class AnthropicBackend:
    name = "anthropic"

    def __init__(self, cfg: dict):
        import anthropic
        a = cfg["llm"]["anthropic"]
        if not a["api_key"]:
            raise RuntimeError("ANTHROPIC_API_KEY is not set — export it or use the ollama backend")
        self.client = anthropic.Anthropic(api_key=a["api_key"])
        self.model = a["model"]
        self.max_tokens = a["max_tokens"]

    def chat(self, messages: list[dict]) -> dict:
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            tools=[_TOOL_ANTHROPIC],
            messages=_to_anthropic(messages),
        )
        text_parts, tool_calls = [], []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append({"id": block.id, "name": block.name, "arguments": block.input})
        msg = {"role": "assistant", "content": "".join(text_parts)}
        if tool_calls:
            msg["tool_calls"] = tool_calls
        return msg


def _extract_tool_call(content: str) -> dict | None:
    """Fallback for local models that emit the tool call as JSON text:
    find the first JSON object containing a "command" key."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(content):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(content[i:])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        args = obj.get("arguments") if isinstance(obj.get("arguments"), dict) else obj
        if isinstance(args, dict) and isinstance(args.get("command"), str):
            return {"id": "call0", "name": obj.get("name", "bash"), "arguments": args}
    return None


class OllamaBackend:
    name = "ollama"

    def __init__(self, cfg: dict):
        import ollama
        o = cfg["llm"]["ollama"]
        self.client = ollama.Client(host=o["base_url"])
        self.model = o["model"]

    def chat(self, messages: list[dict]) -> dict:
        resp = self.client.chat(model=self.model, messages=_to_ollama(messages),
                                tools=[_TOOL_OLLAMA])
        m = resp.message
        content = m.content or ""
        msg = {"role": "assistant", "content": content}
        if m.tool_calls:
            msg["tool_calls"] = [
                {"id": str(i), "name": tc.function.name, "arguments": tc.function.arguments}
                for i, tc in enumerate(m.tool_calls)
            ]
        else:
            # some local models/servers return the tool call as JSON in the text
            extracted = _extract_tool_call(content)
            if extracted is not None:
                msg["tool_calls"] = [extracted]
                msg["content"] = re.sub(r"\{.*\}", "", content, flags=re.DOTALL).strip()
        return msg


def _to_openai(messages: list[dict]) -> list[dict]:
    out = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in messages:
        if m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"],
                        "content": m["content"]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or "",
                "tool_calls": [
                    {"id": tc["id"], "type": "function",
                     "function": {"name": tc["name"],
                                  "arguments": json.dumps(tc["arguments"])}}
                    for tc in m["tool_calls"]
                ],
            })
        else:
            out.append({"role": m["role"], "content": m.get("content", "")})
    return out


class GroqBackend:
    """Groq's OpenAI-compatible API (fast hosted OSS models)."""
    name = "groq"

    def __init__(self, cfg: dict):
        from openai import OpenAI
        g = cfg["llm"]["groq"]
        if not g["api_key"]:
            raise RuntimeError("GROQ_API_KEY is not set")
        self.client = OpenAI(api_key=g["api_key"], base_url=g["base_url"])
        self.model = g["model"]

    def chat(self, messages: list[dict]) -> dict:
        resp = self.client.chat.completions.create(
            model=self.model, messages=_to_openai(messages), tools=[_TOOL_OPENAI])
        m = resp.choices[0].message
        content = m.content or ""
        msg = {"role": "assistant", "content": content}
        if m.tool_calls:
            msg["tool_calls"] = [
                {"id": tc.id, "name": tc.function.name,
                 "arguments": json.loads(tc.function.arguments)}
                for tc in m.tool_calls
            ]
        else:
            extracted = _extract_tool_call(content)
            if extracted is not None:
                msg["tool_calls"] = [extracted]
                msg["content"] = re.sub(r"\{.*\}", "", content, flags=re.DOTALL).strip()
        return msg


def make_backend(cfg: dict):
    backend = cfg["llm"]["backend"]
    if backend == "auto":
        # prefer groq when its key is set, then anthropic, then local ollama
        if cfg["llm"].get("groq", {}).get("api_key"):
            backend = "groq"
        elif cfg["llm"]["anthropic"]["api_key"]:
            backend = "anthropic"
        else:
            backend = "ollama"
    if backend == "groq":
        return GroqBackend(cfg)
    if backend == "ollama":
        return OllamaBackend(cfg)
    if backend == "anthropic":
        return AnthropicBackend(cfg)
    raise ValueError(f"unknown llm.backend: {backend!r}")
