#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI 层矩阵探针：**逐字段**脏 × 全部命令。

为什么不能只做「全字段脏」：全字段脏会把 `kind` 也弄脏，而 `_find_duplicate` 首行
`if rec.get("kind") != "error": continue` 会**提前跳过**——夹具没到达被测那一行，
得到的是「无崩溃」的**假绿**（本轮实测踩中）。
故按 pre-listing-audit 的「入口 × 字段 × 脏形态」逐字段跑。

每个 (命令, 字段) 用独立临时数据目录。
"""
import itertools
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "auto-error-recovery", "scripts")
PY = sys.executable

# 记录侧字段（基准记录里其余字段都是**合法值**，只脏一个）
REC_FIELDS = ["message", "context", "command", "evidence", "resolution", "reflection",
              "tool", "project", "task", "fingerprint", "type", "root_cause", "severity",
              "status", "timestamp", "id", "resolved_at", "redact_rules", "success"]
KB_FIELDS = ["id", "pattern", "fix", "error_type", "tags", "created_at", "updated_at",
             "stale_reason", "hit_count", "status"]
DIRTY = [123, ["dirty"], None]

BASE_REC = {
    "kind": "error", "type": "code_error", "root_cause": "carelessness",
    "severity": "high", "timestamp": "2026-10-03T10:00:00+08:00", "status": "open",
    "message": "boom probe alpha", "reflection": "我应当先读文件再改代码",
    "fingerprint": "fp_probe", "id": "dirtyrec1", "resolved_at": "2026-10-03T11:00:00+08:00",
    "redact_rules": ["bearer"], "project": "proj", "task": "task", "tool": "tool",
    "command": "echo hi", "context": "ctx", "evidence": "ev", "resolution": "res",
    "success": True,
}
BASE_KB = {
    "id": "dirtykb1", "pattern": "boom probe alpha beta", "fix": "do the fix",
    "error_type": "code_error", "tags": ["t1"], "created_at": "2026-08-01T00:00:00+08:00",
    "updated_at": "2026-08-01T00:00:00+08:00", "stale_reason": "", "hit_count": 3,
    "success_count": 1, "fail_count": 0, "status": "active",
}

CMDS = [
    ("error_logger.py", ["log", "--type", "code_error", "--message", "probe"]),
    ("error_logger.py", ["feedback", "--message", "probe", "--finding", "f"]),
    ("error_logger.py", ["self-review", "--message", "probe", "--finding", "f"]),
    ("error_logger.py", ["query", "--limit", "5"]),
    ("error_logger.py", ["hotspots"]),
    ("error_logger.py", ["stats"]),
    ("error_logger.py", ["metrics"]),
    ("error_logger.py", ["resolve", "--id", "dirtyrec1", "--success", "true",
                         "--resolution", "res"]),
    ("error_logger.py", ["verify", "--id", "dirtyrec1"]),
    ("error_logger.py", ["delete", "--id", "dirtyrec1", "--yes"]),
    ("error_logger.py", ["purge", "--status", "open", "--yes"]),
    ("error_logger.py", ["archive", "--status", "open"]),
    ("knowledge_base.py", ["add", "--pattern", "probe pattern zz", "--fix", "f",
                           "--error-type", "code_error"]),
    ("knowledge_base.py", ["query", "--message", "probe"]),
    ("knowledge_base.py", ["list"]),
    ("knowledge_base.py", ["top"]),
    ("knowledge_base.py", ["preflight", "--task-type", "code"]),
    ("knowledge_base.py", ["mark-stale", "--id", "dirtykb1", "--reason", "probe"]),
    ("knowledge_base.py", ["prune"]),
    ("knowledge_base.py", ["stats"]),
    ("knowledge_base.py", ["export", "--format", "json",
                           "--out", os.devnull.replace("nul", "tmp_probe.json")]),
    ("self_review.py", ["checklist"]),
    ("self_review.py", ["review"]),
    ("self_review.py", ["stale-check"]),
    ("self_review.py", ["improvement-plan"]),
    ("self_review.py", ["report", "--days", "7"]),
    ("self_review.py", ["trend"]),
    ("self_review.py", ["blind-spots"]),
    ("self_review.py", ["session-start", "--task-type", "code"]),
    ("self_review.py", ["guardrails", "--dry-run"]),
    ("error_analyzer.py", ["analyze", "--message", "probe"]),
]


def make_dir(tag, field, shape, side):
    d = tempfile.mkdtemp(prefix="aer_cm_%s_" % tag)
    rec = dict(BASE_REC)
    kb = dict(BASE_KB)
    if side == "rec" and field:
        rec[field] = shape
    if side == "kb" and field:
        kb[field] = shape
    with open(os.path.join(d, "errors.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(d, "knowledge_base.json"), "w", encoding="utf-8") as f:
        json.dump({"entries": [kb]}, f, ensure_ascii=False, indent=2)
    return d


def main():
    bad = {}
    n = 0
    for script, args in CMDS:
        cmd = args[0]
        # 记录侧逐字段脏 + 知识库侧逐字段脏（都跑同一命令）
        for side, fields in (("rec", REC_FIELDS), ("kb", KB_FIELDS)):
            for field in fields:
                for shape in DIRTY:
                    n += 1
                    d = make_dir("%s_%s_%s" % (cmd, side, field), field, shape, side)
                    env = dict(os.environ, AER_DATA_DIR=d, PYTHONDONTWRITEBYTECODE="1")
                    try:
                        r = subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + args,
                                           capture_output=True, text=True, encoding="utf-8",
                                           errors="replace", env=env, timeout=90)
                    except subprocess.TimeoutExpired:
                        bad.setdefault("%s %s" % (script, cmd), []).append(
                            "%s/%s=%r :: TIMEOUT" % (side, field, shape))
                        continue
                    blob = (r.stdout or "") + (r.stderr or "")
                    if r.returncode != 0 or "Traceback" in blob:
                        err = ""
                        for ln in (r.stderr or "").splitlines():
                            if "Error:" in ln:
                                err = ln.strip()
                        bad.setdefault("%s %s" % (script, cmd), []).append(
                            "%s/%s=%r :: %s" % (side, field, json.dumps(shape,
                                                                        ensure_ascii=False),
                                                err[:80] or ("rc=%d" % r.returncode)))
    print("=== CLI 层逐字段脏：失败的命令 ===")
    print("（共 %d 次运行）\n" % n)
    for k in sorted(bad):
        paths = bad[k]
        kinds = sorted({p.split(":: ")[-1].split(":")[0] for p in paths})
        print("%s —— %d 条，异常 %s" % (k, len(paths), kinds))
        for p in paths[:5]:
            print("    %s" % p)
        if len(paths) > 5:
            print("    … 另有 %d 条" % (len(paths) - 5))
        print()
    print("合计 %d 条崩溃路径（%d 次运行）" % (sum(len(v) for v in bad.values()), n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
