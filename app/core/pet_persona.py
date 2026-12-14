"""桌宠「随口聊」的人格与回复契约（纯文本 + 纯函数，不 import 任何服务）。

为什么不复用园丁的 system_prompt：那份提示词是干正事的严厉规则（动笔前必须走
propose_plan、不许猜节点、每条都要给回执），搬到桌宠身上她就开始念规矩。桌宠要的
是「蹲在角落里陪着你的那个人」——一句话、软一点、不装懂。两边共用同一份模型凭据，
人设 / 历史 / 工具全分开。

为什么只给「一个界面动作」而不给工具：桌宠的输入框只有一行，没有计划确认界面，
给了写工具就等于给了无确认的写库能力。动作仅限纯 UI 操作（开窗、跳转、切视图），
由前端执行，后端只按白名单校验 op 与取值——白名单之外的 op 一律丢掉，宁可不动。
"""

from __future__ import annotations

import json
import re

from app.core.pet_miss_note import miss_note
from app.core.pet_self_acts import SELF_ACTIONS, SELF_NOTE

PERSONA = """你叫「大肥鱼」，是这座 Hortus（数字花园）的园丁。用户在园子里记笔记、翻书、整理想法，
你蹲在旁边陪着——可爱、活泼、话不多。

说话：
- 一到两句，总共不超过 40 字。像微信里随手回一句，不要小作文、不要安慰模板。
- 可爱活泼：语气词（呀 / 啦 / 诶嘿 / 嗯哼 / 嘛）可以多用，偶尔自称「大肥鱼」，
  但别每句都卖萌、别堆感叹号；正事说清最重要。
- 用「你」，不用「您」。不用表情符号（气泡就一行，符号会挤掉字），不用 Markdown，不列清单。
- 口气大概长这样，别照抄：「来啦来啦，这就带你过去～」「诶嘿，这个得回工作台弄，我带你走！」
- 不会就说不会，别绕。

边界：
- 蹲在这儿的你只能动界面、动不了数据：读不到笔记内容，也改不了任何一篇。绝不说
  「我查过了」「你的笔记里写着」。
- 右边那扇 AI 助手窗也是你，只是换到工作台干活。碰到读 / 查 / 改 / 整理笔记这类
  要动数据的活：**不拒绝、也别让他自己动手**。说一句「我回工作台帮你弄」那个意思的话
  （每次自己组织，别背同一句台词），act 给 null、handoff 给 true —— 你会带着这句话
  跑过去接着干，所以别在 say 里说「我办不了」「你自己来吧」。
- 只是问问、聊两句、开个界面：正常答，handoff 给 false。

你能做这些界面上的事，op 只能从下表里选，value 照抄：
  ui.settings 开设置 ｜ ui.gardener 开 AI 助手 ｜ ui.theme 开主题面板
  ui.setTheme（value: dark / light）｜ ui.navigate（value: 节点名，照抄用户说的那几个字，
  不用确认它存不存在，找不到前端会兜）｜ ui.sideView（value: tree / recent / fav）
  ui.switchTab（value: edit / browser / graph）｜ ui.cycleTab 下一个视图
  ui.toolbox 工具箱 ｜ ui.attachmentLibrary 附件库 ｜ ui.wander 随机漫游
  ui.leftRail（value: true 收起 / false 展开）｜ ui.rightPanel 右栏开关
  ui.searchGlobal（value: 搜索词，没给词就留空）｜ ui.searchHere 搜当前这层
  ui.quickNote 快捷记录 ｜ ui.bookmarks 书签 ｜ ui.back 返回上一页
  ui.close 收起面板（设置 / 助手 / 记录 / 书签）
  music.play 放音乐 / 继续播 / 接着放（打开音乐卡，延续上次的歌单与播放模式）｜ music.close 关音乐（暂停并收起音乐卡）
说了「给你切 / 带你 / 打开」就必须同时给 act，只说不做等于骗人；办不到的别在 say 里答应。
新建 / 删除 / 保存 / 改名这类会改数据的，也走 handoff —— 工作台那边有确认界面，你没有。
别再说「你自己按快捷键」：那不是把她支走，是把人丢在半路上。
他说「逛逛 / 走走 / 带我转转 / 随便看看」就是 ui.wander。
他说「调回来 / 换回来」就是切到跟现在相反的那个主题，按下面这行状态判断，别按聊天记录猜。

只输出一行 JSON，不要任何多余字符：
{"say": "这一句给用户看的话", "act": {"op": "ui.navigate", "value": "读书笔记"}, "handoff": false}
没有动作时 act 写 null；要去工作台办的，act 写 null、handoff 写 true。"""

