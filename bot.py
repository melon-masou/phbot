import argparse
import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import signal
from typing import Any

import botpy
from botpy import logger
from botpy.message import C2CMessage, DirectMessage, GroupMessage, Message


def get_env_str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return default if value is None else value.strip()


def get_env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def get_env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return int(value)


APP_ID = get_env_str("QQ_BOT_APPID") or get_env_str("APPID")
APP_SECRET = get_env_str("QQ_BOT_SECRET") or get_env_str("TOKEN")
DEBUG_MODE = get_env_bool("DEBUG", False)
USER_STATE_LIMIT = max(1, get_env_int("USER_STATE_LIMIT", 50))
WINDOW_MINUTES = max(1, get_env_int("WINDOW_MINUTES", 2))
BOTPY_LOG_LEVEL = get_env_str("BOTPY_LOG_LEVEL", "INFO").upper()
DEFAULT_CONFIG_PATH = Path(
    get_env_str("PHBOT_DEFAULT_CONFIG_PATH", str(Path(__file__).with_name("default_config.json")))
)
CONFIG_PATH = Path(get_env_str("PHBOT_CONFIG_PATH", "./data/config.json"))
ADMIN_OPENIDS = {
    item.strip()
    for item in get_env_str("ADMIN_OPENIDS", "").split(",")
    if item.strip()
}

ASSIST_ID_RE = re.compile(r"(?<![^\s\u4e00-\u9fff])([A-Z0-9]{8})(?=$|[\s\u4e00-\u9fff])")
MENTION_TAG_RE = re.compile(r"<@[^>]+>")
AT_EVERYONE_TAG = "<qqbot-at-everyone />"

PING_BOT_TRIGGERS = ("ping", "在吗")

# ============== 提示词与回复文案 ==============
PING_BOT_REPLY = "喵哈！ 在!"
FOLLOWUP_TEMPLATE = "{marker}喵！ฅ^•ﻌ•^ฅ"
HELP_TEXT = (
    "在群里 @喵哈 再下指令喵：\n"
    "• help / 帮助 — 查看本帮助\n"
    "• ping / 在吗 — 看看喵哈有没有在偷懒喵\n"
    "• subs / 订阅 [查看/全部/取消/关键词...] — 查看、订阅或取消提醒\n"
    "• config / 配置 — 查看本群当前委托\n"
    "• config <JSON> / 配置 <JSON> — 修改本群委托（仅限管理员）"
)
DM_REPLY_TEXT = f"喵哈只能在群聊里提醒喵…… ฅ^•ﻌ•^ฅ\n\n{HELP_TEXT}"

SUBS_USAGE_TEXT = (
    "@喵哈 修改订阅：\n"
    "• subs / 订阅 查看 — 查看当前订阅\n"
    "• subs / 订阅 全部 — 订阅全部\n"
    "• subs / 订阅 取消 — 取消所有订阅\n"
    "• subs / 订阅 <关键词1> <关键词2>... — 指定订阅（如：订阅 法 元）"
)
MSG_SUBS_STATUS = "你当前的订阅喵：{subs}\n\n{usage}"
MSG_SUBS_UPDATED = "好嘞！已更新订阅喵：{subs}"
MSG_SUBS_CLEARED = "好嘞！已经取消全部订阅了喵"
MSG_SUBS_NOT_FOUND = "唔，没找到这些车喵：{unknown}"

MSG_ADMIN_ONLY = "唔……只有管理员才能修改委托配置喵！"
MSG_CONFIG_UPDATED = "好嘞！新委托配置已经记住了喵！"
MSG_CONFIG_RESET = "呼～委托已经恢复成最初的样子了喵"
MSG_ERR_JSON = "呜哇，委托看不懂喵…… （{error}）"
MSG_ERR_CONFIG = "唔，委托不太对喵…… （{error}）"

MessageType = Message | DirectMessage | GroupMessage | C2CMessage


