#!/usr/bin/env python3
"""A/B 对照（**能力维度**，非文案质量）。产物：ab_result.json + 控制台表。

⚠️ 必须诚实说明这不是什么：
  · 它**不是**「装上技能后文案写得更好」的对照 —— 那种对照需要**独立评审者**按 rubric
    打分，同一模型既当选手又当裁判，结论无效。
  · 它测的是**能力增量**：同一批错误，B 组（无工具）只能用文字回答，
    A 组（有工具）能把经验**落盘、复现、识别重复、按关键词召回**。
    这些是「是/否」可机器判定的事实，不依赖主观评分。

为什么能力对照仍然值得做：本技能的价值主张本来就是「模型**结构上做不到**的事」
（确定性护栏、可复现的重跑、可比对的命中计数），不是「写得更好」。
把这条增量量化出来，比一句「我们更好」有用。

B 组的度量方式：B 组没有持久化载体，故四项指标**按定义为 0**。
这不是「跑出来 0」，而是「结构上不可能非 0」——报告里必须这样标注，
不能包装成「实测 B 组得 0 分」来制造虚假的说服力。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
PY = sys.executable

# 8 个案例：同一错误出现两次（考察重复识别），另含 4 个不同类别
CASES = [
    ("c1", "code_error", "ModuleNotFoundError: No module named 'yaml'"),
    ("c2", "code_error", "ModuleNotFoundError: No module named 'requests'"),
    ("c3", "tool_error", "PermissionError: [Errno 13] Permission denied: '/etc/hosts'"),
    ("c4", "code_error", "SyntaxError: invalid syntax (main.py, line 12)"),
    ("c5", "tool_error", "fatal: unable to access: Could not resolve host: github.com"),
    ("c6", "validation_error", "JSONDecodeError: Expecting value: line 1 column 1"),
    ("c7", "code_error", "ModuleNotFoundError: No module named 'yaml'"),   # 与 c1 重复
    ("c8", "tool_error", "OSError: [Errno 28] No space left on device"),
]

METRICS = [
    ("persisted", "错误是否被持久化落盘（可跨会话追溯）"),
    ("structured", "关键结构化字段是否齐全（fingerprint/severity/root_cause/timestamp）"),
    ("replayable", "是否存有**可重跑的命令**（有则 verify 能自动闭环）"),
    ("duplicate_detected", "真实重复是否被识别"),
    ("recallable", "后续是否能按报错原文召回既有经验"),
]

# 案例集里**唯一真实**的重复对是 c1 与 c7（同一条消息出现两次）。
# 任何其它被标为重复的，都是误报 —— 必须单列，不能混进「识别重复」的分子。
TRUE_DUP_IDS = {"c7"}


def _env(data_dir):
    e = dict(os.environ)
    e["AER_DATA_DIR"] = data_dir
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    return e


def cli(data_dir, script, *args):
    return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=_env(data_dir), cwd=data_dir,
                          timeout=60)


def run_arm_a(root):
    """A 组：用工具。逐案 log，统计四项可机器判定的能力。"""
    data = os.path.join(root, "A")
    os.makedirs(data, exist_ok=True)
    ids, dup_flags = [], {}
    for cid, etype, msg in CASES:
        r = cli(data, "error_logger.py", "log", "--type", etype, "--message", msg)
        try:
            j = json.loads(r.stdout or "{}")
        except Exception:
            j = {}
        if j.get("ok") and j.get("id"):
            ids.append(j["id"])
        _dw = j.get("duplicate_warning") or {}
        if _dw.get("duplicate_of"):
            # 记录「哪一条被标了」，而不是只数个数——否则真报与误报会被合并成一个数字，
            # 看上去漂亮但什么都没说明（首版正是这么错的：把 1 真 + 1 误报报成「识别 2 次」）。
            dup_flags[cid] = {"of": _dw.get("duplicate_of"),
                              "similarity": _dw.get("similarity")}

    # persisted：落盘条数 == 案例数
    log = os.path.join(data, "errors.jsonl")
    n_lines = 0
    if os.path.exists(log):
        with open(log, encoding="utf-8") as f:
            n_lines = len([x for x in f.read().splitlines() if x.strip()])
    persisted = (n_lines == len(CASES))

    # structured：关键字段齐全（这只是「结构完整」，**不等于**可复现）
    structured = False
    # replayable：有**非空 command** 才算可重跑。本批案例都是「消息级」报错、未传 --cmd，
    # 故此项预期为 False —— 如实报 False 比把它并进「可复现」里凑一个「是」有价值得多：
    # 它正好指出一个真实产品边界：**不传 --cmd 就用不了 verify 闭环**。
    replayable = False
    if os.path.exists(log):
        with open(log, encoding="utf-8") as f:
            recs = [json.loads(x) for x in f.read().splitlines() if x.strip()]
        structured = bool(recs) and all(
            all(k in rec for k in ("fingerprint", "severity", "root_cause", "timestamp"))
            for rec in recs)
        replayable = bool(recs) and all(
            str(rec.get("command") or "").strip() for rec in recs)

    # recallable：先沉淀一条经验，再按**报错原文**检索能否召回。
    # 注意 CLI 的实际接口：knowledge_base 没有 `consult` 子命令（那是内部函数），
    # 检索走 `query --message <原文>`；error_logger 的 `query` 也**没有** `--keyword`
    # （只按 type/root-cause/severity/since/task/project 过滤）——首版装置两处都用错了
    # 不存在的参数，rc=2 被静默当成「召回失败」，差点得出「召回能力缺失」的错误结论。
    add = cli(data, "knowledge_base.py", "add",
              "--pattern", "ModuleNotFoundError: No module named 'yaml'",
              "--fix", "pip install pyyaml", "--error-type", "code_error")
    try:
        added = json.loads(add.stdout or "{}").get("ok") is True
    except Exception:
        added = False
    q = cli(data, "knowledge_base.py", "query",
            "--message", "ModuleNotFoundError: No module named 'yaml'",
            "--min-score", "0.2", "--top", "5")
    try:
        qj = json.loads(q.stdout or "{}")
    except Exception:
        qj = {}
    _hits = qj.get("matches") or []   # CLI 实际返回键是 matches（已核对原始载荷）
    recallable = bool(added) and bool(qj.get("ok")) and (
        (qj.get("count") or 0) > 0 or len(_hits) > 0)

    _dup_tp = len([c for c in dup_flags if c in TRUE_DUP_IDS])
    _dup_fp = len([c for c in dup_flags if c not in TRUE_DUP_IDS])

    return {
        "persisted": persisted,
        "structured": structured,
        "replayable": replayable,
        "duplicate_detected": _dup_tp > 0,
        "recallable": recallable,
        "_evidence": {"records_on_disk": n_lines, "ids": len(ids),
                      "duplicate_true_positive": _dup_tp,
                      "duplicate_false_positive": _dup_fp,
                      "duplicate_flags": dup_flags,
                      "query_ok": qj.get("ok"), "query_hits": len(_hits),
                      "kb_added": added},
    }


def run_arm_b(_root):
    """B 组：无工具。

    诚实标注：无持久化载体 → 各项**按结构定义为 False**，
    而不是「实测得到 False」。报告里必须区分这两件事。
    """
    return {"persisted": False, "structured": False, "replayable": False,
            "duplicate_detected": False, "recallable": False,
            "_evidence": {"note": "无持久化载体，各项按结构定义为 False（非实测）"}}


def main():
    root = tempfile.mkdtemp(prefix="aer_ab_")
    try:
        a = run_arm_a(root)
        b = run_arm_b(root)
        rows = []
        for key, desc in METRICS:
            av, bv = a[key], b[key]
            rows.append({"metric": key, "desc": desc,
                         "A_with_skill": av, "B_bare_model": bv,
                         "delta": (1 if av else 0) - (1 if bv else 0)})
        gained = sum(r["delta"] for r in rows)
        result = {
            "kind": "capability_ab（非文案质量对照）",
            "cases": len(CASES),
            "A": a, "B": b, "metrics": rows,
            "gained_metrics": gained, "total_metrics": len(rows),
            "caveat": ("B 组各项按结构定义为 False（无持久化载体），"
                       "不是实测得分；duplicate_false_positive 已单列，"
                       "不得与真报合并成一个漂亮的数字；"
                       "replayable 为否是因为本批案例未传 --cmd —— "
                       "这恰好说明「不传 --cmd 就用不了 verify 闭环」；"
                       "文案质量对照未做，需独立评审者。"),
        }
        out = os.path.join(HERE, "ab_result.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        print("=" * 66)
        print("A/B 能力对照（%d 个案例）" % len(CASES))
        print("=" * 66)
        print("%-20s %-12s %-12s %s" % ("指标", "A 有技能", "B 裸模型", "增量"))
        print("-" * 66)
        for r in rows:
            print("%-20s %-12s %-12s %+d" % (
                r["metric"], "是" if r["A_with_skill"] else "否",
                "否(结构性)" if not r["B_bare_model"] else "是", r["delta"]))
        print("-" * 66)
        print("能力增量：%d/%d 项" % (gained, len(rows)))
        print("\nA 组实测证据：", json.dumps(a["_evidence"], ensure_ascii=False))
        print("\n⚠️ 边界：", result["caveat"])
        print("\n报告已写：", out)
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
