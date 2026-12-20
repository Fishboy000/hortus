"""外部 agent 范围判定：读设置、展开子树、给出读写删闸门。

**不 import 园丁 / 不读 blocked**：外部入口与园丁在管理上独立。园丁那边有
计划 + 撤销兜底，这里直接写库，所以默认更保守：范围为空 = 全拒绝，覆盖和
删除各自有独立开关。

每次请求都从 `SettingsService.read()` 和当前节点列表重算：管理器保存后下一次
调用即生效，不用重启；783 个节点的展开成本可以忽略。
"""

from __future__ import annotations

import logging

from app.core.agent_scope import AGENT_DEFAULTS, expand, normalize_policy
from app.core.tree import build_index, path_text
from app.errors import (AGENT_DELETE_DENIED, AGENT_OUT_OF_SCOPE,
                        AGENT_OVERWRITE_DENIED, AGENT_SCOPE_ROOT, AppError)
from app.errors import invalid_arg

logger = logging.getLogger(__name__)


class AgentScope:
    def __init__(self, settings_service, node_service):
        self.settings = settings_service
        self.nodes = node_service

    # ---------------- 读策略 ----------------
    def policy(self) -> dict:
        raw = self.settings.read()["settings"].get("agent")
        try:
            return normalize_policy(raw)
        except AppError as exc:
            # 手改 / 旧库里的脏策略不能把入口打挂；失败即关闭，宁可多拒一次
            logger.warning("外部 agent 范围配置无效，按空范围处理：%s", exc.message)
            return dict(AGENT_DEFAULTS)

    def allowed(self) -> tuple[dict, set[int], set[int]]:
        policy = self.policy()
        read_ids, write_ids = expand(policy["scopes"], self.nodes.nodes.all())
        return policy, read_ids, write_ids

    def summary(self) -> dict:
        policy = self.policy()
        return {
            "roots": len(policy["scopes"]),
            "empty": not policy["scopes"],
            "allow_overwrite": policy["allow_overwrite"],
            "allow_delete": policy["allow_delete"],
        }

    def describe(self) -> list[dict]:
        """管理器用的范围行：名称/路径随节点实时取，节点没了标 invalid。

        不缓存名称：用户改名、移动后管理器下一次打开就该看到新位置；节点被删
        后 `valid=False`，保存时会被 `normalize_policy` 留下来，但接口已经 403。
        """
        policy = self.policy()
        nodes = self.nodes.nodes.all()
        index = build_index(nodes)
        out = []
        for row in policy["scopes"]:
            node = index.get(row["id"])
            out.append({
                "id": row["id"],
                "read": row["read"],
                "write": row["write"],
                "valid": node is not None,
                "name": node.name if node is not None else f"节点 {row['id']}",
                "type": node.type if node is not None else "",
                "path": path_text(index, row["id"]) if node is not None else "",
            })
        return out

    # ---------------- 判定 ----------------
    def readable(self, node_id) -> bool:
        if node_id is None:
            return False
        _, read_ids, _ = self.allowed()
        return int(node_id) in read_ids

    def writable(self, node_id) -> bool:
        if node_id is None:
            return False
        _, _, write_ids = self.allowed()
        return int(node_id) in write_ids

    def is_root(self, node_id) -> bool:
        if node_id is None:
            return False
        return any(row["id"] == int(node_id) for row in self.policy()["scopes"])

    def require_read(self, node_id) -> None:
        if not self.readable(node_id):
            raise _out_of_scope(node_id)

    def require_write(self, node_id) -> None:
        if not self.writable(node_id):
            raise _out_of_scope(node_id)

    def require_parent(self, parent_id) -> None:
        if parent_id is None:
            raise invalid_arg("外部 agent 写入必须在可写范围内指定 parent_id")
        self.require_write(parent_id)

    def require_overwrite(self, node_id) -> None:
        self.require_write(node_id)
        if not self.policy()["allow_overwrite"]:
            raise AppError(
                AGENT_OVERWRITE_DENIED,
                "外部 agent 的覆盖能力未开启；同名节点已存在，请换标题，"
                "或让用户在「设置 → 功能区 → 外部接入」里打开覆盖")

    def require_delete(self, node_id) -> None:
        self.require_write(node_id)
        if self.is_root(node_id):
            raise AppError(
                AGENT_SCOPE_ROOT,
                "这是外部 agent 的范围根节点，不能由外部删除；"
                "要收回权限，请在「设置 → 功能区 → 外部接入」里移除范围")
        if not self.policy()["allow_delete"]:
            raise AppError(
                AGENT_DELETE_DENIED,
                "外部 agent 的删除能力未开启（设置 → 功能区 → 外部接入）")

    def require_attachment_delete(self, node_id) -> None:
        """附件删除只要求「所属节点可写 + 删除总开关」，不套范围根禁删。

        范围根本身不能删，但根下面的附件可以清；否则根目录里拖进来的文件
        就永远只能留在那儿。
        """
        self.require_write(node_id)
        if not self.policy()["allow_delete"]:
            raise AppError(
                AGENT_DELETE_DENIED,
                "外部 agent 的删除能力未开启（设置 → 功能区 → 外部接入）")


def _out_of_scope(node_id) -> AppError:
    if node_id is None:
        return AppError(AGENT_OUT_OF_SCOPE,
                        "外部 agent 还没有设置可访问范围；"
                        "请先在「设置 → 功能区 → 外部接入」里添加范围")
    return AppError(AGENT_OUT_OF_SCOPE,
                    f"节点 {node_id} 不在外部 agent 的可访问范围内；"
                    "先用 tree 认路，或让用户调整范围")