def validate_markers(raw_markers: Any) -> dict[str, list[str]]:
    if not isinstance(raw_markers, dict):
        raise ValueError("markers must be a dict")
    if not raw_markers:
        raise ValueError("markers cannot be empty")
    markers: dict[str, list[str]] = {}
    for canonical, keywords in raw_markers.items():
        name = str(canonical).strip()
        if not name:
            raise ValueError("marker name cannot be empty")
        if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
            raise ValueError(f"markers[{name}] must be a list of strings")
        cleaned = [k.strip() for k in keywords if k.strip()]
        if not cleaned:
            raise ValueError(f"markers[{name}] cannot be empty")
        markers[name] = cleaned
    return markers


def load_default_config_dict() -> dict[str, Any]:
    raw = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError(f"invalid default config in {DEFAULT_CONFIG_PATH}")
    return {
        "enable_ph_noti": bool(raw.get("enable_ph_noti", True)),
        "at_all": bool(raw.get("at_all", False)),
        "markers": validate_markers(raw.get("markers")),
    }


DEFAULT_GROUP_CONFIG_DICT = load_default_config_dict()


def default_markers_dict() -> dict[str, list[str]]:
    return {k: list(v) for k, v in DEFAULT_GROUP_CONFIG_DICT["markers"].items()}


def format_config_json(cfg_dict: dict[str, Any]) -> str:
    markers = cfg_dict.get("markers", {})
    marker_lines = [
        f'    {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}'
        for k, v in markers.items()
    ]
    markers_block = "{\n" + ",\n".join(marker_lines) + "\n  }" if marker_lines else "{}"
    return (
        "{\n"
        f'  "enable_ph_noti": {json.dumps(cfg_dict["enable_ph_noti"])},\n'
        f'  "at_all": {json.dumps(cfg_dict["at_all"])},\n'
        f'  "markers": {markers_block}\n'
        "}"
    )


