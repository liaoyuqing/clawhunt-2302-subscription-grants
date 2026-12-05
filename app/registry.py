"""Template registry and the trigger points that can raise an authorization dialog."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TemplateDef:
    """One WeChat subscription-message template, bound to the scene that shows it."""

    template_id: str
    scene: str
    title: str


#: Single source of truth. A template id that is absent here is rejected with 422.
TEMPLATES: tuple[TemplateDef, ...] = (
    TemplateDef("tpl_signup_ok", "signup", "入会申请已受理"),
    TemplateDef("tpl_ticket_remind", "ticket", "活动票务开抢提醒"),
    TemplateDef("tpl_handoff_ok", "handoff", "资源对接已派单"),
    TemplateDef("tpl_butler_reply", "butler", "专属管家已回复"),
    TemplateDef("tpl_post_audit", "post", "会员动态审核结果"),
    TemplateDef("tpl_deactivation", "account", "会员停用确认"),
    TemplateDef("tpl_settings_ack", "settings", "通知设置已更新"),
)

TEMPLATE_BY_ID: dict[str, TemplateDef] = {t.template_id: t for t in TEMPLATES}

#: Authorization triggers; the value is the scene the dialog was raised from.
TRIGGERS: dict[str, str] = {
    "signup_submit": "signup",
    "ticket_reminder": "ticket",
    "handoff_submit": "handoff",
    "butler_chat": "butler",
    "post_publish": "post",
    "deactivation_submit": "account",
    "settings": "settings",
}

#: One template may bank at most this many sends before further accepts are ignored.
MAX_QUOTA_PER_TEMPLATE = 20

#: Results WeChat reports per template in a requestSubscribeMessage callback.
CALLBACK_RESULTS = ("accept", "reject", "ban", "filter")


def scene_for_trigger(trigger: str) -> str:
    return TRIGGERS[trigger]


def is_registered(template_id: str) -> bool:
    return template_id in TEMPLATE_BY_ID


def scene_of(template_id: str) -> str:
    return TEMPLATE_BY_ID[template_id].scene

