"""给外部 agent 用的小工具：读写删都走本机 `/agent/*` 接口。

设计口径：
    只当客户端——库的读写、判重、落盘、索引全部在软件进程里完成。工具自己不打开
    也不解析 garden.json / contents，碰库就会绕开单实例互斥与派生索引。

    地址从单实例标记读（GARDEN_HOME 时读自己的 .runtime），口令从 data/ 读
    （见 app/platform/agent_token.py）；两处都不写死端口。

    默认输出给人看；加 `--json` 输出完整信封，给 agent 解析。

用法：
    python tools/garden_cli.py ping
    python tools/garden_cli.py tree                       # 顶层目录（默认只列目录、2 层）
    python tools/garden_cli.py tree --path "草稿箱/2026-12" --depth 3
    python tools/garden_cli.py tree --under 650 --all     # --all 连笔记一起列
    python tools/garden_cli.py find --path "草稿箱/2026-12"   # 只要那个 id
    python tools/garden_cli.py cat --node 1134            # 读正文（只读）
    python tools/garden_cli.py cat --path "草稿箱/今天的点（待整理）"
    python tools/garden_cli.py note --title "标题" --file draft.md --parent 650 [--tags 标签A,标签B]
    python tools/garden_cli.py note --title "标题" --content -          # 从标准输入读正文
    python tools/garden_cli.py note --title "新目录" --type folder      # 建目录（目录也能带正文）
    python tools/garden_cli.py attach --node 1143 --file "D:/x.pdf" [--name "落地名.pdf"]
    python tools/garden_cli.py rm --node 1152            # 只看会删什么（软删进回收站）
    python tools/garden_cli.py rm --path "草稿箱/旧稿" --yes   # 真删
    python tools/garden_cli.py trash                     # 回收站里有什么（只读）
    python tools/garden_cli.py ls --node 1143            # 该节点名下的附件（认 id）
    python tools/garden_cli.py detach --id att_xxx --yes  # 删附件（进系统回收站）

服务没开时先跑：`python main.py --no-open`（只起服务、不弹界面）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import data_path                       # noqa: E402
from app.platform import agent_token                   # noqa: E402

TIMEOUT = 60.0                                          # 导附件要跑一次对账，放宽到 60s
INDEX_HTML = "/index.html"


# ---------------- 发现：地址与口令 ----------------
def instance_file() -> Path:
    home = os.environ.get("GARDEN_HOME")
    if home:
        return Path(home) / ".runtime" / "instance.json"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "DigitalGardenV2" / "instance.json"


def base_url(override: str = "") -> str:
    if override:
        return override.rstrip("/").removesuffix(INDEX_HTML)
    try:
        info = json.loads(instance_file().read_text("utf-8"))
        url = str(info["url"])
    except FileNotFoundError as exc:
        raise SystemExit(f"没找到运行中的实例（{instance_file()}）。\n"
                         f"先启动服务：python main.py --no-open") from exc
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"单实例标记不可读（{instance_file()}）：{exc}") from exc
    return url.rstrip("/").removesuffix(INDEX_HTML)


def token() -> str:
    path = data_path("agent_token_json")
    if not path.exists():
        raise SystemExit(f"口令文件不存在：{path}\n"
                         f"启动一次软件后会自动生成；也可直接调接口让它现场生成。")
    return agent_token.ensure()


# ---------------- 传输 ----------------
def call(base: str, name: str, params: dict) -> dict:
    body = json.dumps(params, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/agent/{name}", data=body, method="POST",
        headers={"Content-Type": "application/json", agent_token.HEADER: token()})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:              # 401/403/404 也是信封
        raw = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(raw)
        except ValueError:
            raise SystemExit(f"服务返回 {exc.code}：{raw[:300]}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"连不上 {base}：{exc.reason}\n"
                         f"服务可能在重启，或还没启动（python main.py --no-open）") from exc


# ---------------- 展示 ----------------
def _fail(payload: dict) -> bool:
    if payload.get("ok"):
        return False
    err = payload.get("error") or {}
    print(f"错误 [{err.get('code', '?')}] {err.get('message', '')}", file=sys.stderr)
    return True


def _walk(items: list, depth: int = 0) -> None:
    for item in items:
        mark = "▸" if item.get("type") == "folder" else "·"
        line = f"{'  ' * depth}{mark} {item.get('name')}  #{item.get('id')}"
        if item.get("via") == "ref":
            line += "  [引用]"
        if item.get("writable"):
            line += "  [可写]"
        if item.get("children_count"):
            line += f"  子 {item['children_count']}（笔记 {item.get('notes_count') or 0}）"
        if item.get("has_more"):
            line += "  …"                        # 层数用完了，下面还有
        print(line)
        _walk(item.get("children") or [], depth + 1)


# ---------------- 动作 ----------------
def cmd_ping(args, base: str) -> int:
    payload = call(base, "agent_ping", {})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    print(f"服务在线：{base}")
    print(f"节点 {d['nodes']} 个 · 有正文 {d['content_nodes']} 篇 · "
          f"正文记录 {d['content_records']} 条 · 附件 {d['attachments']} 个")
    scope = d.get("scope")
    if scope is not None:
        if scope.get("empty"):
            print("范围：空 —— 外部 Agent 现在读不到、也写不进任何节点")
        else:
            print(f"范围：{scope.get('roots', 0)} 个根 · "
                  f"覆盖 {'开' if scope.get('allow_overwrite') else '关'} · "
                  f"删除 {'开' if scope.get('allow_delete') else '关'}")
    return 0


def cmd_tree(args, base: str) -> int:
    payload = call(base, "agent_tree", {
        "under": args.under, "path": args.path,
        "depth": max(1, args.depth), "folders_only": not args.all})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    parent = d.get("parent")
    if parent:
        print(f"位置：{parent['path']}  #{parent['id']}")
    elif d.get("scope") is not None:
        print("位置：范围合成根（只显示外部 Agent 已获授权的根）")
    else:
        print("位置：根目录")
    if d.get("scope", {}).get("empty"):
        print("范围为空：外部 Agent 现在读不到、也写不进任何节点。")
    scope = "只列目录" if d.get("folders_only") else "含笔记"
    print(f"该处共 {d['total']} 个后代，本次显示 {d['shown']} 个"
          f"（depth={d['depth']}，{scope}）")
    _walk(d["items"])
    if d.get("cut"):
        print("（还有没展开的部分，加大 --depth 再往下看）")
    return 0


def cmd_find(args, base: str) -> int:
    payload = call(base, "agent_tree", {"path": args.path, "depth": 1, "folders_only": False})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    parent = d.get("parent")
    if parent is None:
        if d.get("scope") is not None:
            print("定位到范围合成根；外部 Agent 可访问的根：")
            _walk(d["items"])
            return 0
        print("定位到根目录（根没有节点 id；要写顶层就别传 --parent）")
        return 0
    print(f"{parent['path']}  #{parent['id']}（{parent['type']}）")
    items = d["items"]
    print(f"下面有 {d['total']} 个后代，直接子项 {len(items)} 个：")
    _walk(items[:20])
    if len(items) > 20:
        print(f"… 还有 {len(items) - 20} 个；看全用 tree --under {parent['id']} --all")
    return 0


def cmd_cat(args, base: str) -> int:
    node_id = args.node
    if node_id is None:
        node_id = _resolve_path(base, args.path)
        if node_id is None:
            return 1
    payload = call(base, "nodes_get", {"id": node_id})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    if d.get("locked"):
        print("正文已加密，需在软件里解锁后读取。", file=sys.stderr)
        return 1
    text = d.get("content") or ""
    sys.stdout.write(text)
    return 0


def cmd_note(args, base: str) -> int:
    if args.content is not None and args.file:
        print("--content 与 --file 只能给一个", file=sys.stderr)
        return 2
    text = args.content if args.content is not None else ""
    if text == "-":
        text = sys.stdin.read()
    if args.file:
        try:
            text = Path(args.file).read_text("utf-8")
        except OSError as exc:
            print(f"读不到 {args.file}：{exc}", file=sys.stderr)
            return 2
    payload = call(base, "notes_upsert", {
        "name": args.title, "content": text, "type": args.type,
        "parent_id": args.parent, "tags": args.tags.split(",") if args.tags else [],
        "reuse": args.reuse})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    verb = "已改写" if d.get("reused") else "已新建"
    print(f"{verb}：{d['path']}  #{d['id']}（{d['content_len']} 字）")
    return 0


def cmd_attach(args, base: str) -> int:
    src = Path(args.file)
    if not src.is_file():
        print(f"不是文件：{src}", file=sys.stderr)
        return 2
    payload = call(base, "notes_attach", {
        "node_id": args.node, "source": str(src.resolve()), "name": args.name})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    print(f"已导入：{d['name']} → {d['rel']}  #{d['id']}")
    return 0


def _resolve_path(base: str, text: str) -> int | None:
    """删之前把路径换成 id；报错已由 _fail 打出来，这里只回 None。"""
    payload = call(base, "agent_tree", {"path": text, "depth": 1, "folders_only": False})
    if _fail(payload):
        return None
    parent = payload["data"].get("parent")
    if parent is None:
        print("这个路径落在根目录上，没有可删的节点 id", file=sys.stderr)
        return None
    return int(parent["id"])


def cmd_rm(args, base: str) -> int:
    node_id = args.node
    if node_id is None:
        node_id = _resolve_path(base, args.path)
        if node_id is None:
            return 1
    payload = call(base, "notes_delete", {"id": node_id, "dry_run": not args.yes})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    if d.get("dry_run"):
        print(f"将要删除：{d['path']}  #{d['id']}（含自己共 {d['removed_count']} 个节点）")
        print("还没删。确认后加 --yes；删了会进回收站，可在软件里恢复。")
        return 0
    print(f"已删除：{d['path']}  #{d['id']}（共 {d['removed_count']} 个节点）→ 回收站")
    return 0


def cmd_trash(args, base: str) -> int:
    payload = call(base, "trash_list", {"nodes": True, "attachments": False})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    items = d.get("items") or []
    print(f"回收站里有 {d.get('total', len(items))} 条：")
    for item in items[:args.limit]:
        line = (f"[{item.get('index')}] {item.get('name')}"
                f"（{item.get('type') or '?'}，{item.get('count') or 0} 个节点）")
        if item.get("deleted_at"):
            line += f"  删于 {item['deleted_at']}"
        if item.get("where"):
            line += f"  原位 {item['where']}"
        print(line)
    if len(items) > args.limit:
        print(f"… 还有 {len(items) - args.limit} 条，加 --limit 看全")
    print("恢复 / 彻底删只能在软件里点；外部入口没有 purge。")
    return 0


def cmd_ls(args, base: str) -> int:
    payload = call(base, "attachments_of", {"id": args.node})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    items = payload["data"].get("items") or []
    print(f"#{args.node} 名下附件 {len(items)} 个：")
    for item in items:
        mark = "引用" if item.get("is_ref") else "主"
        print(f"{item.get('id')}  {item.get('name')}  {item.get('size') or 0} B"
              f"  [{mark}]  {item.get('rel')}")
    if any(item.get("is_ref") for item in items):
        print("标 [引用] 的是别处的附件挂到这儿；detach 删的是原件（所有引用一起失效），"
              "只想移除引用请在软件里点。")
    return 0


def cmd_detach(args, base: str) -> int:
    payload = call(base, "notes_detach", {"id": args.id, "dry_run": not args.yes})
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if _fail(payload) else 0
    if _fail(payload):
        return 1
    d = payload["data"]
    if d.get("dry_run"):
        print(f"将要删除附件：{d['name']}（{d['id']}）  {d.get('rel')}")
        print("文件会进系统回收站，记录与各节点引用一并清掉。确认加 --yes。")
        return 0
    print(f"已删除附件：{d['name']}（{d['id']}）  {d.get('rel')}")
    refs = d.get("refs") or []
    print(f"文件{'已进' if d.get('recycled') else '没进'}系统回收站；"
          f"连带清掉 {len(refs)} 处引用")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Hortus 外部 agent 小工具（只走本机 /agent 接口）")
    p.add_argument("--url", default="", help="手工指定服务地址；默认读单实例标记")
    p.add_argument("--json", action="store_true", help="输出完整信封，给程序解析")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="连通性自检")

    t = sub.add_parser("tree", help="看节点树（默认只列目录、2 层）")
    t.add_argument("--under", type=int, default=None, help="从哪个节点往下看（缺省从根起）")
    t.add_argument("--path", default="", help='按路径定位，如 "草稿箱/2026-12"')
    t.add_argument("--depth", type=int, default=2, help="往下显示几层，默认 2，最多 4")
    t.add_argument("--all", action="store_true", help="连笔记一起列（默认只列目录）")

    f = sub.add_parser("find", help="把路径换成节点 id")
    f.add_argument("--path", required=True, help='如 "草稿箱/2026-12"')

    c = sub.add_parser("cat", help="读一篇节点正文（只读，不写库）")
    which_cat = c.add_mutually_exclusive_group(required=True)
    which_cat.add_argument("--node", type=int, help="节点 id（先 find / tree 查）")
    which_cat.add_argument("--path", default=None, help='如 "草稿箱/今天的点（待整理）"')

    n = sub.add_parser("note", help="建一篇笔记并写正文")
    n.add_argument("--title", required=True)
    n.add_argument("--type", default="note", choices=["note", "folder"],
                   help="note 普通笔记；folder 目录（目录也能带正文，即文件夹笔记）")
    n.add_argument("--parent", type=int, default=None,
                   help="父节点 id，必须在可写范围内；外部写入不再默认落根目录")
    n.add_argument("--content", default=None, help="正文；给 - 表示从标准输入读")
    n.add_argument("--file", default="", help="从 UTF-8 文件读正文")
    n.add_argument("--tags", default="", help="逗号分隔的标签")
    n.add_argument("--reuse", action="store_true", help="同名同父已存在时改写正文")

    a = sub.add_parser("attach", help="把本机文件导进指定节点的附件目录")
    a.add_argument("--node", type=int, required=True)
    a.add_argument("--file", required=True)
    a.add_argument("--name", default="", help="落进目录后的文件名，缺省用原文件名")

    r = sub.add_parser("rm", help="删节点（软删进回收站；不带 --yes 只看会删什么）")
    which = r.add_mutually_exclusive_group(required=True)
    which.add_argument("--node", type=int, help="节点 id（先 find / tree 查）")
    which.add_argument("--path", default=None, help='如 "草稿箱/旧稿"')
    r.add_argument("--yes", action="store_true", help="真删；不加只预览")

    tr = sub.add_parser("trash", help="看回收站里有什么（只读）")
    tr.add_argument("--limit", type=int, default=30, help="最多显示几条，默认 30")

    ls = sub.add_parser("ls", help="列某节点名下的附件（认 id 给 detach）")
    ls.add_argument("--node", type=int, required=True)

    de = sub.add_parser("detach", help="删附件（文件进系统回收站；不带 --yes 只预览）")
    de.add_argument("--id", required=True, help="附件 id，如 att_xxx")
    de.add_argument("--yes", action="store_true", help="真删；不加只预览")
    return p


def main() -> int:
    args = build_parser().parse_args()
    base = base_url(args.url)
    handler = {"ping": cmd_ping, "tree": cmd_tree, "find": cmd_find,
               "cat": cmd_cat, "note": cmd_note, "attach": cmd_attach, "rm": cmd_rm,
               "trash": cmd_trash, "ls": cmd_ls, "detach": cmd_detach}[args.cmd]
    return handler(args, base)


if __name__ == "__main__":
    raise SystemExit(main())