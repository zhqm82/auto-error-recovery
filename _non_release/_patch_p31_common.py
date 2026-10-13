"""v1.10.0（P3-1）补丁 ①：`common.py` 新增旁路载体的盘点与回收（reclaim 的单一出口）。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CM = os.path.join(ROOT, "auto-error-recovery", "scripts", "common.py")

raw = open(CM, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

ANCHOR = '''def reports_dir():
    """reports/ 目录路径（每次现算）。"""
    return os.path.join(data_dir(), "reports")
'''

NEW = ANCHOR + '''

# ---------------------------------------------------------------------------
# 旁路载体的盘点与回收（`reclaim` 的单一出口，v1.10.0）
# ---------------------------------------------------------------------------
# 为什么必须有这条出口：本工具会写下若干**只创建、无回收**的文件 ——
# 坏行留证 `<path>.corrupt-lines`、整文件损坏现场 `<path>.corrupt`、
# 原子写半截产物 `<path>.tmp`、写锁探测孤儿 `.aer.lock.probe-<pid>-<ns>`，
# 以及只增不减的归档 `errors.archive.jsonl`。
# 前几类**保留未脱敏的原文**（`SKILL.md`「数据存储」已声明「外发前按含明文处理」），
# 而 `purge` / `delete` / `archive` 都只动主文件 —— 这些载体此前只能手工删。
#
# 三条闸门（与 `purge` 的「必须带过滤条件」同一哲学）：
#   ① **默认只盘点**：不带 `--category` 时一个文件都不动；
#   ② 删除必须 `--yes` **且**点名类别（一次误操作同时抹掉证据与归档，是没人能事后追认的）；
#   ③ 载荷里**只有文件名与字节数，永不读内容** —— 这些载体存在的全部理由就是「原文证据」，
#      把内容打印出去等于新开一条外流面。
#
# ⚠️ **绝不列入**：`.aer.lock`（**活锁**：删它会破坏互斥，让并发写静默丢记录，
# 直接违反第一铁律）、`errors.jsonl` / `knowledge_base.json`（主数据）、
# `reports/*.md`（已有 `rotate_reports` 专责）。
RECLAIM_CATEGORIES = ("quarantine", "scene", "tmp", "lock-probe", "archive")
RECLAIM_LOSS = {
    "quarantine": "坏行**原文**消失：日志损坏的原因再无从追查（内容未脱敏）",
    "scene": "整文件损坏现场消失：原始损坏文件不可再取证（内容未脱敏）",
    "tmp": "半截产物消失（不影响任何已落盘的数据）",
    "lock-probe": "写锁探测的孤儿文件消失（不影响写锁本身）",
    "archive": "归档记录**彻底消失**、不可恢复 —— 本命令唯一会丢数据的类别",
}
# 命名范围闸：只认本工具真正创建过的命名模板。
# ⚠️ `.aer.lock` **不匹配任何一条**（`\\.tmp` 要求以 .tmp 结尾；`lock-probe` 要求 `.probe-`），
# 由断言 56e 逐项点亮守住这一点。
_RECLAIM_MATCHERS = (
    ("quarantine", re.compile(r"^[^/\\\\]+\\.corrupt-lines$")),
    ("scene", re.compile(r"^[^/\\\\]+\\.corrupt$")),
    ("tmp", re.compile(r"^[^/\\\\]+\\.tmp$")),
    ("lock-probe", re.compile(r"^\\.aer\\.lock\\.probe-\\d+-\\d+$")),
    ("archive", re.compile(r"^errors\\.archive\\.jsonl$")),
)
RECLAIM_TMP_GRACE_SECONDS = 60.0


def _reclaim_tmp_grace():
    """`.tmp` 的孤儿宽限期（秒），可经 `AER_RECLAIM_TMP_GRACE_SECONDS` 覆盖。

    为什么只有 `.tmp` 需要宽限期：它是**原子写的中间态**，正常情况下存在几毫秒就被
    `os.replace` 消化。一个「很新」的 `.tmp` 很可能属于**正在并发写入的另一个进程** ——
    删掉它会让那次写入失败（不损坏已落盘数据，但会让别人莫名其妙地报错）。
    超过宽限期仍在的才是真孤儿（SIGKILL 留下的）。
    """
    return _env_float("AER_RECLAIM_TMP_GRACE_SECONDS", RECLAIM_TMP_GRACE_SECONDS)


def _reclaim_scopes():
    """盘点范围：`(scope 名, 目录, 是否允许全部类别)`。

    只覆盖**数据目录**（根 + `reports/`）。用户 `--out` 指定的**目录外**路径不在范围内
    —— 本命令只盘点它自己的数据目录，不做全盘扫描。
    """
    return (("data_dir", data_dir(), True), ("reports", reports_dir(), False))


def _reclaim_classify(name, allow_all):
    for cat, rx in _RECLAIM_MATCHERS:
        if rx.match(name) and (allow_all or cat == "tmp"):
            return cat
    return None


def data_dir_evidence():
    """盘点数据目录里的旁路载体。**只读元数据，永不读文件内容。**

    返回 `{count, bytes, by_category, items, deferred, deferred_count, unreadable}`。
    每个候选按**三档**处理（口径与 `rotate_reports` 一致）：
      · **消失**（列进 `listdir` 又 `stat` 不到）→ **诚实的零**，既不列也不点名；
      · **非普通文件**（目录等）→ 进 `unreadable`（点名形态），**不删**；
      · **读不了**（`stat` 抛 `OSError`）→ 进 `unreadable`（点名错误名），**不删**。
    `tmp` 另有第四档：**太新** → 进 `deferred`（点名但不删），见 `_reclaim_tmp_grace`。

    ⚠️ **命名范围闸放在判形态之前**：先按命名模板认出「这是不是本工具创建的载体」，
    再判它是不是普通文件。顺序反了的话，一个恰好叫 `x.corrupt-lines` 的**目录**
    会被报成「形态异常」，而它其实与我们的载体毫无关系。
    """
    items, deferred, unreadable = [], [], []
    for scope, root, allow_all in _reclaim_scopes():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError as e:
            unreadable.append({"scope": scope, "error": "%s: %s" % (type(e).__name__, e)})
            continue
        for name in names:
            cat = _reclaim_classify(name, allow_all)
            if cat is None:
                continue
            rel = name if scope == "data_dir" else "%s/%s" % (scope, name)
            p = os.path.join(root, name)
            try:
                if not os.path.isfile(p):
                    unreadable.append({"scope": scope, "name": rel, "error": "不是普通文件"})
                    continue
                size = os.path.getsize(p)
                age = _time.time() - os.path.getmtime(p)
            except FileNotFoundError:
                continue                       # ① 列进来又消失 = 诚实的零
            except OSError as e:
                unreadable.append({"scope": scope, "name": rel,
                                   "error": "%s: %s" % (type(e).__name__, e)})
                continue
            if cat == "tmp" and age < _reclaim_tmp_grace():
                deferred.append({"name": rel, "bytes": size, "age_s": round(age, 1)})
                continue
            items.append({"category": cat, "name": rel, "bytes": size, "path": p})
    by_cat = {}
    for it in items:
        d = by_cat.setdefault(it["category"], {"count": 0, "bytes": 0})
        d["count"] += 1
        d["bytes"] += it["bytes"]
    return {"count": len(items), "bytes": sum(i["bytes"] for i in items),
            "by_category": by_cat, "items": items,
            "deferred": deferred, "deferred_count": len(deferred),
            "unreadable": unreadable}


def remove_data_dir_evidence(categories):
    """回收指定类别的载体，返回 `(removed, failed, bytes_freed)`。

    ⚠️ 本函数**自己重新盘点一次**（不复用调用方的清单）：两次之间磁盘可能已变，
    拿旧清单删除等于按过期地图拆房子。代价是一次 `listdir`，可忽略。

    **删不掉必须逐项点名**，不用 `pass` 假装收尾完成 —— 本轮的整条纪律就是
    「回收面不能靠 ignore 假装成功」。
    """
    want = set(categories)
    removed, failed, freed = [], [], 0
    for it in data_dir_evidence()["items"]:
        if it["category"] not in want:
            continue
        try:
            os.remove(it["path"])
        except FileNotFoundError:
            removed.append(it["name"])          # 已消失 = 目标已达成
            continue
        except OSError as e:
            failed.append({"name": it["name"],
                           "error": "%s: %s" % (type(e).__name__, e)})
            continue
        removed.append(it["name"])
        freed += it["bytes"]
    return removed, failed, freed
'''

assert s.count(ANCHOR) == 1, "anchor = %d" % s.count(ANCHOR)
s = s.replace(ANCHOR, NEW, 1)
open(CM, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("common.py 已加入 reclaim 单一出口（crlf=%s）" % crlf)
