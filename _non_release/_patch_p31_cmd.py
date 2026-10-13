"""v1.10.0（P3-1）补丁 ②：`error_logger.py` 新增 `reclaim` 子命令。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EL = os.path.join(ROOT, "auto-error-recovery", "scripts", "error_logger.py")

raw = open(EL, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

SUBS = []

# ---- ① 导入 ----
SUBS.append((
    '''    read_failure_note,    # 「记录读不了」的机器可读告警（v1.9.5：接入只读巡检出口）''',
    '''    read_failure_note,    # 「记录读不了」的机器可读告警（v1.9.5：接入只读巡检出口）
    # 旁路载体的盘点与回收（v1.10.0 · P3-1）：reclaim 的单一出口
    RECLAIM_CATEGORIES,
    RECLAIM_LOSS,
    data_dir_evidence,
    remove_data_dir_evidence,'''))

# ---- ② 用法说明补一行 ----
SUBS.append((
    '''  python error_logger.py archive [--before <ISOdate>] [--kind <kind>] [--status <status>] [--dry-run]  # 归档老记录，移入 errors.archive.jsonl''',
    '''  python error_logger.py archive [--before <ISOdate>] [--kind <kind>] [--status <status>] [--dry-run]  # 归档老记录，移入 errors.archive.jsonl
  python error_logger.py reclaim [--category <quarantine|scene|tmp|lock-probe|archive>]... [--dry-run] [--yes]  # 盘点/回收本工具创建却无人收尾的旁路载体'''))

# ---- ③ cmd_reclaim（插在 main() 之前）----
SUBS.append((
    '''def main():
    parser = JsonArgumentParser(description="错误记录器（含根因分类与反思）")''',
    '''def cmd_reclaim(args):
    """回收「只有本工具会创建、却没有任何命令会删」的磁盘残留（v1.10.0 · P3-1）。

    为什么必须有这条命令：本工具会写下坏行留证 `*.corrupt-lines`、整文件损坏现场
    `*.corrupt`、原子写半截产物 `*.tmp`、写锁探测孤儿 `.aer.lock.probe-*`，
    以及只增不减的归档 `errors.archive.jsonl` —— **全部只创建、无回收**。
    而 `purge` / `delete` / `archive` 都只动主文件：使用者按 `SKILL.md` 的补救通道
    处置完之后，读侧报警归零、`ok:true` 照发，而那段**原文**逐字留在这些文件里
    ——「已处置」成了文档性假象。**谁创建的东西谁负责收尾。**

    三条闸门，一条都不能少（与 `purge` 的「必须带过滤条件」同一哲学）：
      ① **默认只盘点**：不带 `--category` 时一个文件都不动；
      ② 删除必须 `--yes` **且**点名类别 —— 一次误操作同时抹掉证据 + 归档，
         是没有人能在事后追认的动作；
      ③ 载荷里**只有文件名与字节数，永不读内容**。这些载体存在的全部理由就是
         「原文证据」，把内容打印出去等于新开一条外流面，与本技能历轮收紧回显的
         全部结论相反。故载荷带 `content_printed: false`（断言 56f 钉住）。

    ⚠️ **`.aer.lock` 绝不列入**（活锁：删它会破坏互斥 → 并发写静默丢记录 →
    直接违反第一铁律）。命名范围闸把它排除在外，由断言 56e 逐项点亮。
    """
    wanted = list(args.category or [])
    # `--yes` 但不说删哪些：**故意拒绝** —— 默认值不该决定一次不可逆操作的删除范围。
    if args.yes and not wanted:
        print(json.dumps({
            "ok": False, "error_type": "usage_error",
            "error": "回收不可逆，--yes 必须与至少一个 --category 同时给出",
            "valid_categories": list(RECLAIM_CATEGORIES),
            "hint": "先跑 error_logger.py reclaim（只盘点），再决定要收哪一类。",
        }, ensure_ascii=False, indent=2))
        return
    inv = data_dir_evidence()
    payload = {
        "ok": True, "action": "reclaim", "data_dir": data_dir(),
        "count": inv["count"], "bytes": inv["bytes"],
        "by_category": inv["by_category"], "items": inv["items"],
        # 显式声明「没有打印任何内容」：本命令的载荷只有文件名与字节数。
        "content_printed": False,
        "note": "清单只有文件名与字节数：这些载体的内容就是原文证据，本命令永不把它打印出来。",
    }
    if inv["deferred_count"]:
        # 「没进清单」也要点名：否则一次 0 条的盘点会让使用者以为残留已清空。
        payload["deferred"] = inv["deferred"]
        payload["deferred_note"] = (
            "以下 %d 项在回收范围内、但**判定为还很新**（`*.tmp` 可能是并发写入的中间态），"
            "故未列入清单、也不会被删除。宽限期 %.0fs，可经 "
            "`AER_RECLAIM_TMP_GRACE_SECONDS` 覆盖。" % (inv["deferred_count"], _tmp_grace_for_note()))
    if inv["unreadable"]:
        # 同一条哲学的另一半：「没读到」不是「没有残留」。
        payload["unreadable"] = inv["unreadable"]
        payload["unreadable_note"] = (
            "以下 %d 项这次**读不到**（非普通文件或 stat 失败），故未列入清单、也不会被删除；"
            "`count=%d` 只表示「读到的范围内没有残留」，**不表示数据目录已经清空**。"
            % (len(inv["unreadable"]), inv["count"]))
    if not wanted:
        payload["removed"] = []
        payload["hint"] = ("未删除任何文件。确认要收哪一类后加 --category（可重复）与 --yes，"
                           "例如 reclaim --category quarantine tmp --yes。")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    will = [it["name"] for it in inv["items"] if it["category"] in set(wanted)]
    payload["categories"] = wanted
    # 每类删掉什么、后果是什么，必须在删**之前**说清。
    payload["warnings"] = {c: RECLAIM_LOSS[c] for c in wanted}
    if not args.yes or args.dry_run:
        payload["preview"] = True
        payload["will_remove"] = will
        payload["will_remove_bytes"] = sum(it["bytes"] for it in inv["items"]
                                           if it["name"] in set(will))
        payload["removed"] = []
        payload["action_note"] = ("预览：未删除任何文件。" +
                                  ("--dry-run 一律不落盘。" if args.dry_run else
                                   "加 --yes 才真的回收。"))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    removed, failed, freed = remove_data_dir_evidence(wanted)
    payload["preview"] = False
    payload["removed"] = removed
    payload["failed"] = failed
    payload["bytes_freed"] = freed
    if failed:
        # 删不掉就点名 —— 本轮的整条纪律就是「回收面不能靠 ignore 假装成功」。
        payload["failed_hint"] = ("以上文件删除失败（多半被占用或只读），**仍留在磁盘上**；"
                                  "命令不因此报错，但它们还在。")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main():
    parser = JsonArgumentParser(description="错误记录器（含根因分类与反思）")'''))

# ---- ④ argparse ----
SUBS.append((
    '''    p_ar.add_argument("--dry-run", action="store_true", help="预览模式")

    args = parser.parse_args()''',
    '''    p_ar.add_argument("--dry-run", action="store_true", help="预览模式")

    # reclaim：盘点/回收本工具创建却无人收尾的旁路载体（v1.10.0 · P3-1）。
    # `--category` 用 `choices=` —— 非法类别由 argparse 在解析期挡住（rc=2 + usage_error），
    # 与 `--type` / `--severity` / `--root-cause` 同口径，不必在命令体内再写一份校验。
    p_rc = sub.add_parser("reclaim", help="盘点/回收旁路载体（默认只盘点；删除须 --yes + --category）")
    p_rc.add_argument("--category", action="append", choices=RECLAIM_CATEGORIES,
                      help="要回收的类别（可重复）。省略则**只盘点**：%s"
                           % "|".join(RECLAIM_CATEGORIES))
    p_rc.add_argument("--dry-run", action="store_true", help="预览模式（一律不落盘）")
    p_rc.add_argument("--yes", action="store_true",
                      help="确认回收（不可逆；必须与至少一个 --category 同时给出）")

    args = parser.parse_args()'''))

# ---- ⑤ 分发 ----
SUBS.append((
    '''    elif args.action == "archive":
        cmd_archive(args)''',
    '''    elif args.action == "archive":
        cmd_archive(args)
    elif args.action == "reclaim":
        cmd_reclaim(args)'''))

for i, (old, new) in enumerate(SUBS):
    n = s.count(old)
    assert n == 1, "sub#%d anchor = %d" % (i, n)
    s = s.replace(old, new, 1)

# `_tmp_grace_for_note` 用到的口径，直接内联避免跨模块暴露私有名
s = s.replace('_tmp_grace_for_note()', '_reclaim_tmp_grace()')
s = s.replace('    RECLAIM_CATEGORIES,\n    RECLAIM_LOSS,',
              '    RECLAIM_CATEGORIES,\n    RECLAIM_LOSS,\n    _reclaim_tmp_grace,')

open(EL, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("error_logger.py 已加入 reclaim（crlf=%s，%d 处）" % (crlf, len(SUBS)))
