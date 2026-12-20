"""媒体压缩口径：格式、阈值、ffmpeg 探测结果解析。纯函数，不碰文件。

为什么单独放 core：这些判断（什么该压、什么该跳过）决定工具行为，必须能被单测直接
钉住；把它们埋在 service 的 subprocess 调用里，就只能靠真机跑大文件才知道对不对。
服务层只负责「按这里的判断去调 ffmpeg / Pillow」。

关键取舍：10MB 以下视频不碰——库里那些 3MB 的 HEVC 是 QQ 二次压过的，
重编码只会变大（实测 3MB → CRF18 12.4MB）。低码率 + HEVC 同样跳过。
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple

IMG_SUFFIXES = frozenset({"jpg", "jpeg", "png", "webp", "bmp", "gif", "tif", "tiff"})
VID_SUFFIXES = frozenset({"mp4", "mov", "m4v", "mkv", "avi", "webm", "flv", "wmv"})

IMG_MIN_BYTES = 1 << 20           # 1MB 以下图片本来就不大
VID_MIN_BYTES = 10 << 20          # 10MB 以下视频多半已二次压缩
LOW_BITRATE_KBPS = 2500           # 2.5Mbps 以下重编码省不了多少，还会掉画质

# 下面三个常量保留给旧调用方（探针测试、脚本），档位表才是唯一口径来源
JPEG_QUALITY = 92                 # 实测 9.8MB → 3.5MB，PSNR 39.9dB（肉眼无损）
WEBP_QUALITY = 82
VIDEO_CRF = "18"                  # 实测手机原片 601MB → 约 41%，PSNR 52dB
VIDEO_PRESET = "veryfast"         # 压缩耗时与体积的折中，medium 慢一倍省得有限
VIDEO_CAP_RATIO = 0.6             # 输出视频码率上限 = 源码率 × 0.6。CRF18 只保证画质，
                                  # 不保证变小：MJPEG 老录像（24.3Mbps）实测压成 25.3Mbps，
                                  # 越大越亏；加 maxrate 后同一素材 60.4MB → 36.1MB。
VIDEO_CAP_MIN_KBPS = 800          # 源码率太低就不设上限，免得压成糊片
PROBE_TIMEOUT = 8                 # 探测单个文件的上限，卡住就当未知，不拖死扫描
ENCODE_TIMEOUT = 900              # 后台编码的整体上限（15 分钟），超时按失败回报


class Mode(NamedTuple):
    """一个压缩档位。范围全在这里，service 只按档位取参数，不再散着判断。

    long_edge 是「长边上限」，0 表示不缩放。缩放只做在体积优先档：
    附件放大看细节是刚需，默认档一旦降分辨率就等于毁素材。
    """

    key: str
    label: str
    crf: str
    cap: float                    # 输出码率上限 = 源码率 × cap
    long_edge: int                # 长边超过它就等比缩，0 = 不缩
    audio_k: int
    jpeg: int
    webp: int


MODES = {
    # 默认档就是 0.2.x 一直在用的口径，换成档位不改变既有行为
    "quality": Mode("quality", "画质优先", "18", 0.60, 0, 128, 92, 82),
    "balanced": Mode("balanced", "均衡", "22", 0.45, 0, 96, 86, 76),
    "small": Mode("small", "体积优先", "26", 0.30, 1920, 96, 80, 70),
}
DEFAULT_MODE = "quality"


def mode_of(key: str | None) -> Mode:
    """认不出就回默认档：前端传旧值 / 空值时不该把任务打回去。"""
    return MODES.get(str(key or "").strip().lower(), MODES[DEFAULT_MODE])


def scale_filter(mode: Mode, long_edge: int) -> str:
    """按长边等比缩到 mode.long_edge 以内；宽高都取偶数，x264 的 yuv420p 要求。

    横竖屏各写一遍表达式：ffmpeg 的 scale 里 -2 只能落在「自动算」的那一边，
    固定在宽或高会拉变形。
    """
    cap = mode.long_edge
    if not cap or long_edge <= cap:
        return ""
    even = f"2*trunc(min(iw,{cap})/2)"
    even_h = f"2*trunc(min(ih,{cap})/2)"
    return (f"scale=w='if(gte(iw,ih),{even},-2)':"
            f"h='if(gte(iw,ih),-2,{even_h})':flags=lanczos")


def video_cmd(exe: str, src, tmp, kbps: int = 0, mode: str = DEFAULT_MODE,
              long_edge: int = 0) -> list[str]:
    """拼 ffmpeg 命令行；放 core 是为了让「上限怎么算」能被单测直接钉住。

    -progress pipe:1 让编码过程吐出时间进度；-f mp4 补上 .tmp 后缀的容器。
    maxrate 是「保证变小」的那一手：CRF 只管画质不管体积，MJPEG 老录像按 CRF18
    重编码会比源还大（实测 24.3 → 25.3 Mbps）；给源码率打六折当上限后，同一素材
    20 秒切片 60.4MB → 36.1MB，CRF 在上限内仍按 18 走，画质优先、体积有底。
    """
    m = mode_of(mode)
    cmd = [exe, "-v", "error", "-y", "-nostats", "-progress", "pipe:1",
           "-i", os.fspath(src)]
    vf = scale_filter(m, long_edge)
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", VIDEO_PRESET, "-crf", m.crf]
    cap = int(kbps * m.cap)
    if cap >= VIDEO_CAP_MIN_KBPS:
        cmd += ["-maxrate", f"{cap}k", "-bufsize", f"{cap * 2}k"]
    cmd += ["-c:a", "aac", "-b:a", f"{m.audio_k}k", "-f", "mp4",
            "-movflags", "+faststart", os.fspath(tmp)]
    return cmd


def line_percent(line: str, duration: float) -> int | None:
    """ffmpeg 的 out_time_us/ms 都以微秒计；没有时长就返回 None 走不确定态。

    ffmpeg 还没产出带时间戳的帧时会打印 `out_time_us=N/A`，直接 float() 会抛
    ValueError，把整个后台任务带崩（真库上就是这么炸的）——读不动就跳过这一行。
    """
    if duration <= 0:
        return None
    for key in ("out_time_us=", "out_time_ms="):
        if not line.startswith(key):
            continue
        try:
            seconds = float(line[len(key):].strip()) / 1_000_000
        except ValueError:                     # N/A：这一帧还没有时间戳
            return None
        return int(max(0, min(100, seconds / duration * 100)))
    return None


class ScanItem(NamedTuple):
    """扫描快照：API 线程持锁解析好路径，后台只用这份快照，不碰 store。"""

    entry: dict
    path: object
    state: str


class ScanOptions(NamedTuple):
    """一次扫描的可选口径，打包传参避免 scan 方法参数越堆越多。"""

    limit: int = 200
    force: bool = False
    progress: object = None
    entries: object = None
    cache: object = None
    mode: str = DEFAULT_MODE


_RE_VIDEO = re.compile(r"Video:\s*(\w+)")
_RE_SIZE = re.compile(r"(\d{2,5})x(\d{2,5})")
_RE_BITRATE = re.compile(r"(\d+)\s*kb/s")
_RE_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def suffix(name: str) -> str:
    """文件名后缀，小写；无点返回空串。"""
    text = name or ""
    return text.rsplit(".", 1)[-1].lower() if "." in text else ""


def media_kind(name: str) -> str:
    """只认白名单后缀：image / video / 空。GIF/BMP/TIFF 归图片但输出仍保持原格式。"""
    ext = suffix(name)
    if ext in IMG_SUFFIXES:
        return "image"
    if ext in VID_SUFFIXES:
        return "video"
    return ""


def candidate(name: str, size: int) -> tuple[bool, str]:
    """扫描阶段的大小初筛。贵重的探测留给 preview，别对全库跑 ffmpeg。"""
    kind = media_kind(name)
    if not kind:
        return False, "不支持的格式"
    floor = IMG_MIN_BYTES if kind == "image" else VID_MIN_BYTES
    if size < floor:
        return (False, "体积小于 1MB，压缩收益微乎其微" if kind == "image"
                else "体积小于 10MB，多半已被压过，再压会变大")
    return True, ""


def parse_probe(stderr: str) -> dict:
    """把 `ffmpeg -i <file>` 的 stderr 解析成编码/分辨率/码率/时长。读不到就给空值。"""
    codec = _RE_VIDEO.search(stderr)
    size = _RE_SIZE.search(stderr)
    rate = _RE_BITRATE.search(stderr)
    dur = _RE_DURATION.search(stderr)
    seconds = 0.0
    if dur:
        seconds = (int(dur.group(1)) * 3600 + int(dur.group(2)) * 60
                   + float(dur.group(3)))
    return {
        "codec": codec.group(1).lower() if codec else "",
        "width": int(size.group(1)) if size else 0,
        "height": int(size.group(2)) if size else 0,
        "kbps": int(rate.group(1)) if rate else 0,
        "duration": round(seconds, 1),
    }


def recommend(kind: str, size: int, probe: dict,
              mode: str = DEFAULT_MODE) -> tuple[bool, str]:
    """探测后的最终判断：只压「压得动且不伤画质」的，其余明确告诉用户为什么跳过。"""
    if kind == "image":
        return _image_verdict(probe)
    return _video_verdict(size, probe, mode_of(mode))


def _image_verdict(probe: dict) -> tuple[bool, str]:
    """图片：Pillow 一定能给出尺寸，读不到就是坏图。"""
    if not (probe.get("width") and probe.get("height")):
        return False, "读不出图像信息"
    return True, "可压缩"


def _video_verdict(size: int, probe: dict, m: Mode) -> tuple[bool, str]:
    """视频：低码率的高效编码不碰、小文件不碰，其余给可压理由。

    例外是「体积优先」且这片子确实要降分辨率：那种情况下砍的是像素，
    跟码率高低无关，2 Mbps 的 4K 也照样值得缩——所以放行。
    """
    codec = (probe.get("codec") or "").lower()
    kbps = int(probe.get("kbps") or 0)
    if not codec:
        return False, "读不出视频编码"
    long_edge = max(int(probe.get("width") or 0), int(probe.get("height") or 0))
    will_scale = bool(scale_filter(m, long_edge))
    if _already_compact(codec, kbps, size) and not will_scale:
        return False, f"已是高效编码的低码率视频（{kbps} kb/s），重编码会变大"
    if codec == "mjpeg":
        return True, "MJPEG 几乎未压缩，收益极大"
    if will_scale:
        return True, f"可压，长边缩到 {m.long_edge}"
    return True, "可压缩"


def _already_compact(codec: str, kbps: int, size: int) -> bool:
    """已经压过的两类：10MB 以下，或 HEVC/H264 且码率偏低。"""
    if size < VID_MIN_BYTES:
        return True
    return codec in ("hevc", "h265", "h264", "avc1") and 0 < kbps < LOW_BITRATE_KBPS


# 预估保留比例（越小省得越多）。这是「排序用的经验值」，不是承诺值，所以宁可保守。
#
# 校准样本（同一套参数真压，保留比例 = 压后体积 / 源体积）：
#   · 1080p60 19.8Mbps 手机原片：画质 0.606 / 均衡 0.453 / 体积 0.309
#   · 1080p MJPEG 19Mbps 老录像：画质 0.617 / 体积 0.308
#   · 4K30 44Mbps 低运动量母版：画质 0.297 / 均衡 0.152 / 体积 0.0224
#   · JPEG q92/q86/q80：0.358 / 0.257 / 0.197
# 结论：高码率、正常运动量的片子，三档都被 maxrate 上限卡住，落在「上限 + 音频」
# 附近，跟 CRF 关系不大；只有低运动量素材才由 CRF 主导、压得比上限小得多。
# 预估按「上限」给——对多数素材准，对极端干净的 4K 会低估收益；宁可少报，不虚标。
_KEEP_LO = {"quality": 0.75, "balanced": 0.70, "small": 0.60}
# 缩放能额外省，但省多少取决于画面细节，只按像素比给一半折扣，其余当保守余量
_SCALE_CREDIT = 0.6
_IMAGE_KEEP = {"quality": 0.35, "balanced": 0.26, "small": 0.20}
_AUDIO_TAX = 0.02        # AAC 重编码的音频占比，上限只约束视频流
HI_KBPS = 8000


def ratio_for(kind: str, probe: dict, mode: str = DEFAULT_MODE) -> float:
    """体积预估的保留比例：给「先压谁」排序和面板数字用，不是承诺值。

    视频两条线：码率高的按 maxrate 上限估（实测 1080p60 三档分别落在 0.61/0.45/0.31）；
    码率低的（<8Mbps）上限基本不生效，CRF 重编码省得有限，给保守的 0.75/0.70/0.60。
    体积优先要缩分辨率时，再乘一个打折后的像素比——缩放确实能多省，但省多少看细节。
    """
    m = mode_of(mode)
    if kind == "image":
        return _IMAGE_KEEP[m.key]
    kbps = int(probe.get("kbps") or 0)
    if kbps and kbps < HI_KBPS:
        return _KEEP_LO[m.key]
    keep = m.cap + _AUDIO_TAX
    long_edge = max(int(probe.get("width") or 0), int(probe.get("height") or 0))
    if scale_filter(m, long_edge):
        pixel = (m.long_edge / long_edge) ** 2
        keep *= _SCALE_CREDIT + (1 - _SCALE_CREDIT) * pixel
    return round(min(1.0, keep), 4)


def done_refusal(info: dict | None, replace: bool) -> str:
    """已压过的直接拒绝：返回原因（空串 = 放行）。

    已有副本时仍放行「替换原件」——那是把原件本身变小，与再存一份副本不是同一件事；
    已经替换过的原件则两种模式都不再压，否则同一份片子会被越压越小、画质一路掉。
    """
    if not info:
        return ""
    if info.get("mode") == "replace":
        return "这个附件已经替换压缩过，不再重复压缩"
    if replace:
        return ""
    return "这个附件已经压过（副本已存在），不重复压一份"


def adopt_refusal(info: dict | None, copy_ok: bool) -> str:
    """能不能「拿已压副本替换原件」：返回原因（空串 = 放行）。

    副本模式下原件一直没动，压缩版躺在 data/compressed/ 里；用户当时没敢替换、
    事后改主意时，重压一遍既费时又白白多掉一次画质——直接拿那份现成的写回去。
    副本被删掉就不再放行（台账下轮扫描会自然失效，附件重新回到候选里）。
    """
    if not info:
        return "没有这个附件的压缩记录，先压一份副本"
    if info.get("mode") == "replace":
        return "原件已经是压缩版了，不用再替换"
    if not copy_ok:
        return "副本文件不在了（可能被手动删过），重新扫描后会再次推荐"
    return ""
