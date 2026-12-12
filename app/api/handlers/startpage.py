"""起始页域接口。只做转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import envelope


class StartPageApi:
    def __init__(self, service):
        self.service = service

    @envelope
    def get(self, params: dict) -> dict:
        return self.service.read(rotate=params.get("rotate") is True)

    @envelope
    def update(self, params: dict) -> dict:
        # 导入走同一个 startpage_set 接口，只是多带一个 importing 标志：
        # 形状校验与「壁纸原件不在就回落纯色」都在 service.import_config 里，
        # 不带标志的普通设置路径语义一点不变。
        if params.get("importing"):
            return self.service.import_config(params.get("patch"))
        return self.service.update(params.get("patch"))

    @envelope
    def add_bookmark(self, params: dict) -> dict:
        # 内置浏览器「收藏当前页」：去重、上限、id 生成都在 service，这里只转发（R4）。
        return self.service.add_bookmark(params)

    @envelope
    def update_bookmark(self, params: dict) -> dict:
        # 收藏面板里改名称 / 换文件夹：一次读、一次写，不让前端整份写回。
        return self.service.update_bookmark(params)

    @envelope
    def remove_bookmark(self, params: dict) -> dict:
        # 取消收藏（幂等）：前端乐观更新失败回滚，重复删不该报错。
        return self.service.remove_bookmark(params)

    @envelope
    def batch_bookmarks(self, params: dict) -> dict:
        # 管理页的所有写操作（移动 / 批量删 / 分组增删改名排序 / 重排）走这一条：
        # 一次读、一次写，返回落盘后的完整列表，纯转发（R4）。
        return self.service.batch_bookmarks(params)
