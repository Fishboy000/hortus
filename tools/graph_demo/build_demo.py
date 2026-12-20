"""知识图谱底板：真实图谱代码 + 当前库快照。

shell/ 里是从 garden_v2/web 原样复制的图谱文件（HTML 结构、graph.css、d3 渲染与交互），
这个脚本只做两件事：把 shell 拷到临时目录、把当前库的图谱数据落成 data.js。
只读：不写库；产物含个人节点名，所以只落临时目录，不进仓库。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import data_path                       # noqa: E402
from app.data.repository import ContentRepo, GardenStore, NodeRepo   # noqa: E402
from app.services.graph_service import GraphService    # noqa: E402

SHELL = Path(__file__).resolve().with_name("shell")


def payload() -> dict:
    store = GardenStore(data_path("garden_json"), data_path("contents_json"))
    store.load()
    graph = GraphService(NodeRepo(store), ContentRepo(store)).build(
        include_folders=True, include_dangling=True, starred_only=False)
    return {"nodes": graph["nodes"], "links": graph["links"], "stats": graph["stats"]}


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SHELL, out)
    data = json.dumps(payload(), ensure_ascii=False).replace("<", "\\u003c")
    (out / "data.js").write_text(f"window.__GRAPH_DATA__ = {data};\n", encoding="utf-8")
    meta = json.loads(data)
    stats = meta["stats"]
    print(f"底板已生成：{out / 'index.html'}")
    print(f"节点 {stats['nodes']} · 边 {stats['links']}"
          f"（父子 {stats['parent']} / 引用 {stats['reference']} / 断链 {stats['dangling']}）")
    return out / "index.html"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path.home() / "AppData" / "Local" / "Temp"
                                             / "garden_graph_demo"))
    args = parser.parse_args()
    try:
        build(Path(args.out))
    except Exception as exc:                          # noqa: BLE001 - 双击运行时原因要留在窗口里
        print(f"生成失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
