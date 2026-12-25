"""设置读写：白名单 + 校验 + 默认值。

**只放行白名单键**：`garden.json` 是用户的全部身家，不能让前端随手往里写任意键。
存储里 v2 暂时不用的键（`shortcuts` 等）由 `SettingsStore.write` 原样保留。

白名单现为十项：`theme` / `accent` / `font_size` / `max_recent_nodes` 是外观四项，
`history_min_chars` / `history_keep` 是节点内容历史的门控与保留数，
`enc_auto_lock_minutes` 是加密内容的空闲自动锁定分钟数（0 = 关闭），
`pet` 是桌宠（对象，子键见 `PET_DEFAULTS`，由前端 `pet-prefs.js` 合并子默认值），
`browser_plugins` 是内置浏览器插件开关与翻译语种（对象，子键见 `PLUGIN_DEFAULTS`），
`agent` 是外部 agent 的持久范围与覆盖/删除开关（对象，子键见 `AGENT_DEFAULTS`）。
`accent` 是主题包 id（历史字段名保留）：v2 起是紫 / 青 / 金三档色调，
2026-12-25 起改为整套主题包 `fjord`（峡湾，默认）/ `paper`（墨与纸）/ `broadsheet`（报刊）；
旧库里的历史值（purple / cyan / gold）前端会回落默认包，不报错也不丢数据。

`button_layout` 的迁移没做，因为旧配置和 v2 的功能 id
不是同一套体系（`quick_note` / `extensions` 在 v2 无对应轨道项，`tasks` / 
`self_discipline` / `ai_assistant` 需要改名映射），规则没定之前动它会破坏
用户已经排好的轨道。
"""

from __future__ import annotations

import logging
import re

from app.config import CONFIG
from app.core.agent_scope import AGENT_DEFAULTS, normalize_policy
from app.data.settings_store import SettingsStore
from app.errors import invalid_arg

logger = logging.getLogger(__name__)

THEMES = ("light", "dark")
# 主题包 id（前端 data-accent / localStorage dg-accent 用的是同一组）
ACCENTS = ("fjord", "paper", "broadsheet")
FONT_RANGE = (10, 32)
RECENT_RANGE = (1, 100)
HISTORY_CHARS_RANGE = (0, 500)
HISTORY_KEEP_RANGE = (5, 100)
AUTO_LOCK_RANGE = (0, 240)

# ---- 桌宠（garden_v2/web/js/components/pet-*.js）----
# 子键与 pet-prefs.js::DEFAULTS 一一对应；范围改了要两边一起改。
# enabled / sfx / idle_rotate / work 是开关；volume 用 0–100 的整数（前端再除回 0–1）；
# react_len 是单击互动时长三档（short≈3s / normal≈6s / long≈9s，long=现状不裁帧）。
# size 是桌宠显示尺寸百分比（50–150，100=原始），前端用容器 scale 等比缩放。
PET_REACT_LENS = ("short", "normal", "long")
PET_VOLUME_RANGE = (0, 100)
PET_ROTATE_RANGE = (10, 180)       # 待机随机动作的平均间隔秒数（10s≈原版频率）
PET_SIZE_RANGE = (50, 150)         # 桌宠显示尺寸百分比（100=原始 52×66）
PET_BOOL_KEYS = ("enabled", "sfx", "idle_rotate", "work", "perch")
PET_QUICK_MAX = 50             # 快速跳转节点上限；列表是「常去的少数」，不是收藏夹
PET_QUICK_ID_RANGE = (1, 2**63 - 1)
PET_PETAL_COUNT = 3            # 三个可自定义花瓣槽位（固定三瓣不在存储里）
PET_PETAL_ID_MAX = 32
PET_PETAL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")  # 空串 = 空槽，由校验器单独放行

