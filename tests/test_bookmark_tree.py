"""收藏树形纯函数（core/bookmark_tree.py + core/bookmark_ops.py）的行为测试。

这一层不碰磁盘、不读配置：旧数据迁移、扁平投影、查找、文件夹增删改都在这两个
模块里算完。钉住四件事：

1. **迁移**：旧 `bookmarks[].group` 建同名文件夹并塞进去；顶层 `groups` 的空分组
   保留成空文件夹；无 group 的留根层；
2. **投影**：工具栏拿的扁平行必须带 `group`（路径）、`folderId`、`path` 三个字段；
3. **写操作**：按 id 或名字都能定位；找不到的移动目标要报错，找不到的条目要静默；
4. **不动入参**：ops 先深拷贝，调用方手里的原树不能被就地改掉。
"""

from __future__ import annotations

import unittest

from app.core import bookmark_ops as ops
from app.core import bookmark_tree as T


def icon(name, url, **extra):
    return {"name": name, "url": url, **extra}


def folder(name, children=(), **extra):
    return {"type": T.FOLDER, "name": name, "children": list(children), **extra}


def ids(nodes):
    return [node["id"] for node in nodes]


class TestNormalize(unittest.TestCase):
    """读侧：旧形状 → 树。"""

    def test_旧的group建成同名文件夹(self):
        tree = T.normalize([icon("MDN", "https://m.example.com", group="前端"),
                            icon("菜谱", "https://c.example.com")])
        self.assertEqual([node["type"] for node in tree], [T.FOLDER, T.ICON])
        self.assertEqual(tree[0]["name"], "前端")
        self.assertEqual(tree[0]["children"][0]["name"], "MDN")
        self.assertEqual(tree[1]["name"], "菜谱")

    def test_顶层groups的空分组也保留(self):
        tree = T.normalize([], ["阅读", "工作"])
        self.assertEqual([node["name"] for node in tree], ["阅读", "工作"])
        self.assertEqual([node["children"] for node in tree], [[], []])

    def test_树形输入原样保留(self):
        tree = T.normalize([folder("工作", [icon("A", "https://a.example.com")])])
        self.assertEqual(tree[0]["name"], "工作")
        self.assertEqual(tree[0]["children"][0]["type"], T.ICON)

    def test_同名根文件夹合并(self):
        tree = T.normalize([folder("工作", [icon("A", "https://a.example.com")]),
                            folder("工作", [icon("B", "https://b.example.com")])])
        self.assertEqual(len(tree), 1)
        self.assertEqual([row["name"] for row in tree[0]["children"]], ["A", "B"])

    def test_文件夹名去空格并截断(self):
        tree = T.normalize([], ["  " + "长" * 40 + "  "])
        self.assertEqual(tree[0]["name"], "长" * T.FOLDER_MAX)

    def test_只有空白的group等于没填(self):
        tree = T.normalize([icon("A", "https://a.example.com", group="   ")])
        self.assertEqual(tree[0]["type"], T.ICON)

    def test_非http条目被丢掉(self):
        tree = T.normalize([icon("脚本", "javascript:alert(1)"),
                            icon("好站点", "https://ok.example.com")])
        self.assertEqual([node["name"] for node in tree], ["好站点"])

    def test_重复id被改成唯一的(self):
        tree = T.normalize([icon("A", "https://a.example.com", id="same"),
                            icon("B", "https://b.example.com", id="same")])
        self.assertEqual(ids(tree), ["same", "same-2"])

    def test_嵌套层数封顶(self):
        deep = folder("四", [icon("X", "https://x.example.com")])
        for name in ("三", "二", "一"):
            deep = folder(name, [deep])
        tree = T.normalize([deep])
        depth, node = 0, tree[0]
        while node.get("type") == T.FOLDER:
            depth += 1
            node = node["children"][0] if node["children"] else {}
        self.assertEqual(depth, T.DEPTH_MAX)
        # 封顶不是把更深的站点丢掉：压到第 DEPTH_MAX 层，收藏还在
        self.assertEqual(node.get("name"), "X")
        self.assertEqual(T.count(tree), 1)

    def test_超层站点压平到第三层(self):
        deep = folder("四", [icon("X", "https://x.example.com"),
                             folder("五", [icon("Y", "https://y.example.com")])])
        tree = T.normalize([folder("一", [folder("二", [folder("三", [deep])])])])
        names = [row["name"] for row in T.flatten(tree)]
        self.assertEqual(names, ["X", "Y"])
        self.assertEqual(T.flatten(tree)[0]["group"], "一 / 二 / 三")

    def test_同层同名文件夹合并(self):
        tree = T.normalize([folder("工作", [icon("A", "https://a.example.com")]),
                            folder("工作", [icon("B", "https://b.example.com")])])
        self.assertEqual([node["name"] for node in tree], ["工作"])
        self.assertEqual([row["name"] for row in T.flatten(tree)], ["A", "B"])

    def test_重复网址只留第一条(self):
        tree = T.normalize([icon("一", "https://x.example.com/"),
                            folder("组", [icon("二", "http://X.example.com")])])
        self.assertEqual([row["name"] for row in T.flatten(tree)], ["一"])
        self.assertEqual(T.count(tree), 1)


