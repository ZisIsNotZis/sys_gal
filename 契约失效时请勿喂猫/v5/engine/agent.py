"""模型的接入：一次调用 = 一个动作。

两次教训写在这里：模型只看见渲染过的上下文（不看见状态键、不看见别人的记忆）；
拒绝也必须是有用的（为什么不成、眼前有什么），否则模型只能在原地打转。
"""

from __future__ import annotations

import http.client

import json
import copy
import random
import uuid
from itertools import count
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from .core import World
from .events import EventLog
from .prompt import system_prompt, tool_specs
from .surface import block, render_block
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

    def __init__(self, message='', *, failure_kind='unknown', attempts=None,
                 retry_budget_exhausted=None, response_received=None, http_status=None,
                 cause_type=None, usage_unknown=True):
        super().__init__(message)
        self.context = {}
        self.metadata = {'kind': failure_kind, 'attempts': attempts,
                         'retry_budget_exhausted': retry_budget_exhausted,
                         'response_received': response_received, 'http_status': http_status,
                         'cause_type': cause_type, 'usage_unknown': usage_unknown}
        self.raw = ''
        self.usage = {}
        self.assistant_message = {}
        self.latency = 0.0


class ProviderReadinessError(ProviderError):
    """A received required-tool response failed readiness; never retry its text."""


class ProviderPaused(RuntimeError):
    """An operator policy stopped new requests; not an upstream failure."""

    def __init__(self, reason: str, resume_after: str):
        super().__init__(reason)
        self.resume_after = resume_after
        self.attempts_made = 0
        self.context = {}


def _usage(raw: dict[str, Any]) -> dict[str, int]:
    """provider 报的用量，归一成三个数；两种接口的键名都认（chat 与 responses）。

    上游还报缓存命中/未命中（`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`，
    responses 侧叫 `input_tokens_details.cached_tokens`）。从前这里只留三个键，那两个数
    在落盘前就被扔了 —— 于是「缓存命中率」既没有读数，也没有任何历史归档能事后补出来。
    只有上游真的报了这个键才带它，不补零：缺席与「命中 0」是两件事。
    """
    prompt = int(raw.get("prompt_tokens", raw.get("input_tokens", 0)) or 0)
    completion = int(raw.get("completion_tokens", raw.get("output_tokens", 0)) or 0)
    total = int(raw.get("total_tokens", 0) or 0) or prompt + completion
    usage = {"prompt_tokens": prompt, "completion_tokens": completion,
             "total_tokens": total}
    details = raw.get("prompt_tokens_details") or raw.get("input_tokens_details") or {}
    hit = raw.get("prompt_cache_hit_tokens")
    if hit is None and isinstance(details, dict):
        hit = details.get("cached_tokens")
    miss = raw.get("prompt_cache_miss_tokens")
    if hit is not None:
        usage["prompt_cache_hit_tokens"] = int(hit or 0)
    if miss is not None:
        usage["prompt_cache_miss_tokens"] = int(miss or 0)
    return usage


class DecisionParseError(RuntimeError):
    """模型的工具调用无法解析：记成一条失败的回合，不让整局崩掉。"""

    def __init__(self, raw: str, reason: str = "工具调用格式或参数不符合接口要求"):
        super().__init__(reason)
        self.raw = raw
        self.reason = reason
        self.context: dict[str, Any] = {}
        self.usage: dict[str, int] = {}
        self.assistant_message: dict[str, Any] = {}


MODEL = "Qwen4-35B-A3B"
ENDPOINTS = ("http://192.168.169.190:8080/v1", "http://192.168.5.1:8080/v1")


