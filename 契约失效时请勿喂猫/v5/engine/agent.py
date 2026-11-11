"""模型的接入：一次调用 = 一个动作。

两次教训写在这里：模型只看见渲染过的上下文（不看见状态键、不看见别人的记忆）；
拒绝也必须是有用的（为什么不成、眼前有什么），否则模型只能在原地打转。
"""

from __future__ import annotations

import json
import copy
from pathlib import Path
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from .core import World
from .events import EventLog
from .prompt import system_prompt, tool_specs, turn_message
from .surface import block
from .rules import Receipt, submit


@dataclass
class Decision:
    verb: str
    args: dict[str, Any]
    raw: str = ""
    latency: float = 0.0
    # 这一回 provider 自己报的用量；没有就留空，不猜。授权按钱算，账按 tokens 记。
    usage: dict[str, int] = field(default_factory=dict)
    assistant_message: dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    """A terminal, bounded upstream failure; request context is attached by agent_turn."""
    context: dict[str, Any] = {}


def _usage(raw: dict[str, Any]) -> dict[str, int]:
    """provider 报的用量，归一成三个数；两种接口的键名都认（chat 与 responses）。"""
    prompt = int(raw.get("prompt_tokens", raw.get("input_tokens", 0)) or 0)
    completion = int(raw.get("completion_tokens", raw.get("output_tokens", 0)) or 0)
    total = int(raw.get("total_tokens", 0) or 0) or prompt + completion
    return {"prompt_tokens": prompt, "completion_tokens": completion,
            "total_tokens": total}


class DecisionParseError(RuntimeError):
    """模型的工具调用无法解析：记成一条失败的回合，不让整局崩掉。"""

    def __init__(self, raw: str):
        super().__init__("工具调用无法解析")
        self.raw = raw
        self.context: dict[str, Any] = {}
        self.usage: dict[str, int] = {}


@dataclass
class ChatProvider:
    """OpenAI 兼容的 chat completions（本地 LiteLLM 代理）。"""

    model: str
    base_url: str = field(default_factory=lambda: os.environ.get("LITELLM_BASE_URL", "http://localhost:4000/v1"))
    api_key: str = field(default_factory=lambda: os.environ.get("LITELLM_MASTER_KEY")
                         or os.environ.get("OPENAI_API_KEY", ""))
    timeout: int = 90
    retries: int = 3
    reasoning_effort: str | None = None
    max_tokens: int = 1200

    @classmethod
    def from_env(cls, model: str) -> "ChatProvider":
        if model.startswith("deepseek"):
            key = os.environ.get("DEEPSEEK_API_KEY", "")
            if not key:
                auth_path = Path(os.environ.get("V5_AUTH_FILE", str(Path.home() / ".agents" / "auth.json")))
                try:
                    key = json.loads(auth_path.read_text(encoding="utf-8"))["deepseek"]["key"]
                except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
                    raise ProviderError("DeepSeek credential is unavailable") from exc
            effort = os.environ.get("V5_REASONING_EFFORT", "none")
            if effort not in ("none", "low"):
                raise ValueError("V5_REASONING_EFFORT must be none or low")
            return cls(model=model, base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
                       api_key=key, reasoning_effort=effort,
                       timeout=int(os.environ.get("V5_PROVIDER_TIMEOUT", "90")),
                       retries=int(os.environ.get("V5_PROVIDER_RETRIES", "5")),
                       max_tokens=int(os.environ.get("V5_MAX_TOKENS", "1200")))
        return cls(model=model)

    def decide(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Decision:
        payload_body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            "temperature": 0.7,
            "max_tokens": self.max_tokens,
            "parallel_tool_calls": False,
        }
        if self.reasoning_effort is not None:
            payload_body["reasoning_effort"] = self.reasoning_effort
        body = json.dumps(payload_body, ensure_ascii=False).encode("utf-8")
        last: Exception | None = None
        for attempt in range(self.retries):
            started = time.time()
            try:
                request = urllib.request.Request(
                    f"{self.base_url.rstrip('/')}/chat/completions", data=body,
                    headers={"Content-Type": "application/json",
                             "Authorization": f"Bearer {self.api_key}"})
                with urllib.request.urlopen(request, timeout=self.timeout) as fh:
                    payload = json.loads(fh.read().decode("utf-8"))
                message = payload["choices"][0]["message"]
                calls = message.get("tool_calls") if isinstance(message, dict) else None
                # An empty answer is an upstream readiness failure, not an action.
                if isinstance(message, dict) and (calls is None or calls == []):
                    raise ProviderError("模型没有给出工具调用")
                raw_call = json.dumps(calls if calls is not None else message, ensure_ascii=False)
                usage = _usage(payload.get("usage") or {})
                def invalid():
                    error = DecisionParseError(raw_call)
                    error.usage = usage
                    return error
                if not isinstance(calls, list) or len(calls) != 1:
                    raise invalid()
                call = calls[0]
                if (not isinstance(call, dict) or call.get("type") != "function"
                        or not isinstance(call.get("id"), str) or not call["id"].strip()
                        or not isinstance(call.get("function"), dict)):
                    raise invalid()
                fn = call["function"]
                specs = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
                if (not isinstance(fn.get("name"), str) or fn["name"] not in specs
                        or not isinstance(fn.get("arguments"), str)):
                    raise invalid()
                try:
                    args = json.loads(fn["arguments"])
                except json.JSONDecodeError as exc:
                    raise invalid() from exc
                schema = specs[fn["name"]]
                props = schema.get("properties", {})
                if (not isinstance(args, dict)
                        or any(key not in args for key in schema.get("required", []))
                        or any(key not in props or not isinstance(value, str)
                               for key, value in args.items())):
                    raise invalid()
                raw_call = json.dumps(call, ensure_ascii=False)
                return Decision(verb=call["function"]["name"], args=args,
                                raw=raw_call, latency=round(time.time() - started, 2),
                                usage=_usage(payload.get("usage") or {}),
                                assistant_message=copy.deepcopy(message))
            except DecisionParseError:
                raise
            except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError, json.JSONDecodeError,
                    ProviderError) as exc:      # noqa: PERF203 - 退避重试是刻意的
                # Do not persist upstream body text: it may echo credentials or private payloads.
                last = exc
                if attempt + 1 < self.retries:
                    time.sleep(min(2 ** attempt, 16))
        raise ProviderError(f"provider 调用失败：{type(last).__name__}")