class TestProjection(unittest.TestCase):
    """读形状：工具栏用的扁平行与计数。"""

    def setUp(self) -> None:
        self.tree = T.normalize([
            icon("A", "https://a.example.com", group="工作"),
            icon("B", "https://b.example.com", group="工作"),
            icon("C", "https://c.example.com"),
        ])

    def test_扁平行带路径与父id(self):
        rows = T.flatten(self.tree)
        first = rows[0]
        self.assertEqual(first["group"], "工作")
        self.assertEqual(first["path"], "工作 / A")
        self.assertEqual(first["folderId"], self.tree[0]["id"])

    def test_根层条目的group是空串(self):
        root = T.flatten(self.tree)[-1]
        self.assertEqual((root["group"], root["folderId"]), ("", ""))

    def test_嵌套路径用斜杠拼(self):
        tree = T.normalize([folder("工作", [folder("前端", [icon("A", "https://a.example.com")])])])
        row = T.flatten(tree)[0]
        self.assertEqual(row["group"], "工作 / 前端")
        self.assertEqual(row["path"], "工作 / 前端 / A")

    def test_计数只算站点不算文件夹(self):
        self.assertEqual(T.count(self.tree), 3)
        self.assertEqual(T.count_folders(self.tree), 1)

    def test_tops只回根层文件夹(self):
        self.assertEqual(T.tops(self.tree), ["工作"])

    def test_顶层名单只补缺的(self):
        T.ensure_folders(self.tree, ["工作", "阅读"])
        self.assertEqual(T.tops(self.tree), ["工作", "阅读"])
        self.assertEqual(self.tree[0]["children"][0]["name"], "A", "已有文件夹不该被清空")

    def test_按地址补收藏时间(self):
        stamps = {"//a.example.com/": 123}
        T.fill_stamps(self.tree, stamps)
        rows = T.flatten(self.tree)
        self.assertEqual(rows[0]["at"], 123)
        self.assertEqual(rows[1]["at"], 0)


