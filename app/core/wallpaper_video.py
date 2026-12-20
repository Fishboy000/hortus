"""起始页壁纸视频的口径：什么时候该重编码、编成什么样。纯函数，不碰文件。

为什么单独一套参数：壁纸是「铺在背后、一直循环」的画面，目标不是保画质，而是
别让 GPU 一直解 4K。2026 年 12 月用户那块 4K 壁纸（4000×2250 / 43.9 Mbps /
128.9 MB）把 WebView2 的 GPU 进程顶到 840 MB，机器上别的事都变慢；而画面上
盖着一层 35% 暗度 + 可能还有模糊，1080p 与 4K 肉眼分不出。

所以这里的规则比附件压缩激进、也更死板：
- 长边超过 1920 一律缩到 1920（没有「画质优先」这一档，壁纸不需要）；
- 码率超过 5 Mbps 一律按 4 Mbps 上限重编（循环播放，省的是持续的显存与带宽）；
- 非 H.264 统一转 H.264：WebView2 不带 HEVC 解码，VP9/AV1 多半走软解，更费电；
- 声音整条丢掉（`-an`）：壁纸是 muted 的，音频流只会白解一份。

认不出编码 / 尺寸的（探测失败）一律不碰——宁可让那张片子按原样跑，也不能把
用户刚传上来的壁纸转坏。
"""

from __future__ import annotations

import os

from app.core.media_compress import Mode, scale_filter

# 壁纸不需要超过 1080p：4K 母版铺满 2K 屏也是被缩着放的，留 4K 只是让 GPU 多干活
WALL_LONG_EDGE = 1920
# 「码率偏高」的门槛与输出上限。5 Mbps 是 1080p30 的高质量档；壁纸循环播放，
# 4 Mbps 已经够清楚（原 44 Mbps 那张压完 1.5 MB / 30 秒仍看不出差别）。
WALL_MAX_KBPS = 5000
WALL_CAP_KBPS = 4000
WALL_CRF = "23"
WALL_PRESET = "veryfast"

# 只借用档位表里的长边缩放口径（`scale_filter`），其余参数由本模块自己定；
# cap 字段在这条路上不参与计算，填 1.0 是明示「不按源码率打折」。
WALL_MODE = Mode("wall", "壁纸", WALL_CRF, 1.0, WALL_LONG_EDGE, 96, 92, 82)

# 能被 WebView2 直接硬解的编码；其余（hevc / vp9 / av1 / mjpeg …）统一转掉
NATIVE_CODECS = frozenset({"h264", "avc1"})


def should_shrink(probe: dict) -> tuple[bool, str]:
    """要不要重编码：返回 (是否, 原因)。原因同时用于日志与单测断言。"""
    codec = str(probe.get("codec") or "").lower()
    width = int(probe.get("width") or 0)
    height = int(probe.get("height") or 0)
    kbps = int(probe.get("kbps") or 0)
    if min(width, height) <= 0:
        return False, "读不出视频信息，原样保留"
    if not codec:
        return False, "读不出视频信息，原样保留"
    long_edge = max(width, height)
    if long_edge > WALL_LONG_EDGE:
        return True, f"{width}×{height} 超过 1080p，长边缩到 {WALL_LONG_EDGE}"
    if codec not in NATIVE_CODECS:
        return True, f"{codec} 不是 H.264，转成硬解更省电"
    if kbps > WALL_MAX_KBPS:
        return True, f"码率 {kbps} kb/s 超过 {WALL_MAX_KBPS}，压到 {WALL_CAP_KBPS} 上限"
    return False, "已是 1080p 的 H.264，不用动"


def encode_cmd(exe: str, src, tmp, long_edge: int = 0) -> list[str]:
    """拼壁纸转码的 ffmpeg 命令行。

    `-progress pipe:1` 是为了让调用方还能按超时杀进程（没有输出时 `_pump` 会
    一直等进程结束，900 秒的上限就形同虚设）；进度本身没人看，回调传空函数。
    """
    cmd = [exe, "-v", "error", "-y", "-nostats", "-progress", "pipe:1",
           "-i", os.fspath(src)]
    vf = scale_filter(WALL_MODE, long_edge)
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", WALL_PRESET, "-crf", WALL_CRF,
            "-maxrate", f"{WALL_CAP_KBPS}k", "-bufsize", f"{WALL_CAP_KBPS * 2}k",
            "-pix_fmt", "yuv420p", "-an",
            "-movflags", "+faststart", "-f", "mp4", os.fspath(tmp)]
    return cmd