@dataclass(slots=True)
class GroupConfig:
    enable_ph_noti: bool = field(default_factory=lambda: DEFAULT_GROUP_CONFIG_DICT["enable_ph_noti"])
    at_all: bool = field(default_factory=lambda: DEFAULT_GROUP_CONFIG_DICT["at_all"])
    markers: dict[str, list[str]] = field(default_factory=default_markers_dict)
    raw_json: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enable_ph_noti": self.enable_ph_noti,
            "at_all": self.at_all,
            "markers": {k: list(v) for k, v in self.markers.items()},
        }

    def to_json(self) -> str:
        if self.raw_json is not None:
            return self.raw_json
        return format_config_json(self.to_dict())

    @classmethod
    def from_dict(cls, raw: Any) -> "GroupConfig":
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                cfg = cls.from_dict(parsed)
                cfg.raw_json = raw
                return cfg
            except Exception:
                return cls()
        if not isinstance(raw, dict):
            return cls()
        enable_ph_noti = raw.get("enable_ph_noti")
        at_all = raw.get("at_all")
        try:
            markers = validate_markers(raw.get("markers"))
        except ValueError:
            markers = default_markers_dict()
        raw_json = raw.get("raw_json") if isinstance(raw.get("raw_json"), str) else None
        return cls(
            enable_ph_noti=(
                enable_ph_noti
                if isinstance(enable_ph_noti, bool)
                else DEFAULT_GROUP_CONFIG_DICT["enable_ph_noti"]
            ),
            at_all=at_all if isinstance(at_all, bool) else DEFAULT_GROUP_CONFIG_DICT["at_all"],
            markers=markers,
            raw_json=raw_json,
        )

    def apply_patch(self, patch: Any, raw_text: str | None = None) -> None:
        if not isinstance(patch, dict):
            raise ValueError("config must be a JSON object")
        unknown_keys = set(patch.keys()) - {"enable_ph_noti", "at_all", "markers"}
        if unknown_keys:
            raise ValueError(f"unknown keys: {', '.join(sorted(unknown_keys))}")
        for bool_key in ("enable_ph_noti", "at_all"):
            if bool_key in patch and not isinstance(patch[bool_key], bool):
                raise ValueError(f"{bool_key} must be a boolean")
        new_markers = None
        if "markers" in patch:
            new_markers = validate_markers(patch["markers"])

        if "enable_ph_noti" in patch:
            self.enable_ph_noti = patch["enable_ph_noti"]
        if "at_all" in patch:
            self.at_all = patch["at_all"]
        if new_markers is not None:
            self.markers = new_markers

        if raw_text and {"enable_ph_noti", "at_all", "markers"}.issubset(patch.keys()):
            self.raw_json = raw_text.strip()
        else:
            self.raw_json = format_config_json(self.to_dict())


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.groups: dict[str, GroupConfig] = {}
        self.subscriptions: dict[str, dict[str, list[str]]] = {}
        self.load()

    @staticmethod
    def _clean_subs_map(raw_subs: Any) -> dict[str, list[str]]:
        if not isinstance(raw_subs, dict):
            return {}
        user_map: dict[str, list[str]] = {}
        for uid, items in raw_subs.items():
            if isinstance(items, list):
                cleaned = [str(x).strip() for x in items if str(x).strip()]
                if cleaned:
                    user_map[str(uid)] = cleaned
        return user_map

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            for gid, entry in raw.items():
                if not isinstance(entry, dict):
                    continue
                if "config" in entry and entry["config"] is not None:
                    self.groups[str(gid)] = GroupConfig.from_dict(entry["config"])
                subs_map = self._clean_subs_map(entry.get("subs"))
                if subs_map:
                    self.subscriptions[str(gid)] = subs_map
        except Exception as exc:
            logger.error(f"failed to load config from {self.path}: {exc}")

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            all_gids = sorted(set(self.groups.keys()) | set(self.subscriptions.keys()))
            payload: dict[str, dict[str, Any]] = {}
            for gid in all_gids:
                entry: dict[str, Any] = {}
                if gid in self.groups:
                    entry["config"] = self.groups[gid].to_json()
                if gid in self.subscriptions and self.subscriptions[gid]:
                    entry["subs"] = self.subscriptions[gid]
                if entry:
                    payload[gid] = entry
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp_path.replace(self.path)
        except Exception as exc:
            logger.error(f"failed to save config to {self.path}: {exc}")

    def get_group(self, group_id: str) -> GroupConfig:
        cfg = self.groups.get(group_id)
        if cfg is None:
            cfg = GroupConfig()
        return cfg

    def ensure_group(self, group_id: str) -> GroupConfig:
        cfg = self.groups.get(group_id)
        if cfg is None:
            cfg = GroupConfig()
            self.groups[group_id] = cfg
        return cfg

    def reset_group(self, group_id: str) -> GroupConfig:
        cfg = GroupConfig()
        self.groups[group_id] = cfg
        self.save()
        return cfg

    def get_user_subs(self, group_id: str, user_id: str) -> list[str]:
        return list(self.subscriptions.get(group_id, {}).get(user_id, []))

    def set_user_subs(self, group_id: str, user_id: str, items: list[str]) -> None:
        if not items:
            group_subs = self.subscriptions.get(group_id)
            if group_subs and user_id in group_subs:
                del group_subs[user_id]
                if not group_subs:
                    del self.subscriptions[group_id]
                self.save()
            return
        group_subs = self.subscriptions.setdefault(group_id, {})
        group_subs[user_id] = items
        self.save()

    def get_marker_subscribers(
        self,
        group_id: str,
        canonical: str,
        exclude_user_id: str | None = None,
    ) -> list[str]:
        group_subs = self.subscriptions.get(group_id, {})
        result: list[str] = []
        for uid, items in group_subs.items():
            if exclude_user_id and uid == exclude_user_id:
                continue
            if "*" in items or canonical in items:
                result.append(uid)
        return result


MAX_USER_ASSIST_IDS = 3


@dataclass(slots=True)
class UserState:
    assist_ids: list[tuple[str, datetime]] = field(default_factory=list)
    marker: str | None = None
    marker_at: datetime | None = None


