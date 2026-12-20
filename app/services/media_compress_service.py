"""媒体压缩：默认生成副本；打开替换开关后，校验通过才原子替换原附件。

副本落到 CONFIG["compress_dir"]（data/compressed/），与只读的 legacy 附件目录隔离。
替换模式走同一条编码/解码链路，只是最后一步把产物写回附件原路径：先建硬链接回滚点、
再 os.replace、再校验体积与可解码性，任何一步失败都回滚，并同步改记录/正文引用/
附件索引。重活全在后台线程，短临界区才拿整库锁。

另一条入口是 adopt：副本模式下原件没动、压缩版还躺在 data/compressed/，用户事后
想「就按这份换掉」时直接搬回去，不再编码一次（省时间也省一次画质损耗）。
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from pathlib import Path
from typing import NamedTuple

from PIL import Image

from app.core import media_compress as mc
from app.data import media_encode as me
from app.data import media_swap as ms
from app.data.media_done import signature as file_sig
from app.data.media_probe import ffmpeg_exe, probe_image, probe_video
from app.data.media_tmp import sweep_stale
from app.errors import NOT_FOUND, AppError

logger = logging.getLogger(__name__)


class Job(NamedTuple):
    """一次压缩的输入输出路径与命令，打包传参避免方法签名超长。"""

    src: Path
    dst: Path
    tmp: Path
    cmd: list[str] | None = None


class Work(NamedTuple):
    """一条压缩任务的上下文：替换开关与进度回调都随任务走，不堆方法参数。"""

    src: Path
    name: str
    entry: dict
    replace: bool
    progress: object


class Swap(NamedTuple):
    """替换回滚所需的上下文。"""

    work: Work
    old_name: str
    target: Path
    renamed: bool


class Deps(NamedTuple):
    """装配层注入的写侧协作者；默认全空，纯副本模式不需要它们。"""

    maintenance: object = None
    renamer: object = None
    lock: object = None
    reveal: object = None              # 定位副本用的系统调用，services 不直接碰 platform


class Receipt(NamedTuple):
    """压缩回执，打包传参避免 _receipt 方法参数过长。"""

    path: Path
    name: str
    before: int
    after: int
    replaced: bool
    renamed: bool = False
    old_name: str = ""


def _noop(percent: int, phase: str) -> None:
    """没有前端时的空进度回调。"""
    return None


class MediaCompressService:
    """按附件 id 压一份副本；替换开关打开时校验通过后写回原路径。"""

    def __init__(self, attachments, out_dir: Path, done=None):
        self.attachments = attachments
        self.out_dir = Path(out_dir)
        self.done = done
        self.deps = Deps()
        # 启动时清一次：此刻不可能有本实例的任务在写，60 秒阈值只防「另一个实例正在压」。
        sweep_stale(self.out_dir, 60)

    def sweep_stale(self, max_age: float = 6 * 3600) -> int:
        """清掉上次异常退出留下的半成品；实现在 data 层，这里只留个入口给测试。"""
        return sweep_stale(self.out_dir, max_age)

    def with_deps(self, maintenance, renamer, lock, reveal=None) -> "MediaCompressService":
        """装配层挂写侧依赖。测试里不调用，就保持只读副本模式。"""
        self.deps = Deps(maintenance, renamer, lock, reveal)
        return self

    def compress(self, att_id: str, replace: bool = False, progress=None,
                 mode: str = mc.DEFAULT_MODE) -> dict:
        """压缩一个附件。入口先做全部门禁，避免对不支持/范围外的文件起进程。"""
        gate = self._gate(att_id)
        if isinstance(gate, str):
            return self._err(gate)
        path, name, entry = gate
        refusal = mc.done_refusal(self.done.hit(att_id, path) if self.done else None, replace)
        if refusal:
            return self._err(refusal)
        if not self._ensure_dir():
            return self._err("建输出目录失败")
        work = Work(path, name, entry, replace, progress or _noop)
        work.progress(5, "读取文件")
        if mc.media_kind(name) == "video":
            result = self._video(work, mc.mode_of(mode))
        else:
            result = self._image(work, mc.mode_of(mode))
        if self.done is not None:
            self.done.record(att_id, work.src, result)
        return result

    def adopt(self, att_id: str, progress=None) -> dict:
        """把之前压好的副本写回原件；不重新编码，只在盘上搬一次。

        为什么值得单独一个入口：副本模式下原件一直没动，用户当时不放心、事后想
        「就按这份换掉」——重新压一遍既费时，又白白再掉一次画质。这里复用的还是
        替换那条校验/回滚链路，只是喂进去的「产物」是现成副本而不是新编码的临时文件。
        """
        gate = self._gate(att_id, worth=False)     # 已压过的不再走「值不值得压」门槛
        if isinstance(gate, str):
            return self._err(gate)
        path, name, entry = gate
        ready = self._adopt_ready(att_id, path)
        if isinstance(ready, str):
            return self._err(ready)
        copy, before, after = ready
        note = progress or _noop
        note(10, "准备替换")
        work = Work(path, name, entry, True, note)
        staged = ms.stage(copy, path)              # 同盘硬链接，跨盘才真复制
        if staged is None:
            return self._err("无法把副本搬进附件目录（权限或磁盘空间不足）")
        result = self._replace(Job(path, copy, staged), work, (before, after))
        if not result.get("ok"):
            ms.discard(staged)
            return result
        # 内容已经在原件里了，别留两份；副本若带只读属性，普通 unlink 会抛，
        # 那会把一次成功的替换变成失败回执——所以也走 discard。
        ms.discard(copy)
        if self.done is not None:
            self.done.record(att_id, result.get("path") or path,
                             {"ok": True, "path": result.get("path"), "before": before,
                              "after": after, "replaced": True})
        note(100, "完成")
        return result

    def _adopt_ready(self, att_id: str, path: Path) -> str | tuple[Path, int, int]:
        """替身前置：有副本、原件没被改过、副本非空。返回原因或 (副本, 压前, 压后)。"""
        info = self.done.lookup(att_id) if self.done is not None else None
        copy = Path(str(info.get("copy") or "")) if info else None
        refusal = mc.adopt_refusal(info, bool(copy and copy.is_file()))
        if refusal:
            return refusal
        if info.get("sig") != file_sig(path):
            return "原件已经被改动过，这份副本对不上；建议重新压一次"
        before, after = self._size(path), self._size(copy)
        return (copy, before, after) if after > 0 else "副本是空文件，已放弃替换"

    def reveal_copy(self, att_id: str) -> dict:
        """在文件管理器里选中这份副本：副本在 data/compressed/，不该靠用户自己翻。"""
        info = self.done.lookup(att_id) if self.done is not None else None
        copy = Path(str(info.get("copy") or "")) if info else None
        if not copy or not copy.is_file():
            raise AppError(NOT_FOUND, "这个附件没有可定位的副本")
        if self.deps.reveal is None or not self.deps.reveal(copy):
            raise AppError(NOT_FOUND, "文件管理器没能打开这个目录")
        return {"path": str(copy), "name": copy.name}

    def _gate(self, att_id: str, worth: bool = True) -> str | tuple[Path, str, dict]:
        """后台线程也要读索引：这段短临界区加锁，长编码不持锁。"""
        with self._locked():
            return self._gate_locked(att_id, worth)

    def _gate_locked(self, att_id: str, worth: bool = True) -> str | tuple[Path, str, dict]:
        """校验入口：返回原因字符串（拒绝）或 (路径, 文件名, 记录)（放行）。"""
        entry = self.attachments.index_by_id().get(att_id)
        if entry is None:
            return "没有这个附件"
        path, state = self.attachments.file_for(att_id)
        if path is None or not path.is_file():
            return f"文件不在了（{state}）"
        name = str(entry.get("original_name") or "")
        if not mc.media_kind(name):
            return "只支持图片和视频"
        if worth:
            ok, why = mc.candidate(name, self._size(path))
            if not ok:
                return why
        return path, name, entry

    def _ensure_dir(self) -> bool:
        """临时文件写在输出目录里（同盘 os.replace 才原子），入口先建好目录。"""
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            return True
        except OSError:
            return False

    def _video(self, work: Work, mode: mc.Mode) -> dict:
        probe = probe_video(work.src)
        worth, why = mc.recommend("video", self._size(work.src), probe, mode.key)
        if not worth:
            return self._err(why)
        exe = ffmpeg_exe()
        if not exe:
            return self._err("没有可用的 ffmpeg（需安装 imageio-ffmpeg）")
        dst = ms.copy_target(self.out_dir, work.name, "mp4")
        tmp = ms.temp(dst)
        long_edge = max(int(probe.get("width") or 0), int(probe.get("height") or 0))
        job = Job(work.src, dst, tmp,
                  mc.video_cmd(exe, work.src, tmp, int(probe.get("kbps") or 0),
                               mode.key, long_edge))
        work.progress(12, "编码视频")
        return self._run_encode(job, work, probe.get("duration", 0))

    def _run_encode(self, job: Job, work: Work, duration: float) -> dict:
        """编码交给 data 层跑；这里按结果折回执，并保证临时文件不残留。"""
        ok, why = me.encode(job.cmd, job.tmp, duration,
                            lambda pct: work.progress(12 + int(pct * 0.78), "编码视频"),
                            mc.ENCODE_TIMEOUT)
        if not ok:
            job.tmp.unlink(missing_ok=True)
            return self._err(why)
        if not job.tmp.exists() or job.tmp.stat().st_size <= 0:
            job.tmp.unlink(missing_ok=True)
            return self._err("视频编码失败（没有产出）")
        work.progress(92, "写入文件")
        return self._done(job, work)

    def _image(self, work: Work, mode: mc.Mode) -> dict:
        dst = ms.copy_target(self.out_dir, work.name)
        tmp = ms.temp(dst)
        work.progress(20, "解码图片")
        try:
            with Image.open(work.src) as img:
                me.save_image(img, tmp, mode.key)
        except Exception as exc:                   # noqa: BLE001 - 坏图给可读原因
            tmp.unlink(missing_ok=True)
            logger.debug("图片压缩失败 %s：%s", work.src, exc)
            return self._err(f"图片读不了或写不出：{type(exc).__name__}")
        work.progress(82, "写入图片")
        return self._done(Job(work.src, dst, tmp), work)

    def _done(self, job: Job, work: Work) -> dict:
        """临时文件落位；副本变大会丢弃。替换模式单独走校验链路。"""
        before, after = self._size(job.src), self._size(job.tmp)
        if after >= before:
            job.tmp.unlink(missing_ok=True)
            return {"ok": False, "error": "副本没有变小，已丢弃（原件未动）"}
        if work.replace:
            return self._replace(job, work, (before, after))
        error = ms.commit(job.tmp, job.dst)
        if error:
            job.tmp.unlink(missing_ok=True)
            return self._err(f"写副本失败：{error}")
        return self._receipt(Receipt(job.dst, job.dst.name, before, after, False))

    def _replace(self, job: Job, work: Work, sizes: tuple[int, int]) -> dict:
        """替换原附件：先处理可能的后缀变化，再原子换内容并校验。"""
        if self.deps.maintenance is None or self.deps.lock is None:
            job.tmp.unlink(missing_ok=True)
            return self._err("替换模式未装配附件写服务")
        retarget = self._retarget(job, work)
        if isinstance(retarget, str):
            return self._err(retarget)
        target, renamed = retarget
        error = self._swap(job, Swap(work, work.name, target, renamed))
        if error:
            return self._err(error)
        with self._locked():
            if self.deps.maintenance is not None:
                self.deps.maintenance.rebuild()
        before, after = sizes
        return self._receipt(Receipt(target, target.name, before, after,
                                     True, renamed, work.name))

    def _retarget(self, job: Job, work: Work) -> str | tuple[Path, bool]:
        """视频后缀不是 mp4 时改名并同步记录；同格式直接原地替换。"""
        if mc.media_kind(work.name) != "video" or mc.suffix(work.name) == "mp4":
            return work.src, False
        wanted = work.src.with_name(f"{Path(work.name).stem}.mp4")
        if wanted.exists() and wanted.resolve() != work.src.resolve():
            job.tmp.unlink(missing_ok=True)
            return f"同目录已有 {wanted.name}，请先改名"
        moved = self._rename(work.entry.get("id") or "", wanted.name)
        if isinstance(moved, str):
            return moved
        target = work.src.with_name(moved.get("name") or wanted.name)
        return target, bool(moved.get("changed"))

    def _rename(self, att_id: str, name: str) -> dict | str:
        """改名 + 正文引用同步。没装配写侧依赖时明确拒绝替换。"""
        if self.deps.renamer is None or self.deps.lock is None:
            return "替换模式未装配附件写服务"
        try:
            with self.deps.lock:
                return self.deps.renamer(att_id, name)
        except Exception as exc:                      # noqa: BLE001 - 统一回可读原因
            logger.warning("替换前改名失败 %s：%s", att_id, exc)
            return f"改名失败：{type(exc).__name__}"

    def _swap(self, job: Job, swap: Swap) -> str:
        """回滚点 → 原子换内容 → 校验；失败就把原文件换回来。"""
        point = ms.point(swap.target)
        if point is None:
            ms.discard(job.tmp)
            return "无法建立回滚点（目标目录不支持硬链接）"
        flag = ms.readonly(swap.target)     # 删回滚点会摘掉同一 inode 的只读属性
        after = self._size(job.tmp)
        with self._locked():
            error = ms.commit(job.tmp, swap.target)
            if error:
                # 清理走 discard：回滚点是原件的硬链接，原件只读时它也只读，
                # 普通 unlink 会抛 WinError 5，把「替换失败」顶成一次崩溃。
                ms.discard(job.tmp)
                ms.discard(point)
                ms.set_readonly(swap.target, flag)   # 失败也要保住原件属性
                return f"替换原文件失败：{error}"
            if not self._verify(swap.work, swap.target, after):
                ms.restore(point, swap.target)
                self._restore_name(swap)
                return "替换后校验失败，已回滚到原文件"
        ms.discard(point)
        ms.set_readonly(swap.target, flag)
        return ""

    def _verify(self, work: Work, target: Path, size: int) -> bool:
        """体积一致 + 能解出头信息，两条都过才算替得干净。"""
        if self._size(target) != size:
            return False
        probe = probe_image(target) if mc.media_kind(work.name) == "image" \
            else probe_video(target)
        return bool(probe.get("width") or probe.get("codec"))

    def _restore_name(self, swap: Swap) -> None:
        """校验失败且之前改过名：把记录与正文引用一起改回去。"""
        if not swap.renamed or self.deps.renamer is None:
            return
        try:
            with self._locked():
                self.deps.renamer(swap.work.entry.get("id") or "", swap.old_name)
        except Exception as exc:                      # noqa: BLE001 - 回滚失败只记日志
            logger.warning("替换回滚改名失败：%s", exc)

    def _locked(self):
        return self.deps.lock if self.deps.lock is not None else nullcontext()

    def _receipt(self, r: Receipt) -> dict:
        """统一回执。替换模式多带 replaced / renamed / old_name 给前端提示。"""
        return {"ok": True, "path": str(r.path), "name": r.name, "before": r.before,
                "after": r.after, "ratio": round(r.after / r.before, 4),
                "saved": r.before - r.after, "overwrote": r.replaced,
                "replaced": r.replaced, "renamed": r.renamed, "old_name": r.old_name}

    @staticmethod
    def _size(path: Path) -> int:
        try:
            return path.stat().st_size
        except OSError:
            return 0

    @staticmethod
    def _err(reason: str) -> dict:
        return {"ok": False, "error": reason}
