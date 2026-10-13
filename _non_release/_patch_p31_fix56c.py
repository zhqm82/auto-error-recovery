"""v1.10.0 修正：① 56c 补「`--category` 无 `--yes` 只预览」这一半；② 修 M86（原变异语义没生效）。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")
M = os.path.join(ROOT, "_non_release", "_mut56.py")

# ---------------------------------------------------------------- ① 强化 56c
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = '''            # 56c【闸门】默认**只盘点**：一个文件都不动；`--yes` 无 `--category` 必须被拒。
            _before56c = _files56()
            _j56c = _json(_cli56("reclaim"))
            _r56c_yes = _cli56("reclaim", "--yes")
            _j56c_yes = _json(_r56c_yes)
            check("56c inventory-only by default, and --yes without --category is refused",
                  _j56c.get("removed") == [] and _files56() == _before56c
                  and _j56c_yes.get("ok") is False
                  and _j56c_yes.get("error_type") == "usage_error",
                  f"removed={_j56c.get('removed')} changed={_files56() != _before56c} "
                  f"yes={_j56c_yes.get('error_type')}")'''

NEW = '''            # 56c【闸门】**两半都要锁**（缺任一半，另一半单独也能造成不可逆误删）：
            #   ① 默认（无 `--category`）只盘点：一个文件都不动；
            #   ② `--yes` 但无 `--category` → 拒绝（默认值不该决定删除范围）；
            #   ③ `--category` 但**无 `--yes`** → 只预览，一个文件都不动。
            # 初版只锁了 ① 与 ②，漏了 ③ —— 而 ③ 正是「不加 --yes 就不该删」的直接兑现。
            _before56c = _files56()
            _j56c = _json(_cli56("reclaim"))
            _j56c_yes = _json(_cli56("reclaim", "--yes"))
            _j56c_cat = _json(_cli56("reclaim", "--category", "quarantine", "tmp"))
            check("56c both gates hold: inventory-only by default, --yes needs a category, "
                  "and a category alone only previews",
                  _j56c.get("removed") == [] and _files56() == _before56c
                  and _j56c_yes.get("ok") is False
                  and _j56c_yes.get("error_type") == "usage_error"
                  and _j56c_cat.get("preview") is True and _j56c_cat.get("removed") == []
                  and _files56() == _before56c,
                  f"removed={_j56c.get('removed')} changed={_files56() != _before56c} "
                  f"yes={_j56c_yes.get('error_type')} "
                  f"cat_preview={_j56c_cat.get('preview')} cat_removed={_j56c_cat.get('removed')}")'''

assert s.count(OLD) == 1, "56c anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("56c 已强化（补第 ③ 半）")

# ---------------------------------------------------------------- ② 修 M86
raw2 = open(M, encoding="utf-8", newline="").read()
OLD2 = '''    # ── M86：默认（无 --category）也照删全部类别 → 56c 应转红（默认只盘点被破坏）
    "M86": (EL, [
        ('    if not wanted:\\n        payload["removed"] = []',
         '    if not wanted:\\n        wanted = list(RECLAIM_CATEGORIES)   # MUTANT M86\\n'
         '        payload["removed"] = []'),
    ], "56c", "默认也照删 → 56c 应转红（默认只盘点被破坏）"),'''

NEW2 = '''    # ── M86：**两道闸门一起拆** → 裸 `reclaim`（无 --category、无 --yes）也照删 → 56c 应转红
    # ⚠️ 初版只把 `wanted` 填满、却**仍走 `return`** —— 语义没变，56c 照绿。
    # 那是「变异没生效」的典型：锚点命中了，**行为没变**。
    # 且「默认只盘点」实际由**两道独立闸门**共同保护（无类别 → 盘点分支；无 --yes → 预览分支），
    # 故只拆一道不够，必须两道一起拆才谈得上「破坏了这条性质」。
    "M86": (EL, [
        ('    if not wanted:\\n'
         '        payload["removed"] = []\\n'
         '        payload["hint"] = ("未删除任何文件。确认要收哪一类后加 --category（可重复）与 --yes，"\\n'
         '                           "例如 reclaim --category quarantine tmp --yes。")\\n'
         '        print(json.dumps(payload, ensure_ascii=False, indent=2))\\n'
         '        return\\n',
         '    if not wanted:\\n'
         '        wanted = list(RECLAIM_CATEGORIES)   # MUTANT M86a\\n'),
        ('    if not args.yes or args.dry_run:',
         '    if args.dry_run:   # MUTANT M86b'),
    ], "56c", "两道闸门一起拆 → 裸 reclaim 也照删 → 56c 应转红"),'''

assert raw2.count(OLD2) == 1, "M86 anchor = %d" % raw2.count(OLD2)
raw2 = raw2.replace(OLD2, NEW2, 1)
open(M, "w", encoding="utf-8", newline="").write(raw2)
print("M86 已修正（两道闸门一起拆）")