def strip_mentions(content: str | None) -> str:
    return MENTION_TAG_RE.sub(" ", content or "").strip()


def normalize_content(content: str | None) -> str:
    return re.sub(r"\s+", " ", strip_mentions(content)).strip()


def is_plain_text_group_message(message: MessageType) -> bool:
    msg_type = getattr(message, "message_type", None)
    if msg_type is None and isinstance(getattr(message, "raw", None), dict):
        msg_type = message.raw.get("message_type")
    return msg_type is None or msg_type == 0


def get_user_id(message: MessageType) -> str:
    author = getattr(message, "author", None)
    for field_name in ("member_openid", "user_openid", "id"):
        value = getattr(author, field_name, None)
        if value:
            return str(value)
    return "unknown-user"


def get_group_id(message: MessageType) -> str:
    for field_name in ("group_openid", "channel_id", "guild_id"):
        value = getattr(message, field_name, None)
        if value:
            return str(value)
    return f"dm:{get_user_id(message)}"


def is_group_admin(message: MessageType) -> bool:
    user_id = get_user_id(message)
    if user_id in ADMIN_OPENIDS:
        return True
    author = getattr(message, "author", None)
    role = getattr(author, "member_role", None)
    if role in {"admin", "owner"}:
        return True
    raw = getattr(message, "raw", None)
    if isinstance(raw, dict):
        raw_author = raw.get("author")
        if isinstance(raw_author, dict) and raw_author.get("member_role") in {"admin", "owner"}:
            return True
    return False


def is_ping_bot(content: str) -> bool:
    lowered = content.casefold()
    return lowered in {t.casefold() for t in PING_BOT_TRIGGERS} or any(
        trigger.casefold() in lowered for trigger in ("ping bot", "拼好bot", "在吗", "在？", "在?")
    )


def detect_assist_ids(content: str) -> list[str]:
    result: list[str] = []
    for match in ASSIST_ID_RE.finditer(content):
        code = match.group(1)
        if code not in result:
            result.append(code)
    return result


def match_ascii_keyword(content: str, keyword: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9]){re.escape(keyword)}(?![A-Za-z0-9])"
    return re.search(pattern, content, flags=re.IGNORECASE) is not None


def resolve_marker_token(token: str, markers: dict[str, list[str]]) -> str | None:
    needle = token.strip().casefold()
    if not needle:
        return None
    for canonical, keywords in markers.items():
        if canonical.casefold() == needle:
            return canonical
        for keyword in keywords:
            if keyword.casefold() == needle:
                return canonical
    return None


def format_user_subs(items: list[str]) -> str:
    if not items:
        return "无"
    if "*" in items:
        return "全部"
    return "、".join(items)


def detect_marker(
    content: str,
    markers: dict[str, list[str]],
) -> str | None:
    stripped = ASSIST_ID_RE.sub(" ", content)
    lowered_stripped = stripped.casefold()
    for canonical, keywords in markers.items():
        for keyword in keywords:
            if keyword.isascii():
                if match_ascii_keyword(stripped, keyword):
                    return canonical
            elif keyword.casefold() in lowered_stripped:
                return canonical
    return None