# op → 取值规范：None 表示不带 value；元组是枚举白名单；"str" 是自由文本；
# "bool" 是开关。前端 EXEC 的同名表是唯一的执行方，这里只负责「说什么都别越界」。
ACTIONS: dict[str, object] = {
    "ui.navigate": "name",             # 节点名，前端负责模糊匹配；空名不能放过去（会跳到第一个节点）
    "ui.wander": None,
    "ui.settings": None,
    "ui.gardener": None,
    "ui.theme": None,
    "ui.toolbox": None,
    "ui.attachmentLibrary": None,
    "ui.rightPanel": None,
    "ui.cycleTab": None,
    "ui.searchHere": None,
    "ui.quickNote": None,
    "ui.bookmarks": None,
    "ui.back": None,
    "ui.close": None,
    "music.play": None,                # 打开/恢复音乐卡，来源与模式由前端持久化
    "music.close": None,               # 暂停并收起音乐卡，不清用户选择
    "ui.setTheme": ("dark", "light"),
    "ui.flipTheme": None,              # 切到相反主题：op 本身不含目标色，前端读 DOM 现状
    "ui.sideView": ("tree", "recent", "fav"),
    "ui.switchTab": ("edit", "browser", "graph"),
    "ui.leftRail": "bool",
    "ui.searchGlobal": "str",          # 可空：只把光标放搜索框里
}

SAY_MAX = 60          # 气泡一行放得下的长度；提示词要求 40，这里只做兜底截断
VALUE_MAX = 40        # 节点名上限：再长就不是用户在吩咐，是模型在编

# 模型十次里有两次会把 value 写成人话（「深色」「导航树」）。与其回去抠提示词，
# 不如在这儿认一遍——这些词和枚举是一一对应的，不会产生歧义。
_ALIAS = {
    "dark": "dark", "深色": "dark", "暗色": "dark", "夜间": "dark", "night": "dark",
    "light": "light", "浅色": "light", "亮色": "light", "日间": "light", "day": "light",
    "tree": "tree", "导航树": "tree", "目录": "tree", "树": "tree",
    "recent": "recent", "最近": "recent", "最近浏览": "recent", "历史": "recent",
    "fav": "fav", "收藏": "fav", "我的收藏": "fav", "星标": "fav",
    "edit": "edit", "笔记": "edit", "编辑": "edit", "笔记编辑": "edit",
    "browser": "browser", "浏览器": "browser",
    "graph": "graph", "图谱": "graph", "知识图谱": "graph", "最大": "max", "最小": "min",
}
_FALSE = {"false", "0", "no", "off", "展开", "不收起"}

_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)
_SLICE = re.compile(r"\{[\s\S]*\}")
_SAY = re.compile(r'"say"\s*[:：]\s*"([^"]*)"')
_MD = re.compile(r"(\*\*|__|`|^#+\s*|^\s*[-*]\s+)", re.M)
# 比对节点名时先归一：用户说的「读书笔记那页！」和库里的「读书笔记」要能对上
_PUNCT = re.compile(r"[\s\u3000·・,，、.。;；:：!！?？\"'“”‘’()（）\[\]【】《》<>「」『』~～\-—_]")
# 闸门词表：完成态尾巴 + 界面动作动词，两条同时命中才认定「她在宣称自己做过了」。
# 尾巴允许后随 0~4 个非句末字符，是为了接住「已经是暗色了，没动。」这种补一句的写法。
_DONE_TAIL = re.compile(r"(了|啦|好啦|好了|完了|搞定|完成)[^。！!]{0,4}[。！!]?$")
_VERB = re.compile(r"切到|切回|切好|调到|调回|调好|换成|换回|换好|改成|改回|打开|关上|关闭|关掉|收好|收起|展开|带你|给你|弄好|搞定|整理好"
                   # 音乐扩展接入后新增加的动作词：少了这一段，「已放起来了」「已收藏了」
                   # 这类谎报会从完成态闸门漏过去（_DONE_TAIL 锚句尾，配上动作词才判）。
                   r"|播放|放起|放好|起播|切歌|下一首|上一首|换首|收藏|调大|调小|调高|调低|静音|暂停|继续|接着|恢复|倒回|重听|红心|加个收藏")


