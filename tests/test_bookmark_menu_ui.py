"""收藏条目右键菜单与「收藏至」面板白条的静态护栏。

这几条不是行为测试（行为在 tools/_start_menu.js / tools/_browser_bm.js 的
假 DOM 冒烟里），而是钉住两个已经踩过的坑：

1. `.bfav-mgr` 漏写样式时会在 `.bfav` 的 flex column 里被拉成全宽的浏览器
   默认白底按钮——截图里那条白条。补上声明后仍可能被谁顺手删掉。
2. 行尾按钮一旦「先加回来救急」，右键菜单就退化成摆设；这里直接禁止
   `bm-more` / `bmw-more` 再出现在渲染代码里。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class TestWhiteBar(unittest.TestCase):
    """「打开收藏夹…」入口不能再退化成默认白底按钮。

    2026-11-24 面板搬进网页内部（`web/js/bm/save-panel.js` + `bm-panel.css`），
    白条的坑跟着搬家：`.bfav` 那套 flex column 没了，但 `.ffoot button` 只要漏写
    `background`，三个按钮照样退化成浏览器默认的白底方块——钉的东西不变，落点变了。
    """

    def test_收藏至卡片按钮有样式声明而不是浏览器默认按钮(self) -> None:
        css = _read("web/css/bm-panel.css")
        block = re.search(r"\.ffoot button\s*\{([^}]*)\}", css)
        self.assertIsNotNone(block, "bm-panel.css 里找不到 .ffoot button 规则")
        body = block.group(1)
        for decl in ("background:none", "font:inherit", "cursor:pointer", "padding:"):
            self.assertIn(decl, body)
        self.assertRegex(css, r"\.fmg\s*\{[^}]*color")

    def test_面板仍创建这个按钮而不是把它删掉(self) -> None:
        src = _read("web/js/bm/save-panel.js")
        self.assertIn("el('button', 'fmg', '收藏夹…')", src)


class TestOpenRoute(unittest.TestCase):
    """收藏条目「打开」必须交回宿主，不许再靠 window.open / target=_blank 裸奔。

    2026-11-24：内置浏览器里点收藏，WebView2 把新窗口请求交给系统，弹出独立浏览器
    窗口。统一改成 `reportBm({act:'open'})` → 应用页 → `hostOpen` → 内置浏览器新标签。
    """

    def test_浮层点条目交回宿主(self) -> None:
        src = _read("web/js/bm/panel.js")
        self.assertIn("send({ act: 'open', url: item.url })", src)
        self.assertNotIn("window.open(item.url", src)

    def test_应用页把_open_转给_hostOpen(self) -> None:
        src = _read("web/js/components/browser-bm.js")
        self.assertIn("act === 'open'", src)
        self.assertIn("window.hostOpen(url)", src)

    def test_起始页收藏行也走同一条桥(self) -> None:
        rows = _read("web/js/start/bmrows.js")
        self.assertIn("function openViaHost(url)", rows)
        self.assertIn("{ act: 'open', url: url }", rows)
        self.assertIn("addEventListener('auxclick'", rows)


class TestNoRowButtons(unittest.TestCase):
    """管理动作全在右键菜单里，条目旁不留按钮。"""

    def test_起始页收藏行不再渲染省略号按钮(self) -> None:
        src = _read("web/js/start/bmrows.js")
        self.assertNotIn("bm-more", src)
        self.assertNotIn("function more(", src)
        for kind in ("'文件夹操作'", "'收藏操作'"):
            self.assertNotIn(kind, src)

    def test_浏览器收藏小窗不再渲染更多按钮(self) -> None:
        src = _read("web/js/components/browser-bm.js")
        self.assertNotIn("bmw-more", src)
        self.assertNotIn("dataset.act = 'menu'", src)
        self.assertNotIn("更多操作", src)


class TestMenuWiring(unittest.TestCase):
    """右键菜单的收藏分支确实接上了。"""

    def test_收藏面板不再被菜单跳过(self) -> None:
        src = _read("web/js/start/menu.js")
        skip = re.search(r"var SKIP = '([^']*)'", src)
        self.assertIsNotNone(skip)
        self.assertNotIn(".bm-panel", skip.group(1))

    def test_menu_支持自带动作的菜单项与条目工厂(self) -> None:
        src = _read("web/js/start/menu.js")
        self.assertIn("setEntryMenu", src)
        self.assertIn("typeof it.run === 'function'", src)
        self.assertIn("bmKind", src)

    def test_收藏面板注册了条目菜单(self) -> None:
        src = _read("web/js/start/bookmarks.js")
        self.assertIn("M.factory({", src)
        self.assertIn("setEntryMenu(", src)
        menu = _read("web/js/start/bmmenu.js")
        self.assertIn("function folderItems(name, act)", menu)
        self.assertIn("function itemItems(name, act)", menu)
        self.assertIn("folderMoveTargets", _read("web/js/start/bmfolder.js"))
        self.assertIn("folder_move", _read("web/js/start/bookmarks.js"))
        self.assertIn("bmmove", src)   # 菜单的移动项打开选择器，不再逐目标铺开

    def test_文件夹查找必须闭包注入树而不是传裸函数(self) -> None:
        """bmmenu 的 ctx 契约是 folder(id)；F.folderOf 要 (tree, id)。

        2026-11-16 真浏览器取证：写成 `folder: F.folderOf` 后右键文件夹只弹
        12px 空菜单（白条），因为调用变成 folderOf('f1', undefined) → null。
        """
        src = _read("web/js/start/bookmarks.js")
        self.assertNotIn("folder: F.folderOf", src)
        self.assertIn("folder: function (id) { return F.folderOf(tree, id); }", src)

    def test_bmmenu_纯函数产出正确菜单项(self) -> None:
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数检查")
        code = (
            "const m = require(process.argv[1]);"
            "const f = m.folderItems('工作', {rename(){},remove(){},moveFolder(){}});"
            "const i = m.itemItems('MDN', {edit(){},move(){},remove(){}});"
            "process.stdout.write(JSON.stringify({f:f.map(x=>x.label||'--'),"
            "fdanger:f.filter(x=>x.danger).length,"
            "fmove:f.filter(x=>x.act==='bm-folder-move').length,"
            "i:i.map(x=>x.label||'--'),"
            "moves:i.filter(x=>x.act==='bm-move').length,"
            "targets:(m.walkFind([{type:'folder',id:'f1',children:["
            "{url:'https://a.example.com',name:'A'}]}], 'https://a.example.com',"
            "(n,p)=>{globalThis.hit=[n.name,p];}), globalThis.hit)}));"
        )
        result = subprocess.run([node, "-e", code, str(ROOT / "web/js/start/bmmenu.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertEqual(got["f"], ["工作", "--", "重命名…", "移动…", "--", "删除文件夹"])
        self.assertEqual(got["fdanger"], 1)
        self.assertEqual(got["fmove"], 1)          # 文件夹菜单只有一个移动入口
        self.assertEqual(got["i"], ["MDN", "--", "编辑 / 命名…", "移动…", "--", "删除收藏"])
        self.assertEqual(got["moves"], 1)          # 网址菜单同理，不再逐目标铺开
        self.assertEqual(got["targets"], ["A", "f1"])

    def test_factory的文件夹分支返回完整菜单而非空数组(self) -> None:
        """真浏览器那次白条的直接复现：裸传 folderOf 得到 []，闭包注入得到 5 项。"""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数检查")
        code = (
            "const m = require(process.argv[1]);"
            "const F = require(process.argv[2]);"
            "const tree = [{type:'folder',id:'f1',name:'测试',children:["
            "{url:'https://github.com/',name:'GitHub'}]}];"
            "const act = {rename(){},remove(){},edit(){},move(){},removeItem(){}};"
            "const base = {tree:()=>tree,"
            "renameFolder:act.rename,removeFolder:act.remove,editItem:act.edit,"
            "moveItem:act.move,removeItem:act.removeItem};"
            "const good = m.factory(Object.assign({},base,"
            "{folder:(id)=>F.folderOf(tree,id)}))('f1','folder');"
            "const bad = m.factory(Object.assign({},base,"
            "{folder:F.folderOf}))('f1','folder');"
            "process.stdout.write(JSON.stringify({labels:good.map(x=>x.label||'--'),"
            "danger:good.filter(x=>x.danger).length, badLen:bad.length}));"
        )
        result = subprocess.run(
            [node, "-e", code, str(ROOT / "web/js/start/bmmenu.js"),
             str(ROOT / "web/js/start/bmfolder.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertEqual(got["labels"], ["测试", "--", "重命名…", "移动…", "--", "删除文件夹"])
        self.assertEqual(got["danger"], 1)
        self.assertEqual(got["badLen"], 0)   # 旧写法确实产出空数组 = 白条

    def test_菜单只有一个移动入口且点击触发选择器(self) -> None:
        """右键菜单只留一项「移动…」，点它回调注入的 move（打开选择器），不直接写。"""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数检查")
        code = (
            "const m = require(process.argv[1]);"
            "let opened = 0;"
            "const items = m.folderItems('工作', {rename(){},remove(){},"
            "moveFolder(){opened++;}});"
            "const moves = items.filter(x => x.act === 'bm-folder-move');"
            "moves[0].run();"
            "process.stdout.write(JSON.stringify({labels:items.map(x=>x.label||'--'),"
            "moves:moves.map(x=>x.label), opened:opened}));"
        )
        result = subprocess.run([node, "-e", code, str(ROOT / "web/js/start/bmmenu.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertEqual(got["moves"], ["移动…"])
        self.assertEqual(got["opened"], 1)   # 点菜单项只打开选择器，落点由选择器回传
        self.assertNotIn("移动到「根目录」", got["labels"])   # 旧逐目标列表已撤

    def test_folderMoveTargets排除自己后代与超深(self) -> None:
        """与后端 _op_folder_move 同口径：自己 / 后代 / 当前父层 / 会超深的目标都禁掉。"""
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数检查")
        code = (
            "const F = require(process.argv[1]);"
            "const tree = [{type:'folder',id:'r',name:'根',children:["
            "{type:'folder',id:'a',name:'甲',children:["
            "{type:'folder',id:'a2',name:'甲子',children:[]}]},"
            "{type:'folder',id:'b',name:'乙',children:[]}]}];"
            "const t = F.folderMoveTargets(tree, 'a2', 'a');"
            "process.stdout.write(JSON.stringify(t.map(x=>[x.id,x.disabled])));"
        )
        result = subprocess.run([node, "-e", code, str(ROOT / "web/js/start/bmfolder.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = dict(json.loads(result.stdout))
        # 根层文件夹「甲」深度1，「乙」深度1；源 a2 子树高1；1+1=2 <= 3 都可用
        self.assertFalse(got[""])          # 根目录可用
        self.assertFalse(got["b"])         # 移到「乙」可用
        self.assertTrue(got["a2"])         # 自己禁用
        self.assertTrue(got["a"])          # 当前父层禁用

    def test_四个改动文件语法通过(self) -> None:
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 语法检查")
        files = [
            "web/js/start/menu.js",
            "web/js/start/bmrows.js",
            "web/js/start/bmmenu.js",
            "web/js/start/bmmove.js",
            "web/js/start/bookmarks.js",
            "web/js/components/browser-bm.js",
        ]
        for rel in files:
            result = subprocess.run([node, "--check", str(ROOT / rel)],
                                    capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, f"{rel}:\n{result.stderr}")


class TestMovePicker(unittest.TestCase):
    """「移动…」选择器的纯函数：禁选映射、祖先链搜索、可见行。"""

    def _node(self, code, *mods):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数检查")
        args = [node, "-e", code] + [str(ROOT / m) for m in mods]
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_bannedFromTargets_逐条禁选原因(self) -> None:
        """folderMoveTargets 的 disabled 翻成映射：自己/后代/当前层/超深各有原因。"""
        got = self._node(
            "const F=require(process.argv[1]),V=require(process.argv[2]);"
            "const tree=[{type:'folder',id:'r',name:'根',children:["
            "{type:'folder',id:'a',name:'甲',children:["
            "{type:'folder',id:'a2',name:'甲子',children:["
            "{type:'folder',id:'a3',name:'孙',children:[]}]}]},"
            "{type:'folder',id:'b',name:'乙',children:[]}]}];"
            "const t=F.folderMoveTargets(tree,'a','r');"
            "process.stdout.write(JSON.stringify(V.bannedFromTargets(t,'a','r')));",
            "web/js/start/bmfolder.js", "web/js/start/bmmove.js")
        self.assertEqual(got["a"], "不能移动到自身")       # 源
        self.assertEqual(got["r"], "已在此处")             # 当前父层
        self.assertEqual(got["a2"], "不能移动到自己的子级")
        self.assertEqual(got["a3"], "不能移动到自己的子级")
        self.assertEqual(got["b"], "移到此处会超过最大层级")

    def test_keepSet_命中项连同祖先链保留(self) -> None:
        got = self._node(
            "const V=require(process.argv[1]);"
            "const tree=[{type:'folder',id:'a',name:'甲',children:["
            "{type:'folder',id:'a2',name:'目标',children:[]}]},"
            "{type:'folder',id:'b',name:'乙',children:[]}];"
            "const k=V.keepSet(tree,'目标');"
            "process.stdout.write(JSON.stringify(Object.keys(k)));",
            "web/js/start/bmmove.js")
        self.assertIn("a", got)     # 祖先保留，否则命中行没有路径
        self.assertIn("a2", got)
        self.assertNotIn("b", got)

    def test_visibleRows_搜索时全展开且禁选带原因(self) -> None:
        got = self._node(
            "const V=require(process.argv[1]);"
            "const tree=[{type:'folder',id:'a',name:'甲',children:["
            "{type:'folder',id:'a2',name:'目标',children:[]}]}];"
            "const rows=V.visibleRows(tree,{query:'目标',banned:{a2:'不能移动到自身'},"
            "current:'',allowRoot:true,rootLabel:'根目录'});"
            "process.stdout.write(JSON.stringify(rows));",
            "web/js/start/bmmove.js")
        self.assertEqual(rows_names(got), ["根目录", "甲", "目标"])
        target = [r for r in got if r["id"] == "a2"][0]
        self.assertTrue(target["off"])
        self.assertEqual(target["why"], "不能移动到自身")
        self.assertEqual(got[0]["id"], None)   # 根行用 null 表示

    def test_根目录当前在根层时禁选(self) -> None:
        got = self._node(
            "const V=require(process.argv[1]);"
            "const rows=V.visibleRows([],{current:'',allowRoot:true,rootLabel:'根目录'});"
            "process.stdout.write(JSON.stringify(rows[0]));",
            "web/js/start/bmmove.js")
        self.assertTrue(got["off"])
        self.assertEqual(got["why"], "已在此处")

    def test_父层不是根时根目录可选(self) -> None:
        got = self._node(
            "const V=require(process.argv[1]);"
            "const rows=V.visibleRows([],{current:'f1',allowRoot:true,rootLabel:'根目录'});"
            "process.stdout.write(JSON.stringify(rows[0]));",
            "web/js/start/bmmove.js")
        self.assertFalse(got["off"])

    def test_submit先存回调再close(self) -> None:
        """真浏览器踩过的坑：close() 把 ctx 清空，之后再读 ctx.onPick 抛异常，
        表现为点了「移动到此处」卡片关了却没发写请求。回调必须先抄出来。"""
        src = _read("web/js/start/bmmove.js")
        body = src.split("function submit() {", 1)[1].split("}", 1)[0]
        self.assertLess(body.index("var done = ctx.onPick"), body.index("close()"),
                        "submit 必须在 close() 之前把 onPick 抄进局部变量")
        self.assertIn("done(to)", body)

    def test_选择器DOM未构建时安全no_op(self) -> None:
        """fromBookmark 在 build 之前调用只能静默返回，不能抛异常。"""
        got = self._node(
            "const V=require(process.argv[1]);"
            "let threw=false;"
            "try{V.fromBookmark({tree:[],kind:'item',node:{},onPick(){}});}catch(e){threw=true;}"
            "process.stdout.write(JSON.stringify({threw,open:V.isOpen()}));",
            "web/js/start/bmmove.js")
        self.assertFalse(got["threw"])
        self.assertFalse(got["open"])


class TestMenuDeleteArm(unittest.TestCase):
    """右键删除的两段式护栏：级联删文件夹不可逆，不能退化成一次点击直删。"""

    def test_危险项两段式门控在菜单层(self) -> None:
        src = _read("web/js/start/menu.js")
        self.assertIn("it.danger && armed !== i", src)
        self.assertIn("再点一次删除", src)
        self.assertIn("G.setTimeout(disarm, ARM_MS)", src)
        # 第一次命中后必须 return（不关菜单、不执行 run）
        hit = src.index("if (it.danger && armed !== i)")
        seg = src[hit:hit + 700]
        self.assertIn("return;", seg)
        self.assertLess(seg.index("return;"), seg.index("var id = target"))

    def test_关菜单时清除待确认状态(self) -> None:
        src = _read("web/js/start/menu.js")
        close = src.index("function close()")
        seg = src[close:close + 60]
        self.assertIn("disarm();", seg)

    def test_危险项文案由菜单层统一改写(self) -> None:
        # bmmenu 只标 danger（不写二次确认文案），避免两处各写一份口径
        menu_src = _read("web/js/start/menu.js")
        bm_src = _read("web/js/start/bmmenu.js")
        self.assertIn("row.textContent = '再点一次删除'", menu_src)
        self.assertNotIn("再点一次删除", bm_src)


def rows_names(rows):
    return [r["name"] for r in rows]


if __name__ == "__main__":
    unittest.main()
