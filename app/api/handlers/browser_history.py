"""浏览器历史域接口。只做转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope


class BrowserHistoryApi:
    def __init__(self, service):
        self.service = service

    @envelope
    def get(self, params: dict) -> dict:
        # 历史面板一次读全量（上限 200 条），过滤与分组在前端做，翻页没有意义。
        return self.service.read()

    @envelope
    def add(self, params: dict) -> dict:
        # 应用页在「加载完成 + 驻留 1 秒」之后才上报；去重与上限在 service。
        return self.service.add(params)

    @envelope
    def remove(self, params: dict) -> dict:
        # 单条删除，幂等：另一窗口已经删掉时回 removed=False，不报错。
        return self.service.remove(params)

    @envelope
    def clear(self, params: dict) -> dict:
        # 按时间段清空（hour / day / week / all），全清不在这里做二次确认——
        # 那是前端的两段式，接口层只认「已经确认过的请求」。
        return self.service.clear(params)