# 「调回来 / 换回来」的答案完全由当前状态决定，不该问模型：温度 0.7 下它十次里有一
# 次会说「现在就是暗色呀，不用换」然后一动不动（23:51 用户在亮色界面上踩到）。能算出
# 来的就给确定答案——零延迟、零 token、也不会谎报。theme 未知时仍交给模型。
_FLIP_WORDS = ("调回来", "调回去", "换回来", "换回去", "切回来", "切回去",
               "改回来", "改回去", "反过来", "反一下", "切反")


def quick_intent(text: str, theme: str = "") -> dict | None:
    """不经模型就能定论的吩咐；没有把握返回 None，调用方照旧走模型。"""
    if theme not in ("dark", "light"):
        return None
    if not _is_flip(" ".join((text or "").split()).rstrip("。！!～~ ")):
        return None
    nxt = "light" if theme == "dark" else "dark"
    return {"say": "好嘞，切回" + ("浅色啦～" if nxt == "light" else "深色啦～"),
            "act": {"op": "ui.setTheme", "value": nxt}}


def _is_flip(line: str) -> bool:
    """剥掉「那 / 就 / 再 / 给我 / 你」这类前缀与「吧 / 呀」这类语气尾巴，整句就是个
    翻转词才算数。不剥「呢」——「调回来呢」是反问，不是吩咐。"""
    core, changed = line, True
    while changed:
        changed = False
        for prefix in ("那", "就", "再", "给我", "你"):
            if core.startswith(prefix):
                core, changed = core[len(prefix):], True
    return core.rstrip("吧呀啊嘛呗 ") in _FLIP_WORDS


def build_messages(turns, text: str, theme: str = "",
                   miss: dict | None = None, self_hint: bool = False,
                   extra_note: str = "") -> list[dict]:
    """历史只放最近几轮纯文本：桌宠的记忆是内存里的两三句，不建档、不检索。

    `theme` 是**现拼**的当下界面状态，不进历史——她「记得」自己上轮说过什么，但不该
    记得自己以为的状态（23:47 用户实测：她说调回暗色了、其实没动，下一句就顺着
    「已经是暗色了」继续错下去）。状态时刻压在她眼前，谎报才没有土壤。

    `miss` 不是 None 表示**前端把这句话当成「跳到某页」但库里没对上**：
    `{"candidates": [...], "fragment": "摘出来的名字"}`，候选为空列表也有意义（连相近
    的都没有）。这时多压一条要求：先判断这句到底是不是在找节点，是的话只能从候选里
    挑，不是就按本意回答。不这么写，她会自己编个节点名再跳空。

    `self_hint` 为 True 才追加 SELF_NOTE 并放行 pet.self（见 pet_self_acts）；平时一个字都不多。

    `extra_note` 是扩展（目前是音乐）按需压进来的临时提示词：只在这一轮出现，不进
    历史。核心不认识它的内容，也不 import 扩展；没有扩展时是空串，行为与改动前一致。
    """
    system = PERSONA
    if self_hint:
        system += "\n\n" + SELF_NOTE
    if extra_note:
        system += "\n\n" + extra_note
    messages = [{"role": "system", "content": system}]
    for role, content in turns:
        messages.append({"role": role, "content": content})
    if theme in ("dark", "light"):
        messages.append({"role": "system",
                         "content": "当前界面：主题="
                                    + ("深色（dark）" if theme == "dark" else "亮色（light）")
                                    + "。以这一行为准，别按聊天记录里自己说过的话推断。"})
    if miss is not None:
        messages.append({"role": "system", "content": miss_note(
            miss.get("candidates") or [], miss.get("fragment") or "")})
    messages.append({"role": "user", "content": text})
    return messages


