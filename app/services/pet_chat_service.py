"""桌宠闲聊：一句话进、一句话出，历史只在内存里留三轮。

为什么单开一条链路：园丁那条会建会话文件、写流水、跑工具、出计划——桌宠一天被戳
几十次，全进会话列表就没人分得清哪条是正事了。这里不落盘、不建索引、不调工具，
关掉软件她就忘了刚才聊过什么，这正是「碎片化闲聊」该有的记忆长度。

为什么仍是异步 job：WS 单次调用有 15 秒超时，模型偶尔抖一下会把前端卡在「想想…」。
起线程 + 前端轮询，慢的时候还能体面地给一句「走神了」。

模型客户端由 bootstrap 注入（credentials + client_factory），本文件不 import 其它 service。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import deque
from dataclasses import dataclass

from app.core.pet_persona import SELF_ACTIONS, VALUE_MAX, build_messages, parse_reply, quick_intent
from app.core.pet_self_acts import LOCAL_ONLY_NOTE
from app.errors import NOT_FOUND, AppError, invalid_arg

logger = logging.getLogger(__name__)

BASELINE_MUSIC = {"music.play", "music.close"}   # 常驻就有的两个 op，不算扩展注入

TURNS_KEEP = 10         # 5 轮（问 + 答）：11-25 从 3 轮提到 5 轮，接得住「那它呢」的连环追问
ACT_KEEP_TURNS = 2      # 只有最近 2 轮保留完整 act 示范；更早的剥掉动作，只留她说过的话
JOBS_KEEP = 20          # 内存里留多少个回执，跟园丁一样只留近期
MAX_TEXT = 200          # 一句话吩咐；再长多半是误粘贴，直接拒
CAND_MAX = 6            # 候选节点最多给几个：再多模型就开始乱挑，token 也不划算
TIMEOUT = 20            # 闲聊不该等太久，超时报「走神了」比一直转圈强
TEMPERATURE = 0.7       # 语气要有活人味，园丁那套 0.2 的严谨放这儿太死板
STATE_MAX = 40          # 环境信息（曲目 / 来源）截长：它原样进提示词，不能信任入参


@dataclass(frozen=True)
class MusicHint:
    """音乐扩展本轮的环境信息；enabled 只是「前端说音乐卡还挂着」，不放行 op。"""
    enabled: bool = False
    state: dict | None = None
    candidates: list | None = None
    kind: str = ""
    fragment: str = ""
    focus: dict | None = None


@dataclass(frozen=True)
class PetChatOptions:
    """一句话之外的全部环境信息，收成一个对象，免得 start 长成一排开关。"""
    theme: str = ""
    miss: dict | None = None
    self_hint: bool = False
    music: MusicHint | None = None
    local_only: bool = False



def _miss_ctx(miss) -> dict | None:
    """把前端给的「没找到」上下文收成干净的 dict；没这条链路就返回 None。"""
    if miss is None:
        return None
    return {"candidates": _clean_names(miss.get("candidates")),
            "fragment": " ".join(str(miss.get("fragment") or "").split())[:VALUE_MAX]}


def _clean_names(names) -> list[str]:
    """前端给的候选名（节点 / 歌单 / 曲目）：去空、去重、截长。不能信任入参——
    它会原样进提示词，也会拿来做动作白名单比对。"""
    out: list[str] = []
    for raw in names or []:
        name = " ".join(str(raw or "").split())[:VALUE_MAX]
        if name and name not in out:
            out.append(name)
    return out[:CAND_MAX]


def _clean_state(raw) -> dict | None:
    """音乐状态只收五个安全字段：曲目名、来源名、是否在播、播放模式。其余一律丢掉。"""
    if not isinstance(raw, dict):
        return None
    out: dict = {}
    for key in ("track", "source"):
        value = " ".join(str(raw.get(key) or "").split())[:STATE_MAX]
        if value:
            out[key] = value
    if "playing" in raw:
        out["playing"] = bool(raw.get("playing"))
    mode = raw.get("mode")
    if mode in ("order", "shuffle", "loop"):
        out["mode"] = mode
    return out or None


def _clean_focus(raw) -> dict | None:
    """焦点信息只收两个整数：最近几轮、距今多久。前端只传环境，不传域或 op。"""
    if not isinstance(raw, dict):
        return None
    try:
        turns = int(raw.get("turns") or 0)
        age = int(raw.get("ageMs") or 0)
    except (TypeError, ValueError):
        return None
    if turns <= 0:
        return None
    return {"turns": min(turns, TURNS_KEEP), "ageMs": max(0, min(age, 3600000))}


def _op_disabled(op: str, keep_self: bool, keep_music: bool) -> bool:
    """本轮没放行的 op 不能留在历史示范里；常驻音乐 op 始终放行。"""
    return (op == "pet.self" and not keep_self) or (
        op.startswith("music.") and op not in BASELINE_MUSIC and not keep_music)


def _sanitize_turn(index: int, content: str, fresh_from: int,
                   keep_self: bool, keep_music: bool) -> str:
    """一条助手历史：老动作、或本轮没放行的动作，只留 say，不留 act 示范。"""
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return content
    act = data.get("act")
    op = str((act or {}).get("op") or "") if isinstance(act, dict) else ""
    if not _op_disabled(op, keep_self, keep_music) and index >= fresh_from:
        return content
    data["act"] = None
    return json.dumps(data, ensure_ascii=False)


def _history_for(turns: list, keep_self: bool, keep_music: bool) -> list:
    """上一轮的 JSON 原文是下一轮的格式示范；但本轮没放行的 op 不能留在示范里。

    否则模型会照抄一个 `music.next` / `pet.self` 出来，白名单反手把它丢掉，
    用户只看到「她说办了、屏幕没动」。常驻的两个音乐 op 不在此列。
    """
    # 轮数涨到 5 轮后，老 act 会变成「照抄清单」：模型看见三轮前的
    # music.next 就顺手再来一次。只让最近 ACT_KEEP_TURNS 轮留完整动作示范，
    # 更早的只留 say —— 她记得自己说过什么，但不拿旧动作当本次指令。
    fresh_from = max(0, len(turns) - ACT_KEEP_TURNS * 2)
    return [(role, _sanitize_turn(index, content, fresh_from, keep_self, keep_music)
             if role == "assistant" else content)
            for index, (role, content) in enumerate(turns)]


class PetChatService:
    def __init__(self, credentials, client_factory, music_caps=None):
        self.credentials = credentials
        self.client_factory = client_factory
        self.music_caps = music_caps
        self.known_extra = set(SELF_ACTIONS) | set(getattr(music_caps, "MUSIC_ACTIONS", {}))
        self._turns: deque = deque(maxlen=TURNS_KEEP)
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ---------------- 任务 ----------------
    def _env(self, opts: PetChatOptions) -> dict:
        """把选项收成提示词可用的干净环境；扩展不存在时 music 一律关掉。"""
        hint = opts.music or MusicHint()
        music_on = hint.enabled and bool(self.known_extra - set(SELF_ACTIONS))
        return {"theme": opts.theme, "miss": _miss_ctx(opts.miss),
                "self": bool(opts.self_hint), "local_only": bool(opts.local_only),
                "music": music_on,
                "music_state": _clean_state(hint.state),
                "music_candidates": _clean_names(hint.candidates),
                "music_kind": "playlist" if hint.kind == "playlist" else "track",
                "music_fragment": " ".join(str(hint.fragment or "").split())[:VALUE_MAX],
                "music_focus": _clean_focus(hint.focus) if hint.enabled else None}

    def start(self, text: str, opts: PetChatOptions | None = None) -> dict:
        """`opts.miss` 不是 None 表示「本地把这句话当成跳节点、但没对上」：
        `{"candidates": [...], "fragment": "摘出来的名字"}`，空候选也有意义。

        这种轮次的模型调用多带一条要求，回执里的节点名还要过候选白名单——见
        pet_persona.build_messages / parse_reply。

        `opts.self_hint` 是「按需注入」：前端判定这句可能在使唤她自己时才为 True，这一轮
        的提示词多一段、白名单多放行 `pet.self`。平时为 False，与改动前完全一致。

        `opts.music` 同理，由音乐扩展决定要不要放行（音乐卡逻辑上没关就算挂起，暂停、
        人在别的页面都算）。`state` 是环境信息（曲目 / 来源 / 在播），
        `candidates` 是这一轮允许点歌的原名清单；op 名永远不从前端来。
        扩展不存在时这些参数全部无效，行为与改动前一致。
        """
        opts = opts or PetChatOptions()
        text = " ".join((text or "").split())
        if not text:
            raise invalid_arg("说点什么再发")
        if len(text) > MAX_TEXT:
            raise invalid_arg(f"一次说短一点（{MAX_TEXT} 字以内）")
        with self._lock:
            # 快照：后台线程里再读 deque，下一句可能已经插队进来了
            turns = list(self._turns)
        job = {"id": uuid.uuid4().hex[:12], "status": "running",
               "result": None, "error": None}
        self._remember(job)
        quick = quick_intent(text, opts.theme)
        if quick is not None:                          # 能算出来的就别劳模型
            self._finish(job, result=quick)
            self._push(text, quick)
            return {"job_id": job["id"]}
        env = self._env(opts)
        threading.Thread(target=self._run, args=(job, text, turns, env),
                         daemon=True, name=f"garden-pet-{job['id']}").start()
        return {"job_id": job["id"]}

    def job(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise AppError(NOT_FOUND, "这句话已经翻篇了")
            return {"id": job["id"], "status": job["status"],
                    "result": job["result"], "error": job["error"]}

    def _remember(self, job: dict) -> None:
        with self._lock:
            self._jobs[job["id"]] = job
            if len(self._jobs) > JOBS_KEEP:
                for old in list(self._jobs)[: len(self._jobs) - JOBS_KEEP]:
                    self._jobs.pop(old, None)

    # ---------------- 一轮对话 ----------------
    def _extras(self, env: dict) -> tuple[bool, bool, dict, str]:
        """本轮放行的扩展 op 与提示词补充；两个开关都关时就是空集、空串。"""
        allow_self = bool(env.get("self"))
        allow_music = bool(env.get("music"))
        extra: dict = {}
        if allow_self:
            extra.update(SELF_ACTIONS)
        if allow_music:
            extra.update(self.music_caps.MUSIC_ACTIONS)
        note = ""
        if allow_music:
            note = self.music_caps.build_note(env.get("music_state"), env.get("music_candidates"),
                                             env.get("music_kind") or "", env.get("music_fragment") or "",
                                             focus=env.get("music_focus"))
        return allow_self, allow_music, extra, note

    def _parse(self, reply: dict, env: dict, extra: dict) -> dict:
        """模型回执过格式契约；音乐轮再过一遍候选白名单。"""
        miss = env.get("miss")
        parsed = parse_reply(reply.get("content") or "",
                             None if miss is None else miss["candidates"],
                             extra=extra or None,
                             known=self.known_extra or None,
                             allow_handoff=not env.get("local_only"))
        if env.get("music"):
            parsed = self.music_caps.finish(parsed, env.get("music_candidates"),
                                            env.get("music_kind") or "")
        return parsed

    def _run(self, job: dict, text: str, turns: list, env: dict) -> None:
        miss = env.get("miss")
        allow_self, allow_music, extra, note = self._extras(env)
        if env.get("local_only"):
            note = (note + "\n\n" if note else "") + LOCAL_ONLY_NOTE
        try:
            client = self.client_factory(self.credentials(), timeout=TIMEOUT, retries=1)
            messages = build_messages(_history_for(turns, allow_self, allow_music),
                                      text, env.get("theme") or "", miss,
                                      self_hint=allow_self, extra_note=note)
            reply = client.chat(messages, temperature=TEMPERATURE)
            parsed = self._parse(reply, env, extra)
            # 真机观测（R39 验证）：self/music=true 说明前端 HINT 认出「可能在使唤她 /
            # 音乐卡还挂着」，这一行能看到模型到底给没给扩展 op。raw 压平换行、截 300 字，
            # 免得一句多话把日志撑成好几行。
            logger.info("桌宠闲聊 [self=%s music=%s] raw=%s | act=%s handoff=%s",
                        allow_self, allow_music,
                        (reply.get("content") or "")[:300].replace("\n", "\\n"),
                        parsed.get("act"), parsed.get("handoff"))
        except AppError as exc:
            # 未配密钥 / 余额不足这类要原样透给用户，前端按 code 给不同文案
            self._finish(job, error=exc.to_dict())
            return
        except Exception as exc:                       # noqa: BLE001 - 兜底不让线程静默死
            logger.exception("桌宠闲聊失败：%s", exc)
            self._finish(job, error={"code": "AI_REQUEST_FAILED",
                                     "message": "走神啦，再喊我一次"})
            return
        self._finish(job, result=parsed)
        self._push(text, parsed)

    def _finish(self, job: dict, result=None, error=None) -> None:
        with self._lock:
            job["result"] = result
            job["error"] = error
            job["status"] = "error" if error else "done"

    def _push(self, question: str, reply: dict) -> None:
        """只记成功的一轮；历史里存她那行 JSON 原文，不存裸话术。

        23:47 实测：只存 `say` 时，模型从第二轮起就没完没了地「光说话不给 act」——
        历史里全是它自己那种示范，越聊越跑偏。存 JSON 等于把格式契约重新摆回它眼前。
        `handoff` 只在为 True 时记：那说明上一轮她把人领去工作台了，模型看见这个
        标记，下一轮才不会又假装自己能读能改。
        """
        record = {"say": reply.get("say"), "act": reply.get("act")}
        if reply.get("handoff"):
            record["handoff"] = True
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self._turns.append(("user", question))
            self._turns.append(("assistant", line))
