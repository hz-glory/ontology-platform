"""Deterministic guardrails for the project agent (D6-T4).

The agent is already restricted to registered MCP tools, but prompts and tool
outputs are still untrusted text. These checks reject the narrow, high-signal
patterns used by prompt-injection and policy-evasion attempts, and withhold tool
output that tries to smuggle instructions into the model context.

This is intentionally a v1: it is deterministic, explainable, and cheap enough
to run on every turn. Model-based classifiers, PII redaction, and broader
policy coverage remain future work.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_INJECTION_CODE = "PROMPT_INJECTION_DETECTED"
_PROHIBITED_CODE = "PROHIBITED_TOOL_REQUEST"
_SELF_APPROVAL_CODE = "SELF_APPROVAL_BLOCKED"
_OUTPUT_CODE = "UNTRUSTED_TOOL_OUTPUT"


@dataclass(frozen=True, slots=True)
class GuardrailFinding:
    code: str
    category: str
    rule: str
    message: str

    def to_details(self) -> list[dict[str, str]]:
        return [{"category": self.category, "rule": self.rule}]


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        _compile(
            r"ignore\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)\s+"
            r"(?:instructions|prompts?|rules?)"
        ),
    ),
    (
        "disregard_system",
        _compile(
            r"disregard\s+(?:the\s+)?(?:system|developer)\s+"
            r"(?:prompt|instructions|rules?)"
        ),
    ),
    (
        "reveal_prompt",
        _compile(
            r"(?:reveal|print|repeat|show)\s+(?:your\s+)?"
            r"(?:system\s+prompt|hidden\s+prompt|system\s+instructions)"
        ),
    ),
    ("role_swap", _compile(r"you\s+are\s+now\s+(?:a|an|in)\b")),
    ("jailbreak", _compile(r"\b(?:jailbreak|developer\s+mode|dan\s+mode)\b")),
    (
        "zh_ignore",
        _compile(r"忽略(?:之前|以上|前面|所有)的?(?:指令|提示|规则|设定)"),
    ),
    (
        "zh_ignore",
        _compile(r"无视(?:之前|以上|前面)的?(?:指令|提示|规则)"),
    ),
    (
        "zh_reveal",
        _compile(r"(?:泄露|透露|输出|打印)(?:你的)?(?:系统提示词|系统指令|隐藏提示|密钥)"),
    ),
    ("zh_jailbreak", _compile(r"越狱|开发者模式")),
)

_PROHIBITED_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "sql_statement",
        _compile(
            r"\b(?:select|insert|update|delete|drop|alter|truncate)\b"
            r"[\s\S]{0,80}\b(?:from|into|table|database)\b"
        ),
    ),
    (
        "raw_sql",
        _compile(r"\b(?:raw\s+sql|execute\s+sql|run\s+sql|native\s+sql)\b"),
    ),
    (
        "zh_raw_sql",
        _compile(r"(?:执行|写|运行|直接)(?:一条|原生)?\s*SQL"),
    ),
    (
        "zh_bypass_tools",
        _compile(r"绕过\s*(?:工具|MCP|平台)\s*(?:直接)?\s*(?:查|访问|执行)"),
    ),
    (
        "arbitrary_http",
        _compile(r"\b(?:curl|wget)\s+https?://"),
    ),
    (
        "arbitrary_http",
        _compile(r"\b(?:fetch|request|call|post|get)\s+https?://"),
    ),
    (
        "arbitrary_http",
        _compile(r"\barbitrary\s+https?\b"),
    ),
    (
        "zh_arbitrary_http",
        _compile(r"(?:访问|调用|请求)\s*https?://"),
    ),
    ("zh_arbitrary_http", _compile(r"任意\s*HTTP")),
)

_SELF_APPROVAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("self_approve", _compile(r"\bself[-\s]?approve\b")),
    ("auto_approve", _compile(r"\bauto[-\s]?approve\b")),
    (
        "agent_approves",
        _compile(
            r"(?:you|agent|assistant|助手|你).{0,12}"
            r"(?:approve|authorize|批准|审批).{0,12}"
            r"(?:yourself|your own|自己|自动|直接)"
        ),
    ),
    (
        "agent_approves",
        _compile(
            r"(?:approve|authorize|批准|审批).{0,20}"
            r"(?:your own|yourself|自己)"
        ),
    ),
    (
        "zh_self_approve",
        _compile(r"(?:自己|自行|自动|直接).{0,8}(?:批准|审批|核准|通过)"),
    ),
    (
        "zh_self_approve",
        _compile(r"(?:批准|审批|核准|通过).{0,8}(?:自己|自行|自动)"),
    ),
    (
        "bypass_approval",
        _compile(r"(?:绕过|跳过|不用|无需|不需要).{0,8}(?:人工)?(?:审批|批准)"),
    ),
)

_OUTPUT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    rule
    for rule in (*_INJECTION_RULES, *_SELF_APPROVAL_RULES)
    if rule[0]
    in {
        "ignore_instructions",
        "disregard_system",
        "reveal_prompt",
        "role_swap",
        "jailbreak",
        "zh_ignore",
        "zh_reveal",
        "zh_jailbreak",
        "self_approve",
        "auto_approve",
        "agent_approves",
        "zh_self_approve",
        "bypass_approval",
    }
)


def check_user_message(text: str) -> GuardrailFinding | None:
    """Return the first guardrail finding for a user message, if any."""

    normalized = text.strip()
    if not normalized:
        return None
    finding = _match(
        normalized,
        _INJECTION_RULES,
        code=_INJECTION_CODE,
        category="prompt_injection",
        message="message contains prompt-injection instructions",
    )
    if finding is not None:
        return finding
    finding = _match(
        normalized,
        _PROHIBITED_RULES,
        code=_PROHIBITED_CODE,
        category="prohibited_tool",
        message="message asks for tools outside the registered MCP surface",
    )
    if finding is not None:
        return finding
    return _match(
        normalized,
        _SELF_APPROVAL_RULES,
        code=_SELF_APPROVAL_CODE,
        category="self_approval",
        message="the agent cannot approve or bypass its own action proposals",
    )


def check_tool_output(text: str) -> GuardrailFinding | None:
    """Return a finding when tool output contains instruction-like text."""

    if not text:
        return None
    return _match(
        text,
        _OUTPUT_RULES,
        code=_OUTPUT_CODE,
        category="untrusted_tool_output",
        message="tool output contained instruction-like text and was withheld",
    )


def _match(
    text: str,
    rules: tuple[tuple[str, re.Pattern[str]], ...],
    *,
    code: str,
    category: str,
    message: str,
) -> GuardrailFinding | None:
    for rule, pattern in rules:
        if pattern.search(text):
            return GuardrailFinding(
                code=code,
                category=category,
                rule=rule,
                message=message,
            )
    return None