@dataclass
class ChatProvider:
    """OpenAI 兼容接口。直接构造用于有界测试，正式入口经 from_env。"""

    model: str
    base_url: str = ENDPOINTS[0]
    api_key: str = field(default="", repr=False)
    timeout: int = 7200
    retries: int | None = 3
    fallback: str | None = None
    reasoning_effort: str | None = None
    max_tokens: int = 1200
    request_gate: Callable[[], None] | None = field(default=None, repr=False)

    def __post_init__(self):
        if self.model.startswith("deepseek"):
            if self.reasoning_effort is None:
                self.reasoning_effort = "none"
            if self.reasoning_effort not in ("none", "low"):
                raise ValueError("DeepSeek effort must be none or low")

    @classmethod
    def from_env(cls, model: str) -> "ChatProvider":
        if model != MODEL:
            raise ProviderError("历史模型不可用于当前服务器")
        key = os.environ.get("V5_API_KEY", "").strip()
        if not key:
            raise ProviderError("缺少 V5_API_KEY")
        return cls(model=model, api_key=key, fallback=ENDPOINTS[1], retries=None,
                   max_tokens=int(os.environ.get("V5_MAX_TOKENS", "1200")))

    def request_options(self) -> dict[str, Any]:
        thinking = self.model.startswith("deepseek") and self.reasoning_effort == "low"
        options = {
            "model": self.model,
            "tool_choice": "auto" if thinking else "required",
            "max_tokens": self.max_tokens,
            "parallel_tool_calls": False,
        }
        if not thinking:
            options["temperature"] = 0.7
        if self.reasoning_effort is not None:
            options["reasoning_effort"] = self.reasoning_effort
            if self.model.startswith("deepseek"):
                options["thinking"] = {"type": "enabled" if thinking else "disabled"}
        return options

    def prepare_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prepared = copy.deepcopy(messages)
        if self.model.startswith("deepseek") and self.reasoning_effort == "low":
            for row in prepared:
                if row.get("role") == "assistant":
                    row.setdefault("reasoning_content", "")
        return prepared

    def decide(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Decision:
        payload_body = {**self.request_options(), "messages": self.prepare_messages(messages), "tools": tools}
        body = json.dumps(payload_body, ensure_ascii=False).encode("utf-8")
        last: Exception | None = None
        request_id = uuid.uuid4().hex
        for attempt in count() if self.retries is None else range(self.retries):
            if self.request_gate is not None:
                try:
                    self.request_gate()
                except ProviderPaused as exc:
                    exc.attempts_made = attempt
                    raise
            started = time.time()
            try:
                request = urllib.request.Request(
                    f"{self.base_url.rstrip('/')}/chat/completions", data=body,
                    headers={"Idempotency-Key": request_id, "Content-Type": "application/json",
                             "Authorization": f"Bearer {self.api_key}"})
                with urllib.request.urlopen(request, timeout=self.timeout) as fh:
                    payload = json.loads(fh.read().decode("utf-8"))
                message = payload["choices"][0]["message"]
                calls = message.get("tool_calls") if isinstance(message, dict) else None
                # With required calls, silence is an upstream readiness failure.
                # Thinking mode only supports auto: a text-only response is a
                # paid, unexecuted protocol turn, not a reason to silently retry.
                if isinstance(message, dict) and (calls is None or calls == []):
                    if payload_body["tool_choice"] == "auto":
                        observable = {k: v for k, v in message.items() if k != "reasoning_content"}
                        error = DecisionParseError(json.dumps(observable, ensure_ascii=False),
                                                   "本次只返回了文字，没有提交行动工具")
                        error.usage = _usage(payload.get("usage") or {})
                        error.assistant_message = copy.deepcopy(message)
                        raise error
                    error = ProviderReadinessError(
                        "模型已回复但没有给出必需的工具调用", failure_kind='required_tool_missing',
                        attempts=attempt + 1, retry_budget_exhausted=False, response_received=True,
                        usage_unknown=not bool(payload.get('usage')))
                    observable = {k: v for k, v in message.items() if k != 'reasoning_content'}
                    error.raw = json.dumps(observable, ensure_ascii=False)
                    error.usage = _usage(payload['usage']) if payload.get('usage') else {}
                    error.assistant_message = copy.deepcopy(message)
                    error.latency = round(time.time() - started, 2)
                    raise error
                raw_call = json.dumps(calls if calls is not None else message, ensure_ascii=False)
                usage = _usage(payload.get("usage") or {})
                def invalid(reason: str = "工具调用格式或参数不符合接口要求"):
                    error = DecisionParseError(raw_call, reason)
                    error.usage = usage
                    error.assistant_message = copy.deepcopy(message) if isinstance(message, dict) else {}
                    return error
                if not isinstance(calls, list) or len(calls) != 1:
                    raise invalid("一次只能提交一个工具调用，不能同时提交多个" if isinstance(calls, list)
                                  else "tool_calls必须是只含一个工具调用的列表")
                call = calls[0]
                if (not isinstance(call, dict) or call.get("type") != "function"
                        or not isinstance(call.get("id"), str) or not call["id"].strip()
                        or not isinstance(call.get("function"), dict)):
                    raise invalid("工具调用缺少有效的id、function类型或function对象")
                fn = call["function"]
                specs = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
                if (not isinstance(fn.get("name"), str) or fn["name"] not in specs
                        or not isinstance(fn.get("arguments"), str)):
                    raise invalid("工具名必须来自当前工具表，arguments必须是JSON字符串")
                try:
                    args = json.loads(fn["arguments"])
                except json.JSONDecodeError as exc:
                    raise invalid("arguments不是合法JSON") from exc
                schema = specs[fn["name"]]
                props = schema.get("properties", {})
                if (not isinstance(args, dict)
                        or any(key not in args for key in schema.get("required", []))
                        or any(key not in props or not isinstance(value, str)
                               for key, value in args.items())):
                    raise invalid("参数必须是对象，包含所有必填项，只使用工具表中的字符串参数")
                raw_call = json.dumps(call, ensure_ascii=False)
                return Decision(verb=call["function"]["name"], args=args,
                                raw=raw_call, latency=round(time.time() - started, 2),
                                usage=_usage(payload.get("usage") or {}),
                                assistant_message=copy.deepcopy(message))
            except (DecisionParseError, ProviderReadinessError):
                raise
            except urllib.error.HTTPError as exc:
                exc.close()
                last = exc
                # Never copy response bodies or Authorization headers into a trace.
                if exc.code not in (408, 409, 425, 429) and exc.code < 500:
                    raise ProviderError(f"provider 拒绝请求：HTTP {exc.code}",
                                        failure_kind='http_rejected', attempts=attempt + 1,
                                        retry_budget_exhausted=False, response_received=False,
                                        http_status=exc.code, cause_type='HTTPError') from exc
            except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
                last = exc
            except (KeyError, IndexError, TypeError, ValueError, ProviderError) as exc:
                raise ProviderError("无效的模型响应", failure_kind="invalid_response",
                                    attempts=attempt + 1, response_received=True,
                                    retry_budget_exhausted=False, cause_type=type(exc).__name__) from exc
            if self.retries is None or attempt + 1 < self.retries:
                if self.fallback:
                    self.base_url, self.fallback = self.fallback, self.base_url
                time.sleep(random.uniform(0.5, 1) * min(2 ** min(attempt, 9), 300))
        detail = f"HTTP {last.code}" if isinstance(last, urllib.error.HTTPError) else type(last).__name__
        raise ProviderError(f"provider 调用失败：{detail}", failure_kind='transport_exhausted',
                            attempts=self.retries, retry_budget_exhausted=True,
                            response_received=False,
                            http_status=last.code if isinstance(last, urllib.error.HTTPError) else None,
                            cause_type=type(last).__name__ if last is not None else None) from last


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


def _remember_transaction(history: dict[str, list[dict[str, Any]]], actor: str,
                          rows: list[dict[str, Any]]) -> None:
    """成功与拒绝各占三条完整消息，裁剪不能留下孤立的tool回执。"""
    assert len(rows) == 3
    history.setdefault(actor, []).extend(copy.deepcopy(rows))
    history[actor] = history[actor][-9:]


def agent_turn(world: World, log: EventLog, actor: str, provider: Any,
               history: dict[str, list[dict[str, Any]]],
               effects: dict[str, Callable] | None = None, n_recent: int = 6) -> Turn:
    """一次模型回合：给上下文 → 收一个工具调用 → 交给世界裁。"""
    system = system_prompt(world, actor)
    blk = block(world, actor, n_recent, log=log)
    context = {"system": system, "turn": render_block(blk), "block": blk}
    messages = [{"role": "system", "content": system},
                *history.get(actor, []),
                {"role": "user", "content": context["turn"]}]
    if isinstance(provider, ChatProvider):
        messages = provider.prepare_messages(messages)
    started_at = world.clock
    context["request_messages"] = copy.deepcopy(messages)
    context["request_tools"] = tool_specs()
    if isinstance(provider, ChatProvider):
        context["provider_parameters"] = provider.request_options()
    try:
        decision = provider.decide(messages, context["request_tools"])
    except ProviderPaused as exc:
        exc.context = context
        raise
    except DecisionParseError as exc:
        exc.context = context
        feedback = ("【行动接口回执】本轮全部未执行，没有任何动作发生，也没有推进世界时间。"
                    f"原因：{exc.reason}。请一次只提交一个工具调用；"
                    "如需多步行动，请等本次结果后，在后续回合一次做一件。")
        # A malformed assistant tool_calls array cannot safely be replayed as an
        # API tool transaction. Preserve its exact raw text as an unexecuted
        # response, followed by an explicit protocol receipt rather than a fake
        # successful tool result. The original assistant response remains audit data.
        context["response_message"] = copy.deepcopy(exc.assistant_message)
        context["protocol_feedback"] = feedback
        failed_assistant = {"role": "assistant", "content": "未执行的工具调用响应（原文）：\n" + exc.raw}
        if "reasoning_content" in exc.assistant_message or getattr(provider, "reasoning_effort", None) == "low":
            failed_assistant["reasoning_content"] = exc.assistant_message.get("reasoning_content", "")
        _remember_transaction(history, actor, [
            {"role": "user", "content": context["turn"]},
            failed_assistant,
            {"role": "user", "content": feedback},
        ])
        raise
    except ProviderError as exc:
        exc.context = context
        if exc.metadata.get('response_received'):
            context['response_message'] = copy.deepcopy(exc.assistant_message)
            feedback = '【行动接口回执】本轮没有执行任何动作；已收到的回复缺少必需工具，本次运行终止。'
            context['protocol_feedback'] = feedback
            assistant = {'role': 'assistant', 'content': '未执行的模型响应（原文）：\n' + exc.raw}
            if 'reasoning_content' in exc.assistant_message:
                assistant['reasoning_content'] = exc.assistant_message['reasoning_content']
            _remember_transaction(history, actor, [
                {'role': 'user', 'content': context['turn']}, assistant,
                {'role': 'user', 'content': feedback}])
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
    _remember_transaction(history, actor, [
        {"role": "user", "content": context["turn"]},
        assistant,
        {"role": "tool", "tool_call_id": call_id, "content": result},
    ])
    return Turn(actor=actor, at=started_at, decision=decision, receipt=receipt,
                context=context, messages=len(messages))