PET_DEFAULTS = {
    "enabled": True,
    "sfx": True,
    "volume": 70,
    "react_len": "long",
    "idle_rotate": True,
    "rotate_sec": 40,
    "size": 100,
    "work": True,
    "perch": True,             # 工作让位：写正文 / 操作画布时桌宠去左栏
    "quick_nodes": [],         # 快速跳转节点 id（有序，可拖拽排序；id 有效性由前端树判断）
    "petals": ["music", "quick", "star"],  # 三个自定义花瓣槽位绑定的动作 id（空串 = 空槽）
}


def _pet_bool(key: str):
    """生成一个「必须是 true/false」的校验器；消息带上具体子键。"""
    def check(val):
        if not isinstance(val, bool):
            raise invalid_arg(f"pet.{key} 必须是 true / false")
        return val
    return check


def _pet_bounded(key: str, bounds: tuple[int, int]):
    """生成一个范围校验器。_bounded 的错误消息已含 pet.xxx，不用再包一层。"""
    def check(val):
        return _bounded(val, f"pet.{key}", *bounds)
    return check


def _pet_choice(key: str, choices: tuple[str, ...]):
    """生成一个枚举校验器。"""
    def check(val):
        if val not in choices:
            raise invalid_arg(f"pet.{key} 只能是 {' 或 '.join(choices)}")
        return val
    return check


def _pet_quick_nodes(val):
    """快速跳转节点 id 列表：正整数、不重复、上限 PET_QUICK_MAX，顺序原样保留。

    id 失效（节点被删）不在后端校验——后端 settings 层看不到节点树，
    由前端渲染时按 store.nodeOf 判断并给「节点已删除」占位，删掉即可。
    """
    if not isinstance(val, list):
        raise invalid_arg("pet.quick_nodes 必须是数组")
    if len(val) > PET_QUICK_MAX:
        raise invalid_arg(f"pet.quick_nodes 最多 {PET_QUICK_MAX} 个")
    lo, hi = PET_QUICK_ID_RANGE
    out = []
    for item in val:
        # bool 是 int 的子类，必须显式排除，否则 True 会存成 id=1
        if isinstance(item, bool) or not isinstance(item, int) or not lo <= item <= hi:
            raise invalid_arg("pet.quick_nodes 只能是正整数节点 id")
        if item not in out:
            out.append(item)          # 去重但保序：同一节点不出现两次
    return out


def _pet_petals(val):
    """三个自定义花瓣槽位：长度固定 3，元素是动作 id 或空串（空槽）。

    后端不认识注册表里有哪些 id —— 扩展随时可插拔，认具体 id 就会在摘掉
    扩展后把已存的值判成脏数据。这里只挡语法脏值，前端按注册表决定画不画。
    """
    if not isinstance(val, list):
        raise invalid_arg("pet.petals 必须是数组")
    if len(val) != PET_PETAL_COUNT:
        raise invalid_arg(f"pet.petals 必须正好 {PET_PETAL_COUNT} 个槽位")
    out = []
    for item in val:
        if item == "":
            out.append(item)
            continue
        if (not isinstance(item, str) or len(item) > PET_PETAL_ID_MAX
                or not PET_PETAL_ID_RE.fullmatch(item)):
            raise invalid_arg("pet.petals 只能是空串或字母、数字、_、- 组成的动作 id")
        out.append(item)
    return out


# 子键 → 校验器。一个键一行，加子键只动这里 + PET_DEFAULTS，主循环不碰。
# 用工厂而不是 lambda 是为了把「消息里的 key」闭包进去，避免循环变量晚绑定。
PET_CHECKERS = {
    **{k: _pet_bool(k) for k in PET_BOOL_KEYS},
    "volume": _pet_bounded("volume", PET_VOLUME_RANGE),
    "rotate_sec": _pet_bounded("rotate_sec", PET_ROTATE_RANGE),
    "size": _pet_bounded("size", PET_SIZE_RANGE),
    "react_len": _pet_choice("react_len", PET_REACT_LENS),
    "quick_nodes": _pet_quick_nodes,
    "petals": _pet_petals,
}