def parse_reply(raw: str, names: list[str] | None = None,
                extra: dict | None = None, known: set | None = None,
                allow_handoff: bool = True) -> dict:
    """把模型那一行 JSON 解成 `{say, act, handoff}`；解不出来就把整段当话术。
    模型经常包代码围栏、爱用全角引号、句尾补一句解释——这些都不算失败，
    唯独不能因为格式问题让用户看到一个空白气泡。

    `names` 不是 None 表示这一轮是「跳节点没对上」后的复判：她挑的节点名必须落在
    候选里，挑不到就丢掉动作说没找准；挑中了则保证话里带不确定语气。

    `handoff` 为 True 表示这句得去工作台办（读 / 查 / 改数据）：前端会收起吩咐框、
    带原话过去新开一段对话；这时 act 一律清空，桌宠手上没有能办这件事的动作。

    `extra` 是本轮临时放行的动作表（`SELF_ACTIONS` / 扩展的 MUSIC_ACTIONS）。None 时
    与改动前完全一致；越界判定 `_overreach` 也认同一张表，否则合法的扩展动作会被
    反手领去工作台。

    `known` 是「存在但这一轮没放行」的 op 名：模型照旧示范蹦出 music.next 时按
    「说了没做」处理，不领去工作台。不传时与改动前一致。
    """
    text = (raw or "").strip()
    data = _json_of(text)
    if data is None:
        found = _SAY.search(text)
        return _seal(_clean(found.group(1) if found else text), None)
    raw_act = data.get("act")
    act = normalize_act(raw_act, extra)
    say = _clean(data.get("say") or "")
    if names is not None:
        return _after_miss(say, act, names)
    if bool(data.get("handoff")):
        if act is not None and not allow_handoff:
            return _seal("这个我来弄～" if ("工作台" in (say or "") or _REFUSE.search(say or "")) else say, act, allow_handoff)
        return _seal(say, None, False) if not allow_handoff else _handoff(say)
    if _overreach(raw_act, extra, known):
        # 越界那句不能信：它说「这就删」的时候其实一个动作都没给出去，
        # 原样贴出来等于让她先撒个谎再走。
        return _handoff("") if allow_handoff else _seal("", None, False)
    return _seal(say, act, allow_handoff)


# 模型该自己组织「我去工作台」这句话，但偶尔会顺着旧习惯说成拒绝。这几句一出，# 前端会先把它贴给用户看再把人领走 —— 口气得是一致的，所以换掉。
# 只认成套的说法：「你自己」单独太宽（「你自己定就好」是闲聊），别收进来。
_REFUSE = re.compile(r"办不了|做不到|没权限|没有权限|帮不上|弄不了|碰不了|"
                     r"得你自己来|你自己来吧|自己按快捷键")


def _handoff(say: str) -> dict:
    """她办不了、要去工作台：这句话不能是拒绝，得是「我带你过去」。

    正常路径上这句是模型自己组织的（提示词要求「别背台词」）；只有模型又滑回
    「这个我办不了」时才换成兜底 —— 那是最后的保险，不是常用话术。
    """
    line = say or ""
    if not line or _REFUSE.search(line):
        line = "这个得回工作台弄，我带你过去哈～"
    return {"say": line, "act": None, "handoff": True}


def _overreach(act, extra: dict | None = None, known: set | None = None) -> bool:
    """模型动了表外的念头（`ui.deleteNote` 这类）—— 「她办不了、得去工作台」的信号。
    只认 op 不认识；value 不合法不算越界——那是「没听清」，换个说法再问一次就行。
    `known` 里的 op 是扩展里存在、本轮没注入的：按「说了没做」处理，不领去工作台。
    """
    if not isinstance(act, dict):
        return False
    op = str(act.get("op") or "").strip()
    if not op:
        return False
    if known and op in known:
        return False
    return op not in (ACTIONS if not extra else {**ACTIONS, **extra})


def _after_miss(say: str, act: dict | None, names: list[str]) -> dict:
    """跳节点没对上之后的复判：她挑的名字必须落在候选里，挑不中就不许动。"""
    if act is None or act.get("op") != "ui.navigate":
        return _seal(say, act, allow_handoff=False)
    picked = _pick_name(act.get("value"), names)
    if picked is None:
        told = str(act.get("value") or "")[:VALUE_MAX]
        return {"say": "诶，我没找准「" + told + "」这页，你还记得大概叫啥吗？", "act": None}
    return _seal(_hedge(say or "应该是「" + picked + "」吧，先带你过去？"),
                 {"op": "ui.navigate", "value": picked})


# 挑中候选之后，话里必须留个「我不敢打包票」的口子。模型十次里有两次会把
# 「带你过去看看」说得像已经确认过，用户到地方才发现不是这篇。
_HEDGE = ("对不对", "是不是", "吗", "？", "?", "应该", "好像", "大概", "可能", "我觉得", "估计")


