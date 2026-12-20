"""媒体探测服务：扫描附件里可压缩的图片/视频，给出编码、体积和「值不值得压」。

只读——不生成副本、不改原文件。真正压缩在 media_compress_service。探测 IO 在
app/data/media_probe（放 data 层，避免两个 service 互相 import 触 R3 红线）。

scan 只 stat + 探测头部（ffmpeg -i 不解码），全库 294 个视频逐个探测约几秒，可接受；
抽样编码留给单文件 compress，不对全库做。
"""

from __future__ import annotations

from app.core import media_compress as mc
from app.core.media_compress import ScanItem, ScanOptions
from app.data.media_probe import probe_image, probe_video
from app.data.media_scan_cache import signature


def _mb(count) -> str:
    """给「已压过」的理由写个体积；只用于文案，不做精确换算。"""
    n = float(count or 0) / 1024 / 1024
    return (f"{n / 1024:.2f} GB" if n >= 1024 else f"{n:.1f} MB") if n else "未知大小"


class MediaProbeService:
    """扫描全库可压缩附件：谁值得压、压完大概多大。附件服务由构造注入。

    done 是已压台账：命中且原件没变的，从候选里摘出来（worth=False + done=True），
    页面据此把它们列进「已压过」，也就不会出现「压完重扫又推荐一遍」。
    """

    def __init__(self, attachments, done=None):
        self.attachments = attachments
        self.done = done

    def scan(self, opts: ScanOptions | None = None) -> dict:
        """列出候选，按可省体积降序。limit 只截展示条数，汇总仍是全量。

        带缓存时只对新文件/变动文件跑探测；没变的直接取上轮结果。progress 是
        (done, total, hits, probed) 回调，由后台 job 转成前端进度条。
        """
        o = opts or ScanOptions()
        entries = self._normalize(o.entries) if o.entries is not None else self._items()
        if o.cache is not None:
            o.cache.begin()
        rows, hits, probed = self._collect(entries, o)
        if o.cache is not None:
            o.cache.save()
        return self._summary(rows, o.limit, (hits, probed))

    def _items(self) -> list[ScanItem]:
        """没有外部快照时自己解析；同步调用方在本线程持锁，仍安全。"""
        return self._normalize(self.attachments.entries())

    def _normalize(self, raw) -> list[ScanItem]:
        """老调用方传进来的是裸 entry；补一次寻址，新调用方直接给快照。"""
        out: list[ScanItem] = []
        for e in raw:
            out.append(e if isinstance(e, ScanItem)
                       else ScanItem(e, *self.attachments.file_for(str(e.get("id") or ""))))
        return out

    def _collect(self, entries: list, o: ScanOptions) -> tuple[list[dict], int, int]:
        """逐条取结果并推进度；缓存命中与真探测分开计数给前端看。"""
        rows: list[dict] = []
        hits = 0
        probed = 0
        for idx, entry in enumerate(entries):
            row = self._scan_one(entry, o)
            if row is not None:
                rows.append(row)
                cached = bool(row.get("_cached"))
                hits += int(cached)
                probed += int(not cached)
            if o.progress is not None:
                o.progress(idx + 1, len(entries), hits, probed)
        return rows, hits, probed

    def _scan_one(self, item: ScanItem, o: ScanOptions) -> dict | None:
        """单条：先取 sig 试缓存，miss 才探测。_cached 只是计数用，输出前删掉。

        预估是「按档位算」的，不能吃缓存里那份：同一堆探测结果换个档位，
        saving_est 就该跟着变，所以缓存只当探测结果的底座，比例在这里重算。
        """
        att_id = str(item.entry.get("id") or "")
        path, state = item.path, item.state
        if path is None or not path.is_file():
            return self._row(item.entry, path, state, o.mode)
        sig = signature(path, item.entry)
        row = self._cached(att_id, sig, o)
        if row is not None:
            if o.cache is not None:
                o.cache.hit(att_id)
            return self._mark(self._remode({**row, "_cached": True}, o.mode), path)
        fresh = self._row(item.entry, path, state, o.mode)
        if fresh is not None and o.cache is not None:
            o.cache.put(att_id, sig, fresh)
        return self._mark(fresh, path)

    @staticmethod
    def _remode(row: dict | None, mode: str) -> dict | None:
        """按档位重算「预计可省」；缓存里的数字可能来自别的档位。"""
        if row is None:
            return row
        probe = {"codec": row.get("codec"), "width": row.get("width"),
                 "height": row.get("height"), "kbps": row.get("kbps")}
        ratio = mc.ratio_for(row.get("kind") or "", probe, mode)
        return {**row, "mode": mc.mode_of(mode).key, "ratio": ratio,
                "saving_est": int(int(row.get("size") or 0) * (1 - ratio))}

    def _mark(self, row: dict | None, path) -> dict | None:
        """已压过的从候选里摘出来，并带上「压前 → 现在」给页面做标记。

        before 取台账里记的「压前体积」，不能用 row["size"]：替换模式的原件已经被
        换掉了，现在的 size 就是压缩后的体积，照它显示会变成「115 MB → 115 MB」。
        """
        if row is None or self.done is None:
            return row
        info = self.done.hit(row["id"], path)
        if info is None:
            return row
        return {**row, "worth": False, "done": True,
                "done_mode": str(info.get("mode") or "copy"),
                "done_copy": str(info.get("copy") or ""),
                "before": int(info.get("before") or row["size"]),
                "after": int(info.get("after") or 0),
                "done_at": str(info.get("at") or ""),
                "reason": f"已压过（{_mb(info.get('after'))}），不再重复推荐"}

    @staticmethod
    def _cached(att_id: str, sig: dict, o: ScanOptions) -> dict | None:
        """强制重扫 / 没缓存时直接 miss，不把 force 判断散在调用处。"""
        if o.force or o.cache is None:
            return None
        return o.cache.get(att_id, sig)

    def _summary(self, rows: list[dict], limit: int, counts: tuple[int, int]) -> dict:
        """分堆 + 计数。done 只放「还没替换的副本」，已替换的单独一列：
        前者是待办（能一键换回原件）、后者只是历史，混在一起前端还得再筛。
        """
        hits, probed = counts
        rows = sorted(({k: v for k, v in r.items() if k != "_cached"} for r in rows),
                      key=lambda r: -r["saving_est"])
        candidates, done, skips = self._split(rows)
        done.sort(key=lambda r: str(r.get("done_at") or ""), reverse=True)
        pending, replaced = self._done_cols(done)
        return {
            "items": candidates[:max(1, min(limit, 1000))],
            "total": len(rows),
            "candidate_count": len(candidates),
            "candidate_bytes": sum(r["size"] for r in candidates),
            "saving_est": sum(r["saving_est"] for r in candidates),
            "skipped": skips[:20],
            "skipped_count": len(skips),
            # 待替换是真正要动手的清单，上限太小会出现「卡片 90 条、面板 60 条」的死角
            "done": pending[:200],
            "done_count": len(done),
            "pending_count": len(pending),
            "replaced": replaced[:20],
            "replaced_count": len(replaced),
            "done_saved": sum(int(r.get("before") or 0) - int(r.get("after") or 0)
                              for r in done),
            "cache_hits": hits,
            "probed": probed,
        }

    @staticmethod
    def _done_cols(done: list[dict]) -> tuple[list[dict], list[dict]]:
        """待替换的副本 vs 已替换过的历史：前者是待办，后者只是记录。"""
        return ([r for r in done if r.get("done_mode") != "replace"],
                [r for r in done if r.get("done_mode") == "replace"])

    @staticmethod
    def _split(rows: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
        """分三堆且互斥：还能压的 / 已压过的 / 不值得压的，避免同一行被数两次。"""
        return (
            [r for r in rows if r["worth"]],
            [r for r in rows if r.get("done")],
            [r for r in rows if not r["worth"] and not r.get("done")],
        )

    def detail(self, att_id: str, mode: str = mc.DEFAULT_MODE) -> dict:
        """单个附件：探测 + 判断 + 预计压缩参数。compress 前的前端确认页用。"""
        entry = self.attachments.index_by_id().get(att_id)
        if entry is None:
            return {"found": False, "reason": "没有这个附件"}
        path, state = self.attachments.file_for(att_id)
        row = self._row(entry, path, state, mode)
        if row is None:
            return {"found": False, "reason": "文件已不在或格式不支持"}
        return {"found": True, **self._mark(row, path)}

    def _row(self, entry: dict, path, state: str,
             mode: str = mc.DEFAULT_MODE) -> dict | None:
        """一条附件的探测结果。用 state 排掉丢失/歧义的，别去读不存在的路径。"""
        name = str(entry.get("original_name") or "")
        kind = mc.media_kind(name)
        m = mc.mode_of(mode)
        base = {"id": str(entry.get("id") or ""), "name": name, "kind": kind,
                "state": state, "size": 0, "codec": "", "width": 0, "height": 0,
                "kbps": 0, "duration": 0.0, "worth": False, "reason": "",
                "mode": m.key, "saving_est": 0, "ratio": 0.0,
                "rel": str(entry.get("relative_path") or "")}
        if not kind or path is None or not path.is_file():
            return None
        try:
            base["size"] = path.stat().st_size
        except OSError:
            return None
        worth, why = mc.candidate(name, base["size"])
        if not worth:
            return {**base, "reason": why}
        return self._probed(base, path, kind, m)

    def _probed(self, base: dict, path, kind: str, m: mc.Mode) -> dict:
        """过了大小门槛才探测头部：这一步最贵，不放在 _row 的早退路径上。"""
        probe = probe_image(path) if kind == "image" else probe_video(path)
        merged = {**base, **{k: probe.get(k, base[k]) for k in
                             ("codec", "width", "height", "kbps", "duration")}}
        worth, why = mc.recommend(kind, merged["size"], probe, m.key)
        ratio = mc.ratio_for(kind, probe, m.key)
        merged.update({"worth": worth, "reason": why, "ratio": ratio,
                       "saving_est": int(merged["size"] * (1 - ratio))})
        return merged