class TestFind(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = T.normalize([
            icon("A", "https://a.example.com", group="工作"),
            icon("B", "https://b.example.com"),
        ])

    def test_按id与名字找文件夹(self):
        fid = self.tree[0]["id"]
        self.assertIs(T.find_folder(self.tree, fid), self.tree[0])
        self.assertIs(T.find_folder(self.tree, "工作"), self.tree[0])

    def test_按完整路径找嵌套文件夹(self):
        tree = T.normalize([folder("工作", [folder("前端", [icon("A", "https://a.example.com")])])])
        self.assertIsNotNone(T.find_folder(tree, "工作 / 前端"))

    def test_按地址找条目并能拿到父层(self):
        node, parent, siblings = T.locate(
            self.tree, lambda one: T.is_icon(one, "//a.example.com/"))
        self.assertEqual(node["name"], "A")
        self.assertEqual(parent["name"], "工作")
        self.assertIn(node, siblings)

    def test_根层条目没有父文件夹(self):
        node = T.find_icon(self.tree, "//b.example.com/")
        self.assertEqual(node["name"], "B")


class TestOps(unittest.TestCase):
    """写侧：把「改哪条」算清楚，入参树不动。"""

    def setUp(self) -> None:
        self.tree = T.normalize([
            icon("A", "https://a.example.com", group="工作"),
            icon("B", "https://b.example.com", group="工作"),
            icon("C", "https://c.example.com"),
        ])

    def test_add按名字放进去并建文件夹(self):
        tree, error = ops.add(self.tree, icon("D", "https://d.example.com"), {"group": "阅读"})
        self.assertEqual(error, "")
        self.assertEqual(T.tops(tree), ["工作", "阅读"])
        self.assertEqual(T.find_folder(tree, "阅读")["children"][0]["name"], "D")

    def test_add按id放进已有文件夹(self):
        fid = T.find_folder(self.tree, "工作")["id"]
        tree, error = ops.add(self.tree, icon("D", "https://d.example.com"), {"folder": fid})
        self.assertEqual(error, "")
        self.assertEqual(len(T.find_folder(tree, "工作")["children"]), 3)

    def test_add到不存在的文件夹报错(self):
        tree, error = ops.add(self.tree, icon("D", "https://d.example.com"), {"folder": "nope"})
        self.assertIn("文件夹", error)
        self.assertEqual(T.count(tree), 3)

    def test_update改名(self):
        tree, changed, item, error = ops.update(self.tree, "//a.example.com/", {"name": "A2"})
        self.assertEqual((changed, error), (True, ""))
        self.assertEqual(item["name"], "A2")
        self.assertEqual(T.find_folder(tree, "工作")["children"][0]["name"], "A2")

    def test_update移到另一个文件夹(self):
        fid = T.find_folder(self.tree, "工作")["id"]
        tree, changed, item, _ = ops.update(self.tree, "//c.example.com/", {"folder": fid})
        self.assertTrue(changed)
        self.assertEqual(T.flatten(tree)[-1]["group"], "工作")
        self.assertEqual(item["name"], "C")

    def test_update移到根层(self):
        tree, changed, _item, _ = ops.update(self.tree, "//a.example.com/", {"folder": ""})
        self.assertTrue(changed)
        self.assertIn("A", [row["name"] for row in tree if row["type"] == T.ICON])

    def test_update没改动不算changed(self):
        _tree, changed, item, error = ops.update(
            self.tree, "//a.example.com/", {"name": "A", "group": "工作"})
        self.assertEqual((changed, error), (False, ""))
        self.assertEqual(item["name"], "A")

    def test_update找不到条目静默(self):
        tree, changed, item, error = ops.update(self.tree, "//nope.example.com/", {"name": "X"})
        self.assertEqual((changed, item, error), (False, None, ""))
        self.assertEqual(T.count(tree), 3)

    def test_update_空名字不覆盖旧名(self):
        _tree, changed, item, _ = ops.update(self.tree, "//a.example.com/", {"name": "   "})
        self.assertFalse(changed)
        self.assertEqual(item["name"], "A")

    def test_remove按地址删并返回条数(self):
        tree, removed = ops.remove(self.tree, ["//a.example.com/", "//nope.example.com/"])
        self.assertEqual(removed, 1)
        self.assertEqual(T.count(tree), 2)

    def test_入参树不被就地修改(self):
        before = T.flatten(self.tree)
        ops.update(self.tree, "//a.example.com/", {"folder": ""})
        ops.remove(self.tree, ["//b.example.com/"])
        ops.add(self.tree, icon("D", "https://d.example.com"), {"group": "新"})
        self.assertEqual(T.flatten(self.tree), before)


class TestBatch(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = T.normalize([
            icon("A", "https://a.example.com", group="甲"),
            icon("B", "https://b.example.com", group="乙"),
            icon("C", "https://c.example.com"),
        ])
        self.limits = {"max_items": 1000, "group_max": T.FOLDER_MAX, "folder_max": 60}

    def run_op(self, **params):
        return ops.batch(self.tree, params, self.limits)

    def test_成功结果带error空串(self):
        result = self.run_op(op="folder_add", name="丙")
        self.assertEqual(result["error"], "")
        self.assertEqual(result["changed"], 1)
        self.assertIn("丙", result["groups"])

    def test_未知op报错(self):
        self.assertIn("不认识的", self.run_op(op="nuke")["error"])

    def test_move按组名(self):
        result = self.run_op(op="move", urls=["https://a.example.com/"], group="乙")
        self.assertEqual(result["changed"], 1)
        self.assertEqual(T.find_folder(result["bookmarks"], "乙")["children"][-1]["name"], "A")

    def test_move按文件夹id(self):
        fid = T.find_folder(self.tree, "甲")["id"]
        result = self.run_op(op="move", urls=["https://c.example.com/"], folder=fid)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(T.find_folder(result["bookmarks"], "甲")["children"][-1]["name"], "C")

    def test_move到不存在的文件夹报错(self):
        self.assertIn("文件夹", self.run_op(op="move", urls=["https://a.example.com/"],
                                            folder="nope")["error"])

    def test_move缺urls报错(self):
        self.assertIn("urls", self.run_op(op="move", group="甲")["error"])

    def test_remove批量(self):
        result = self.run_op(op="remove", urls=["https://a.example.com/", "https://c.example.com/"])
        self.assertEqual(result["changed"], 2)
        self.assertEqual(T.count(result["bookmarks"]), 1)

    def test_文件夹改名与旧组名别名都认(self):
        result = self.run_op(op="group_rename", group="甲", to="甲2")
        self.assertEqual(result["changed"], 1)
        self.assertEqual(T.tops(result["bookmarks"]), ["甲2", "乙"])

    def test_改名撞名合并(self):
        result = self.run_op(op="folder_rename", folder="甲", to="乙")
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(len(T.find_folder(result["bookmarks"], "乙")["children"]), 2)

    def test_删文件夹连里面的收藏一起删(self):
        result = self.run_op(op="folder_remove", folder="甲")
        self.assertEqual(result["changed"], 1)
        self.assertEqual(T.tops(result["bookmarks"]), ["乙"])
        self.assertNotIn("A", [row["name"] for row in T.flatten(result["bookmarks"])])

    def test_删母文件夹时子文件夹和收藏一起没(self):
        """用户 2026-11-17 报的 bug：旧口径只拆壳，子文件夹「独立」到上一层。"""
        tree = T.normalize([
            folder("母", [folder("子", [icon("孙", "https://s.example.com")]),
                          icon("女", "https://d.example.com")]),
            folder("邻", [icon("旁", "https://p.example.com")]),
        ])
        result = ops.batch(tree, {"op": "folder_remove", "folder": "母"}, self.limits)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["groups"], ["邻"])
        self.assertEqual([row["name"] for row in T.flatten(result["bookmarks"])], ["旁"])
        self.assertIsNone(T.find_folder(result["bookmarks"], "子"))
        # 入参树不能被就地改掉
        self.assertIsNotNone(T.find_folder(tree, "母"))

    def test_新增重名文件夹不算改动(self):
        self.assertEqual(self.run_op(op="folder_add", name="甲")["changed"], 0)

    def test_文件夹排序漏传的追加末尾(self):
        result = self.run_op(op="folder_order", names=["乙", "甲"])
        self.assertEqual(result["groups"], ["乙", "甲"])

    def test_文件夹移动到另一文件夹(self):
        result = self.run_op(op="folder_move", folder="甲", to="乙")
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["groups"], ["乙"])
        kids = T.find_folder(result["bookmarks"], "乙")["children"]
        self.assertEqual(kids[-1]["name"], "甲")          # 追加到目标末尾
        self.assertEqual([row["name"] for row in T.flatten(kids[-1]["children"])], ["A"])

    def test_文件夹移到根层(self):
        nested = T.normalize([folder("外", [folder("甲", [
            icon("A", "https://a.example.com")])])])
        result = ops.batch(nested, {"op": "folder_move", "folder": "甲", "to": ""},
                           self.limits)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["groups"], ["外", "甲"])
        self.assertIn("甲", result["groups"])

    def test_文件夹不能移进自己或后代(self):
        tree = T.normalize([folder("甲", [folder("乙", [icon("A", "https://a.example.com")])])])
        self.assertIn("自己", ops.batch(tree, {"op": "folder_move", "folder": "甲",
                                              "to": "甲"}, self.limits)["error"])
        self.assertIn("自己", ops.batch(tree, {"op": "folder_move", "folder": "甲",
                                              "to": "乙"}, self.limits)["error"])

    def test_文件夹移动超出深度上限被拒(self):
        # 甲→乙→丙 三层已满；把甲移进任意一层都会让甲的后代超过 DEPTH_MAX
        tree = T.normalize([folder("甲", [folder("乙", [folder("丙", [
            icon("A", "https://a.example.com")])])])])
        result = ops.batch(tree, {"op": "folder_move", "folder": "甲", "to": ""}, self.limits)
        # 甲已在根层 → 无改动（不算错误）
        self.assertEqual(result["changed"], 0)
        # 目标换成其它根层文件夹，甲子树高 3 + 目标深 1 = 4 > 3，应拒
        deep = T.normalize([folder("甲", [folder("乙", [folder("丙", [
            icon("A", "https://a.example.com")])])]), folder("目标", [])])
        result = ops.batch(deep, {"op": "folder_move", "folder": "甲", "to": "目标"},
                           self.limits)
        self.assertIn("太深", result["error"])

    def test_文件夹移动到同名层被拒(self):
        tree = T.normalize([folder("甲", []), folder("乙", [folder("甲", [])])])
        result = ops.batch(tree, {"op": "folder_move", "folder": "甲", "to": "乙"},
                           self.limits)
        self.assertIn("同名", result["error"])

    def test_文件夹移动不改原树(self):
        before = T.tops(self.tree)
        self.run_op(op="folder_move", folder="甲", to="乙")
        self.assertEqual(T.tops(self.tree), before)

    def test_重排只动同层站点(self):
        tree = T.normalize([icon("A", "https://a.example.com"),
                            icon("B", "https://b.example.com"),
                            icon("C", "https://c.example.com")])
        result = ops.batch(tree, {"op": "reorder",
                                  "urls": ["https://b.example.com/",
                                           "https://a.example.com/"]}, self.limits)
        self.assertEqual([row["name"] for row in T.flatten(result["bookmarks"])],
                         ["B", "A", "C"])


if __name__ == "__main__":
    unittest.main()