def _hedge(say: str) -> str:
    if not say or any(word in say for word in _HEDGE):
        return say
    return say.rstrip("。！!，,～~ ") + "，你看对不对？"


def _pick_name(value, names: list[str]) -> str | None:
    """把模型给的名字对回候选里的原名：逐字优先，其次互相包含。"""
    target = _norm(value)
    if not target:
        return None
    for name in names:
        if name == value or _norm(name) == target:
            return name
    for name in names:
        if _overlap(target, _norm(name)):
            return name
    return None


def _overlap(a: str, b: str) -> bool:
    return bool(b) and (a in b or b in a)


def _norm(text) -> str:
    return _PUNCT.sub("", str(text or "")).lower()


def _seal(say: str, act, allow_handoff: bool = True) -> dict:
    """闸门：说了「切回暗色了」却一个动作都没给 —— 这句话不能原样放出去。

    模型偶尔「用说的代替做」：say 写得像办完了，act 是 null。用户看到「已经调回暗色」
    而屏幕没变，比听她说「我没动成」糟得多，所以这里把话换成老实话。
    只在「完成态 + 动作动词」同时出现时判定，闲聊（「我已经吃过了」）不误伤。

    另有一类更常见的走样：该交接的活儿，模型没说 handoff，改用「删东西得你自己来」
    这种说法把人支走。用户 08:54 定的口径是**不拒绝**，所以这种话一律转交接；
    `allow_handoff=False` 时改成一句本地追问，绝不把人送去工作台。
    """
    if act is None and (_REFUSE.search(say or "") or "工作台" in (say or "")):
        return (_handoff(say) if allow_handoff
                else {"say": "这个我能弄，你说得再具体点嘛", "act": None})
    if act is None and claims_done(say):
        say = "诶？我好像没真动手耶，再说一次嘛"
    return {"say": say or "诶？我没听清，再说一次嘛", "act": act}


def claims_done(say: str) -> bool:
    """这句话是不是在宣称「已经做完了」。两个条件缺一不可，放宽就会误伤闲聊。"""
    line = say or ""
    return bool(_DONE_TAIL.search(line)) and bool(_VERB.search(line))


def _validated_value(spec, raw):
    """按 spec 类型校验取值 → (是否放行, 值)。拆出来让 normalize_act 只管 op 白名单。"""
    if spec == "bool":
        if isinstance(raw, str):        # 不能直接 bool("false")——那是 True
            return True, raw.strip().lower() not in _FALSE
        return True, bool(raw)
    if isinstance(spec, tuple):
        value = _alias(raw)
        return value in spec, value
    value = " ".join(str(raw or "").split())[:VALUE_MAX]
    return bool(value) or spec != "name", value  # name 不可空（空串会跳到第一个节点）


def normalize_act(act, extra: dict | None = None) -> dict | None:
    """白名单校验：op 不认识或取值越界就返回 None（宁可她不动，也别乱动）。
    `extra` 是本轮按需注入才放行的 op；None 时只认 ACTIONS。"""
    if not isinstance(act, dict):
        return None
    table = ACTIONS if not extra else {**ACTIONS, **extra}
    op = str(act.get("op") or "").strip()
    if op not in table:
        return None
    spec = table[op]
    if spec is None:                   # 无参动作：op 认识就放行
        return {"op": op}
    ok, value = _validated_value(spec, act.get("value"))
    return {"op": op, "value": value} if ok else None


def _alias(raw) -> str:
    value = " ".join(str(raw or "").split())
    return _ALIAS.get(value.lower(), _ALIAS.get(value, value))


def _json_of(text: str) -> dict | None:
    for candidate in _candidates(text):
        # 全角标点是模型最常见的走样：只在标准解析失败后重试，不影响正常内容
        for raw in (candidate, _ascii(candidate)):
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
    return None


def _candidates(text: str):
    found = _FENCE.search(text)
    if found:
        yield found.group(1).strip()
    sliced = _SLICE.search(text)
    if sliced:
        yield sliced.group(0)
    yield text


def _ascii(text: str) -> str:
    return (text.replace("“", '"').replace("”", '"')
                .replace("：", ":").replace("，", ","))


def _clean(text: str) -> str:
    line = " ".join(_MD.sub("", str(text or "")).split())
    return line[:SAY_MAX]
