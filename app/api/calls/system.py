"""登录、设置、界面状态、窗口控制与探活：API 方法按域拆在这里。

没有 import、没有状态——每个方法只把参数交给对应 handler，统一信封由 handler 返回。
窗口控制靠 bridge 模块级 _control，这里不持有引用。
"""

from __future__ import annotations


class SystemCalls:
    # ---------------- 登录门禁 ----------------
    # 口令比对只在 Python 侧做；前端拿到的永远只是 accepted 布尔值
    def auth_check(self, params: dict | None = None) -> dict:
        return self._auth.check(params or {})

    def auth_background(self, params: dict | None = None) -> dict:
        return self._auth.background(params or {})

    # 设置页「登录」：只读状态和两项写入都留在 auth 域，不混进 settings 白名单
    def auth_status(self, params: dict | None = None) -> dict:
        return self._auth.status(params or {})

    def auth_change_password(self, params: dict | None = None) -> dict:
        return self._auth.change_password(params or {})

    def auth_set_background(self, params: dict | None = None) -> dict:
        return self._auth.set_background(params or {})

    def auth_set_disabled(self, params: dict | None = None) -> dict:
        return self._auth.set_disabled(params or {})

    # ---------------- 设置 ----------------
    # patch 走白名单：不在 settings_service.WRITABLE 里的键会被拒绝，不污染 garden.json
    def settings_get(self, params: dict | None = None) -> dict:
        return self._settings.get(params or {})

    def settings_set(self, params: dict | None = None) -> dict:
        return self._settings.update(params or {})

    # ---------------- 浏览器起始页（壁纸 / 图标 / 收藏夹） ----------------
    # 数据在 data/startpage.json，独立于 settings：见 data/startpage_store.py 的理由
    def startpage_get(self, params: dict | None = None) -> dict:
        return self._startpage.get(params or {})

    def startpage_set(self, params: dict | None = None) -> dict:
        return self._startpage.update(params or {})

    def startpage_bookmark_add(self, params: dict | None = None) -> dict:
        # 内置浏览器工具栏「收藏当前页」：地址判重在后端做，重复点不会多出一条。
        return self._startpage.add_bookmark(params or {})

    def startpage_bookmark_update(self, params: dict | None = None) -> dict:
        # 内置浏览器的「已收藏」面板：改名称 / 换文件夹，按 url 定位那一条。
        return self._startpage.update_bookmark(params or {})

    def startpage_bookmark_remove(self, params: dict | None = None) -> dict:
        # 取消收藏：幂等，前端乐观更新失败时回滚。
        return self._startpage.remove_bookmark(params or {})

    def startpage_bookmark_batch(self, params: dict | None = None) -> dict:
        # 收藏管理页的批量写：移动 / 删除 / 分组增删改名排序 / 重排，一次读一次写。
        return self._startpage.batch_bookmarks(params or {})

    # ---------------- 浏览器历史（data/browser_history.json） ----------------
    def browser_history_get(self, params: dict | None = None) -> dict:
        return self._browser_history.get(params or {})

    def browser_history_add(self, params: dict | None = None) -> dict:
        # 应用页在「加载完成 + 驻留 1 秒」后上报；合并、过滤与清理都在 service。
        return self._browser_history.add(params or {})

    def browser_history_remove(self, params: dict | None = None) -> dict:
        return self._browser_history.remove(params or {})

    def browser_history_clear(self, params: dict | None = None) -> dict:
        return self._browser_history.clear(params or {})


    # ---------------- UI 状态（右栏折叠 / rail 配置等界面偏好） ----------------
    def ui_state_get(self, params: dict | None = None) -> dict:
        return self._uistate.get(params or {})

    def ui_state_set(self, params: dict | None = None) -> dict:
        return self._uistate.update(params or {})

    # ---------------- 窗口控制（frameless 壳专用；浏览器模式返回 NO_WINDOW） ----------------
    def win_get_rect(self, params: dict | None = None) -> dict:
        return self._win(lambda c: c.rect())

    def win_move(self, params: dict | None = None) -> dict:
        p = params or {}
        return self._win(lambda c: c.move(int(p.get("x", 0)), int(p.get("y", 0))))

    def win_set_rect(self, params: dict | None = None) -> dict:
        p = params or {}
        return self._win(lambda c: c.set_rect(int(p.get("x", 0)), int(p.get("y", 0)),
                                              int(p.get("w", 0)), int(p.get("h", 0))))

    def win_minimize(self, params: dict | None = None) -> dict:
        return self._win(lambda c: c.minimize())

    def win_toggle_max(self, params: dict | None = None) -> dict:
        return self._win(lambda c: c.toggle_max())

    def win_close(self, params: dict | None = None) -> dict:
        return self._win(lambda c: c.close())

    # ---------------- 知识库统计（web/ext/stats 那一页） ----------------
    # 只读聚合，整份算完一次返回；前端不拿正文，也算不出第二套口径
    def stats_kb(self, params: dict | None = None) -> dict:
        return self._stats.kb(params or {})

    def ping(self, params: dict | None = None) -> dict:
        return {"ok": True, "data": "pong"}