def check_pet(value) -> dict:
    if not isinstance(value, dict):
        raise invalid_arg("pet 必须是对象")
    unknown = [key for key in value if key not in PET_DEFAULTS]
    if unknown:
        raise invalid_arg(f"pet 不支持这些子项：{'、'.join(unknown)}")
    return {key: PET_CHECKERS[key](val) for key, val in value.items()}


# ---- 内置浏览器插件（web/js/views/plugin-mgr.js）----
# 与前端 DEFAULTS 一一对应。必须走库而不是 localStorage：http 端口启动时会变，
# localStorage 的 origin 跟着变，用户关掉的 NDM 下次启动会回到默认开启。
# translate.lang 同理——原先翻译的 auto / lang 存在 garden.translate，换 origin
# 后语种和自动翻译一起丢；现在 auto 复用 translate.enabled，lang 落在这里。
PLUGIN_IDS = ("translate", "ndm")
PLUGIN_KEYS = ("enabled", "shown")
PLUGIN_LANG_KEY = "lang"           # 只有 translate 有；语种清单由前端TRANSLATE_LANGS 兜底
PLUGIN_LANG_MAX = 40
PLUGIN_DEFAULTS = {
    "translate": {"enabled": False, "shown": True, "lang": "chinese_simplified"},
    "ndm": {"enabled": True, "shown": False},
}


def _plugin_bool(key: str):
    """生成一个「必须是 true/false」的校验器；消息带具体子键。"""
    def check(val):
        if not isinstance(val, bool):
            raise invalid_arg(f"browser_plugins.{key} 必须是 true / false")
        return val
    return check


def _check_plugin_lang(val):
    """18 个语种不抄到后端（清单只在 browser.js），这里只挡脏值，前端回落默认。"""
    if not isinstance(val, str) or not val.strip() or len(val) > PLUGIN_LANG_MAX:
        raise invalid_arg("browser_plugins.translate.lang 必须是非空语种标识")
    return val.strip()


def _check_plugin_one(pid: str, value) -> dict:
    if not isinstance(value, dict):
        raise invalid_arg(f"browser_plugins.{pid} 必须是对象")
    checkers = {key: _plugin_bool(key) for key in PLUGIN_KEYS}
    if pid == "translate":
        checkers[PLUGIN_LANG_KEY] = _check_plugin_lang
    bad = [key for key in value if key not in checkers]
    if bad:
        raise invalid_arg(f"browser_plugins.{pid} 不支持这些子项：{'、'.join(bad)}")
    return {key: checkers[key](val) for key, val in value.items()}


def check_browser_plugins(value) -> dict:
    """插件偏好：只认两个已知插件；子项是布尔 enabled / shown，translate 另有语种 lang。"""
    if not isinstance(value, dict):
        raise invalid_arg("browser_plugins 必须是对象")
    unknown = [key for key in value if key not in PLUGIN_IDS]
    if unknown:
        raise invalid_arg(f"browser_plugins 不支持这些插件：{'、'.join(unknown)}")
    return {pid: _check_plugin_one(pid, one) for pid, one in value.items()}


# ---- 外部 agent 的持久范围 ----
# 与园丁的 scope 是两套：园丁按对话选 current/all/custom，外部只认持久化的
# 节点根 + 整棵子树；空范围 = 全拒绝。校验逻辑在 core/agent_scope.py，
# 这里只把它接到设置白名单上（保存失败不落盘）。
def check_agent(value) -> dict:
    return normalize_policy(value)


DEFAULTS = {
    "theme": "light",          # 旧库里是 dark，以库为准
    "accent": "fjord",         # 主题包：fjord（默认）/ paper / broadsheet
    "font_size": 16,
    "max_recent_nodes": 20,
    "history_min_chars": CONFIG["history_min_chars"],
    "history_keep": CONFIG["history_keep"],
    "enc_auto_lock_minutes": 15,
    "pet": dict(PET_DEFAULTS),  # 桌宠（分页在设置 → 桌宠，前端 pet-prefs.js 合并子默认值）
    "browser_plugins": {pid: dict(one) for pid, one in PLUGIN_DEFAULTS.items()},
    "agent": dict(AGENT_DEFAULTS),  # 外部 agent 范围（分页是功能区 → 外部接入）
}


