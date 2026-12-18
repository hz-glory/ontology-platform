"""Small bilingual error-message catalog for API clients (stage C i18n base).

Only stable error codes are translated; dynamic service messages are passed
through unchanged. Clients select a locale with ``Accept-Language`` (zh/en).
Full UI-string internationalization remains a separate, larger effort.
"""

from __future__ import annotations

SUPPORTED_LOCALES = ("zh", "en")
DEFAULT_LOCALE = "zh"

ERROR_MESSAGES: dict[str, dict[str, str]] = {
    "AUTH_REQUIRED": {"zh": "需要认证", "en": "Authentication required"},
    "FORBIDDEN": {"zh": "权限不足", "en": "Insufficient permissions"},
    "NOT_FOUND": {"zh": "资源不存在", "en": "Resource not found"},
    "OBJECT_NOT_FOUND": {"zh": "对象不存在", "en": "Object not found"},
    "INVALID_REQUEST": {"zh": "请求无效", "en": "Invalid request"},
    "INVALID_OBJECT_QUERY": {"zh": "对象查询无效", "en": "Invalid object query"},
    "RATE_LIMITED": {"zh": "请求过于频繁", "en": "Too many requests"},
    "USAGE_QUOTA_EXCEEDED": {"zh": "用量配额已超限", "en": "Usage quota exceeded"},
    "DATA_RESIDENCY_VIOLATION": {"zh": "数据驻留策略禁止此导出", "en": "Data residency policy blocks this export"},
    "FUNCTION_CALL_FAILED": {"zh": "函数调用失败", "en": "Function call failed"},
    "INVALID_COMMENT": {"zh": "评论内容无效", "en": "Invalid comment"},
    "RESOURCE_VERSION_ERROR": {"zh": "资源版本操作无效", "en": "Invalid resource version operation"},
    "TENANT_DOMAIN_ERROR": {"zh": "租户域名无效", "en": "Invalid tenant domain"},
    "INVALID_INLINE_EDIT_ACTION": {"zh": "行内编辑动作无效", "en": "Invalid inline edit action"},
}


def locale_from_header(value: str | None) -> str:
    """Pick zh or en from an Accept-Language header; default to zh."""

    if not value:
        return DEFAULT_LOCALE
    for part in value.split(","):
        tag = part.split(";", 1)[0].strip().lower()
        base = tag.split("-", 1)[0]
        if base in SUPPORTED_LOCALES:
            return base
    return DEFAULT_LOCALE


def translate_error(code: str, message: str, locale: str) -> str:
    catalog = ERROR_MESSAGES.get(code)
    if catalog and locale in catalog:
        return catalog[locale]
    return message
