"""浏览器封禁端口：系统分配的临时端口可能撞上，撞上时服务在跑、浏览器却打不开。

Chromium 的 `net/base/port_util.cc` 把一批端口列为 `kRestrictedPorts`，请求它们直接报
`ERR_UNSAFE_PORT`，界面上就是「嗯…无法访问此页面」。本机动态端口范围是 1024~15000
（`netsh int ipv4 show dynamicportrange tcp`：启动 1024 / 端口数 13977），里面就有
6566、6665-6669、6000、10080 —— 2026-11-11 实测启动分到 6566，整个花园打不开。

从 `http_server.py` 拆出：那边加完这张表会越过 300 行红线。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Chromium kRestrictedPorts（浏览器硬拦，不看服务端是否在听）
UNSAFE_PORTS = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79,
    87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137,
    139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540,
    548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049,
    3659, 4045, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080,
})


MAX_ATTEMPTS = 8                     # 换端口的上限：连续 8 次都撞封禁表的概率可以忽略


def bind_safe(server_cls, host: str, port: int, handler):
    """绑定监听端口；系统分到浏览器封禁端口就换一个（最多 MAX_ATTEMPTS 次）。

    只对「让系统分配」（port=0）生效：显式配置的端口不擅自改，只在日志里说清原因，
    免得把用户主动指定的端口偷偷换掉。返回已绑定的 server 实例。
    """
    for _ in range(MAX_ATTEMPTS):
        srv = server_cls((host, port), handler)
        assigned = srv.server_address[1]
        if assigned not in UNSAFE_PORTS:
            return srv
        if port:
            logger.warning("配置端口 %s 在浏览器封禁表内，浏览器会报 ERR_UNSAFE_PORT", assigned)
            return srv
        srv.server_close()                 # 先释放，再要一个新的临时端口
        logger.warning("系统分配到浏览器封禁端口 %s（ERR_UNSAFE_PORT），换一个", assigned)
    raise RuntimeError("连续 %s 次都分到浏览器封禁端口，请在配置里手动指定 http.port" % MAX_ATTEMPTS)