def boot_theme(store) -> str:
    """首屏主题：启动 URL 用，读库里 settings.theme；缺失/非法按 light 兜底。"""
    value = SettingsStore(store).read().get("theme")
    return "dark" if value == "dark" else "light"


def boot_accent(store) -> str:
    """首屏主题包：启动 URL 用，读库里 settings.accent；历史值（purple/cyan/gold）与非法值回落 fjord。"""
    value = SettingsStore(store).read().get("accent")
    return value if value in ACCENTS else "fjord"


def check_theme(value) -> str:
    if value not in THEMES:
        raise invalid_arg(f"theme 只能是 {' 或 '.join(THEMES)}")
    return str(value)


def check_accent(value) -> str:
    if value not in ACCENTS:
        raise invalid_arg(f"accent 只能是 {' 或 '.join(ACCENTS)}")
    return str(value)


def check_font_size(value) -> int:
    return _bounded(value, "font_size", *FONT_RANGE)


def check_max_recent(value) -> int:
    return _bounded(value, "max_recent_nodes", *RECENT_RANGE)


def check_history_chars(value) -> int:
    return _bounded(value, "history_min_chars", *HISTORY_CHARS_RANGE)


def check_history_keep(value) -> int:
    return _bounded(value, "history_keep", *HISTORY_KEEP_RANGE)


def check_auto_lock(value) -> int:
    return _bounded(value, "enc_auto_lock_minutes", *AUTO_LOCK_RANGE)


def _bounded(value, name: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise invalid_arg(f"{name} 必须是整数")
    if not low <= number <= high:
        raise invalid_arg(f"{name} 需在 {low}–{high} 之间")
    return number


# 键 → 校验函数。不在表里的键一律拒绝写入。
WRITABLE = {
    "theme": check_theme,
    "accent": check_accent,
    "font_size": check_font_size,
    "max_recent_nodes": check_max_recent,
    "history_min_chars": check_history_chars,
    "history_keep": check_history_keep,
    "enc_auto_lock_minutes": check_auto_lock,
    "pet": check_pet,
    "browser_plugins": check_browser_plugins,
    "agent": check_agent,
}


def _brief(value, limit: int = 40) -> str:
    """日志里只留个样子：对象打子键名，长串截断。

    理由：`browser_plugins` 这类嵌套设置整包打出来有 200 多字符，
    一次保存一行，长年累月把日志刷满，真出事时反而不好翻。
    """
    if isinstance(value, dict):
        keys = list(value)[:4]
        return "<dict %s>" % "/".join(str(k) for k in keys)
    if isinstance(value, (list, tuple)):
        return "<%s %d 项>" % (type(value).__name__, len(value))
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


class SettingsService:
    def __init__(self, store: SettingsStore):
        self.store = store

    def read(self) -> dict:
        """当前生效的设置：默认值打底，库里有的覆盖上去。"""
        stored = self.store.read()
        out = dict(DEFAULTS)
        for key in DEFAULTS:
            if key in stored:
                out[key] = stored[key]
        # v2 暂时不用但库里存在的键，列出来方便排查，不做任何解释或改动
        extra = sorted(key for key in stored if key not in DEFAULTS)
        return {"settings": out, "extra_keys": extra, "writable": sorted(WRITABLE)}

    def update(self, patch) -> dict:
        if not isinstance(patch, dict) or not patch:
            raise invalid_arg("patch 必须是非空对象")
        unknown = [key for key in patch if key not in WRITABLE]
        if unknown:
            raise invalid_arg(f"不支持写入这些设置项：{'、'.join(unknown)}")
        clean = {key: WRITABLE[key](value) for key, value in patch.items()}
        self.store.write(clean)
        logger.info("设置已更新：%s", "、".join(f"{k}={_brief(v)}" for k, v in clean.items()))
        return {"updated": sorted(clean), **self.read()}