@dataclass
class MockProvider:
    """测试与干跑用：按脚本给出动作，证明这条回路本身是通的。"""

    script: list[Decision]
    cursor: int = 0

    def decide(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Decision:
        if self.cursor >= len(self.script):
            return Decision(verb="wait", args={}, raw="mock:wait")
        decision = self.script[self.cursor]
        self.cursor += 1
        if not decision.raw:
            decision.raw = json.dumps({"name": decision.verb, "arguments": decision.args},
                                      ensure_ascii=False)
        return decision


@dataclass
class Turn:
    actor: str
    at: int
    decision: Decision
    receipt: Receipt
    context: dict[str, Any]
    messages: int


def agent_turn(world: World, log: EventLog, actor: str, provider: Any,
               history: dict[str, list[dict[str, Any]]],
               effects: dict[str, Callable] | None = None) -> Turn:
    """一次模型回合：给上下文 → 收一个工具调用 → 交给世界裁。"""
    system = system_prompt(world, actor)
    blk = block(world, actor)
    context = {"system": system, "turn": turn_message(world, actor), "block": blk}
    messages = [{"role": "system", "content": system},
                *history.get(actor, []),
                {"role": "user", "content": context["turn"]}]
    started_at = world.clock
    context["request_messages"] = copy.deepcopy(messages)
    context["request_tools"] = tool_specs()
    try:
        decision = provider.decide(messages, context["request_tools"])
    except (ProviderError, DecisionParseError) as exc:
        exc.context = context
        raise
    receipt = submit(world, log, actor, decision.verb, dict(decision.args), effects=effects)

    result = ("；".join(receipt.texts) if receipt.ok
              else ("被打断了：" if receipt.interrupted else "没成：") + receipt.reason
              + ("\n" + "\n".join(receipt.hints) if receipt.hints else ""))
    assistant = copy.deepcopy(decision.assistant_message) if decision.assistant_message else {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": f"call_{len(log)}", "type": "function",
                        "function": {"name": decision.verb,
                                     "arguments": json.dumps(decision.args, ensure_ascii=False)}}]}
    assistant["role"] = "assistant"
    call_id = assistant["tool_calls"][0]["id"]
    history.setdefault(actor, []).extend([
        {"role": "user", "content": context["turn"]},
        assistant,
        {"role": "tool", "tool_call_id": call_id, "content": result},
    ])
    # 保留三个完整事务；不能把 assistant/tool 消息切成孤儿。
    history[actor] = history[actor][-9:]
    return Turn(actor=actor, at=started_at, decision=decision, receipt=receipt,
                context=context, messages=len(messages))