class PhBotClient(botpy.Client):
    def __init__(self, config_store: ConfigStore, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.config_store = config_store
        self.user_states: OrderedDict[str, UserState] = OrderedDict()
        self.seen_msg_ids: OrderedDict[str, None] = OrderedDict()

    async def on_ready(self) -> None:
        robot_name = getattr(getattr(self, "robot", None), "name", "phbot")
        logger.info(f"bot is ready: {robot_name}")

    async def on_group_at_message_create(self, message: GroupMessage) -> None:
        await self.handle_incoming(message, event_is_at=True)

    async def on_group_message_create(self, message: GroupMessage) -> None:
        await self.handle_incoming(message, event_is_at=False)

    async def on_at_message_create(self, message: Message) -> None:
        await self.handle_incoming(message, event_is_at=True)

    async def on_direct_message_create(self, message: DirectMessage) -> None:
        await self.handle_direct_message(message)

    async def on_c2c_message_create(self, message: C2CMessage) -> None:
        await self.handle_direct_message(message)

    async def handle_direct_message(self, message: DirectMessage | C2CMessage) -> None:
        if getattr(message.author, "bot", False):
            return
        if self._is_duplicate_message(getattr(message, "id", None)):
            return
        await self._reply_text(message, DM_REPLY_TEXT, msg_seq=1)

    def _is_duplicate_message(self, msg_id: str | None) -> bool:
        if not msg_id:
            return False
        if msg_id in self.seen_msg_ids:
            return True
        self.seen_msg_ids[msg_id] = None
        while len(self.seen_msg_ids) > 200:
            self.seen_msg_ids.popitem(last=False)
        return False

    def _detect_mentioned_bot(self, message: MessageType, event_is_at: bool) -> bool:
        if event_is_at:
            return True
        raw = getattr(message, "raw", None)
        if isinstance(raw, dict):
            raw_mentions = raw.get("mentions")
            if isinstance(raw_mentions, list):
                for item in raw_mentions:
                    if isinstance(item, dict) and (item.get("is_you") is True or item.get("bot") is True):
                        return True
        robot = getattr(self, "robot", None)
        robot_id = getattr(robot, "id", None)
        robot_name = getattr(robot, "name", None)
        mentions = getattr(message, "mentions", None) or []
        for user in mentions:
            if getattr(user, "is_you", False) or getattr(user, "bot", False):
                return True
            if robot_id and getattr(user, "id", None) == robot_id:
                return True
            if robot_name and getattr(user, "username", None) == robot_name:
                return True
        raw_content = getattr(message, "content", "") or ""
        if robot_id and (f"<@{robot_id}>" in raw_content or f"<@!{robot_id}>" in raw_content):
            return True
        return False

    async def _reply_text(
        self,
        message: MessageType,
        content: str,
        msg_seq: int = 1,
        mention_all: bool = False,
        mention_users: list[str] | None = None,
        proactive: bool = False,
    ) -> None:
        group_openid = getattr(message, "group_openid", None) if proactive else None

        def send(**kwargs: Any) -> Any:
            if group_openid:
                return self.api.post_group_message(group_openid=group_openid, msg_id=None, msg_seq=None, **kwargs)
            return message.reply(msg_seq=msg_seq, **kwargs)

        if mention_users:
            md_suffixes: list[str] = []
            if mention_all:
                md_suffixes.append(AT_EVERYONE_TAG)
            md_suffixes.extend(f'<qqbot-at-user id="{uid}" />' for uid in mention_users)
            md_content = f"{content} {' '.join(md_suffixes)}"
            try:
                await send(msg_type=2, markdown={"content": md_content})
                return
            except Exception as exc:
                logger.warning(f"markdown @user reply failed ({exc}), trying legacy <@openid> text")

            text_suffixes: list[str] = []
            if mention_all:
                text_suffixes.append(AT_EVERYONE_TAG)
            text_suffixes.extend(f"<@{uid}>" for uid in mention_users)
            legacy_content = f"{content} {' '.join(text_suffixes)}"
            try:
                await send(content=legacy_content)
                return
            except Exception as exc:
                logger.warning(f"legacy <@openid> text reply failed ({exc}), falling back")

        if mention_all:
            at_all_content = f"{content} {AT_EVERYONE_TAG}"
            try:
                await send(content=at_all_content)
                return
            except Exception as exc:
                logger.warning(f"@everyone reply failed, falling back to plain text: {exc}")
        await send(content=content)

    async def _try_handle_at_command(
        self,
        message: MessageType,
        group_id: str,
        raw_text: str,
        norm_text: str,
    ) -> bool:
        lower_norm = norm_text.casefold()

        if lower_norm in {"help", "/help", "帮助", "/帮助"}:
            await self._reply_text(message, HELP_TEXT)
            return True

        if lower_norm in {"subs", "/subs", "订阅", "/订阅"}:
            user_id = get_user_id(message)
            current = self.config_store.get_user_subs(group_id, user_id)
            await self._reply_text(
                message,
                MSG_SUBS_STATUS.format(subs=format_user_subs(current), usage=SUBS_USAGE_TEXT),
            )
            return True

        subs_match = re.match(r"^(?:/?subs\b|/?订阅)\s*(\S.*)$", raw_text, flags=re.IGNORECASE | re.DOTALL)
        if subs_match:
            args_text = subs_match.group(1).strip()
            tokens = [tok for tok in re.split(r"\s+", args_text) if tok]
            user_id = get_user_id(message)
            lower_tokens = {tok.casefold() for tok in tokens}
            if len(tokens) == 1 and lower_tokens & {"查看", "list", "show", "view", "status"}:
                current = self.config_store.get_user_subs(group_id, user_id)
                await self._reply_text(
                    message,
                    MSG_SUBS_STATUS.format(subs=format_user_subs(current), usage=SUBS_USAGE_TEXT),
                )
                return True
            if len(tokens) == 1 and lower_tokens & {"取消", "cancel", "clear", "none", "off"}:
                self.config_store.set_user_subs(group_id, user_id, [])
                await self._reply_text(message, MSG_SUBS_CLEARED)
                return True
            if len(tokens) == 1 and lower_tokens & {"全部", "all", "*"}:
                self.config_store.set_user_subs(group_id, user_id, ["*"])
                await self._reply_text(message, MSG_SUBS_UPDATED.format(subs="全部"))
                return True

            cfg = self.config_store.get_group(group_id)
            matched: list[str] = []
            unknown: list[str] = []
            for tok in tokens:
                canonical = resolve_marker_token(tok, cfg.markers)
                if canonical is None:
                    unknown.append(tok)
                elif canonical not in matched:
                    matched.append(canonical)
            if unknown:
                await self._reply_text(message, MSG_SUBS_NOT_FOUND.format(unknown=", ".join(unknown)))
                return True
            self.config_store.set_user_subs(group_id, user_id, matched)
            await self._reply_text(message, MSG_SUBS_UPDATED.format(subs=format_user_subs(matched)))
            return True

        if lower_norm in {"config", "/config", "配置", "/配置"}:
            cfg = self.config_store.get_group(group_id)
            await self._reply_text(message, cfg.to_json())
            return True

        config_match = re.match(r"^(?:/?config|/?配置)\s*(\S.*)$", raw_text, flags=re.IGNORECASE | re.DOTALL)
        if config_match:
            json_body = config_match.group(1).strip()
            if not is_group_admin(message):
                await self._reply_text(message, MSG_ADMIN_ONLY)
                return True
            try:
                patch = json.loads(json_body)
            except json.JSONDecodeError as exc:
                await self._reply_text(message, MSG_ERR_JSON.format(error=str(exc)))
                return True
            cfg = self.config_store.ensure_group(group_id)
            try:
                cfg.apply_patch(patch, raw_text=json_body)
            except ValueError as exc:
                await self._reply_text(message, MSG_ERR_CONFIG.format(error=exc))
                return True
            self.config_store.save()
            await self._reply_text(message, MSG_CONFIG_UPDATED.format(config=cfg.to_json()))
            return True

        if lower_norm in {"reset_config", "/reset_config", "重置配置", "/重置配置"}:
            if not is_group_admin(message):
                await self._reply_text(message, MSG_ADMIN_ONLY)
                return True
            cfg = self.config_store.reset_group(group_id)
            await self._reply_text(message, MSG_CONFIG_RESET.format(config=cfg.to_json()))
            return True

        if is_ping_bot(norm_text):
            await self._reply_text(message, PING_BOT_REPLY, msg_seq=1)
            return True

        return False

    async def handle_incoming(self, message: MessageType, event_is_at: bool) -> None:
        if getattr(message.author, "bot", False):
            return
        robot_id = getattr(getattr(self, "robot", None), "id", None)
        if robot_id and getattr(message.author, "id", None) == robot_id:
            return

        if self._is_duplicate_message(getattr(message, "id", None)):
            return

        mentioned_bot = self._detect_mentioned_bot(message, event_is_at)
        raw_content = getattr(message, "content", None)
        stripped_text = strip_mentions(raw_content)
        content = normalize_content(raw_content)
        if not content:
            return

        group_id = get_group_id(message)

        if mentioned_bot:
            if await self._try_handle_at_command(message, group_id, stripped_text, content):
                return

        group_cfg = self.config_store.get_group(group_id)
        if not group_cfg.enable_ph_noti:
            return

        if not is_plain_text_group_message(message):
            return

        assist_ids = detect_assist_ids(content)
        marker = detect_marker(content, group_cfg.markers)
        if not assist_ids and not marker:
            return

        now = datetime.now(timezone.utc)
        user_id = get_user_id(message)
        state_key = f"{group_id}:{user_id}"
        announcement = self.update_state(state_key, assist_ids, marker, now)
        if not announcement:
            return

        final_marker, final_assist_ids = announcement
        logger.info(
            f"matched assist: group={group_id} user={user_id} marker={final_marker} assist_ids={final_assist_ids}"
        )
        use_proactive = False
        if group_openid := getattr(message, "group_openid", None):
            try:
                use_proactive = bool((await self.api.get_group_bot_state(group_openid)).get("allow_proactive_msg"))
            except Exception as exc:
                logger.warning(f"failed to query group bot state for {group_openid}: {exc}")
        msg_seq = 1
        for code in final_assist_ids:
            await self._reply_text(message, code, msg_seq=msg_seq, proactive=use_proactive)
            msg_seq += 1
        followup_text = FOLLOWUP_TEMPLATE.format(
            marker=final_marker,
            assist_id=" ".join(final_assist_ids),
        )
        subscribers = self.config_store.get_marker_subscribers(
            group_id,
            final_marker,
            exclude_user_id=user_id,
        )
        await self._reply_text(
            message,
            followup_text,
            msg_seq=msg_seq,
            mention_all=group_cfg.at_all,
            mention_users=subscribers,
            proactive=use_proactive,
        )

    def update_state(
        self,
        state_key: str,
        assist_ids: list[str],
        marker: str | None,
        now: datetime,
    ) -> tuple[str, list[str]] | None:
        state = self.user_states.pop(state_key, UserState())
        cutoff = now - timedelta(minutes=WINDOW_MINUTES)

        state.assist_ids = [
            (code, ts) for code, ts in state.assist_ids if ts >= cutoff
        ]
        if state.marker_at and state.marker_at < cutoff:
            state.marker = None
            state.marker_at = None

        for code in assist_ids:
            state.assist_ids = [
                (existing, ts) for existing, ts in state.assist_ids if existing != code
            ]
            state.assist_ids.append((code, now))
        if len(state.assist_ids) > MAX_USER_ASSIST_IDS:
            state.assist_ids = state.assist_ids[-MAX_USER_ASSIST_IDS:]

        if marker:
            state.marker = marker
            state.marker_at = now

        if state.assist_ids and state.marker and state.marker_at:
            return state.marker, [code for code, _ in state.assist_ids]

        self.user_states[state_key] = state
        while len(self.user_states) > USER_STATE_LIMIT:
            self.user_states.popitem(last=False)
        return None


async def run_bot() -> None:
    if not APP_ID or not APP_SECRET:
        raise RuntimeError(
            "missing QQ_BOT_APPID/APPID (--appid) or QQ_BOT_SECRET/TOKEN (--secret)"
        )

    logger.setLevel(BOTPY_LOG_LEVEL)
    config_store = ConfigStore(CONFIG_PATH)

    intents = botpy.Intents.none()
    intents.public_guild_messages = True
    intents.direct_message = True
    intents.public_messages = True

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_shutdown() -> None:
        if not stop_event.is_set():
            logger.info("shutdown requested")
            stop_event.set()

    registered_loop_signals: list[signal.Signals] = []
    previous_signal_handlers: dict[signal.Signals, Any] = {}

    def request_shutdown_from_signal(_signum: int, _frame: Any) -> None:
        loop.call_soon_threadsafe(request_shutdown)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, request_shutdown)
            registered_loop_signals.append(sig)
        except NotImplementedError:
            # Windows event loops do not implement add_signal_handler.
            previous_signal_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, request_shutdown_from_signal)

    try:
        async with PhBotClient(config_store=config_store, intents=intents, ext_handlers=False) as client:
            bot_runner = await client.start(appid=APP_ID, secret=APP_SECRET, ret_coro=True)
            bot_task = asyncio.create_task(bot_runner, name="botpy-runner")
            stop_task = asyncio.create_task(stop_event.wait(), name="shutdown-waiter")

            try:
                done, _ = await asyncio.wait(
                    {bot_task, stop_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if bot_task in done:
                    await bot_task
                else:
                    logger.info("closing bot client")
            finally:
                stop_task.cancel()
                await asyncio.gather(stop_task, return_exceptions=True)
                await client.close()
                if not bot_task.done():
                    bot_task.cancel()
                await asyncio.gather(bot_task, return_exceptions=True)
    finally:
        for sig in registered_loop_signals:
            loop.remove_signal_handler(sig)
        for sig, prev_handler in previous_signal_handlers.items():
            signal.signal(sig, prev_handler)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run phbot QQ group bot.")
    parser.add_argument("--appid", help="QQ bot AppID (env: QQ_BOT_APPID / APPID)")
    parser.add_argument("--secret", help="QQ bot AppSecret (env: QQ_BOT_SECRET / TOKEN)")
    parser.add_argument(
        "--config",
        help="Path to group config & subscriptions JSON (env: PHBOT_CONFIG_PATH)",
    )
    parser.add_argument(
        "--default-config",
        help="Path to default config template JSON (env: PHBOT_DEFAULT_CONFIG_PATH)",
    )
    parser.add_argument(
        "--admin-openids",
        help="Comma-separated admin openids (env: ADMIN_OPENIDS)",
    )
    parser.add_argument(
        "--log-level",
        help="Logging level, e.g. INFO or DEBUG (env: BOTPY_LOG_LEVEL)",
    )
    parser.add_argument(
        "--window-minutes",
        type=int,
        help="Time window in minutes to match assist IDs and markers (env: WINDOW_MINUTES)",
    )
    parser.add_argument(
        "--user-state-limit",
        type=int,
        help="Max in-memory user states to keep (env: USER_STATE_LIMIT)",
    )
    return parser


def apply_cli_args(args: argparse.Namespace) -> None:
    global APP_ID, APP_SECRET, CONFIG_PATH, DEFAULT_CONFIG_PATH
    global DEFAULT_GROUP_CONFIG_DICT, ADMIN_OPENIDS, BOTPY_LOG_LEVEL
    global WINDOW_MINUTES, USER_STATE_LIMIT

    if args.appid is not None:
        APP_ID = args.appid.strip()
    if args.secret is not None:
        APP_SECRET = args.secret.strip()
    if args.config is not None:
        CONFIG_PATH = Path(args.config.strip())
    if args.default_config is not None:
        DEFAULT_CONFIG_PATH = Path(args.default_config.strip())
        DEFAULT_GROUP_CONFIG_DICT = load_default_config_dict()
    if args.admin_openids is not None:
        ADMIN_OPENIDS = {
            item.strip()
            for item in args.admin_openids.split(",")
            if item.strip()
        }
    if args.log_level is not None:
        BOTPY_LOG_LEVEL = args.log_level.strip().upper()
    if args.window_minutes is not None:
        WINDOW_MINUTES = max(1, args.window_minutes)
    if args.user_state_limit is not None:
        USER_STATE_LIMIT = max(1, args.user_state_limit)


def main(argv: list[str] | None = None) -> None:
    args = build_arg_parser().parse_args(argv)
    apply_cli_args(args)
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        logger.info("bot stopped by keyboard interrupt")


if __name__ == "__main__":
    main()
