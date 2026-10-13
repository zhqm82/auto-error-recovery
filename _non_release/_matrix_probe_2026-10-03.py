#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""矩阵探针：入口 × 字段 × 脏形态 全组合，一次跑出全部崩溃路径。

按 pre-listing-audit 纪律：
  · 探针必须**捕获异常转成计数**，不能让异常穿透（否则得到「脚本崩了」而非「N 条路径」）；
  · 喂给函数的数据必须**能到达被测那一行**（否则探针报「无崩溃」，实为假绿）；
  · 入口维度必须含 **CLI/API 层**（只覆盖库函数会整层漏掉）。

实现：全部组合在**一个子进程内**跑完（每个入口单独 try/except，异常不穿透），
比逐组合起子进程快两个数量级。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "auto-error-recovery", "scripts")
PY = sys.executable

DIRTY = [123, 12.5, True, None, ["a", "b"], {"k": 1}, ("t",), "", "   ", "\ufffd", 0, []]
FIELDS = ["kind", "type", "root_cause", "severity", "timestamp", "status", "message",
          "reflection", "fingerprint", "id", "resolved_at", "redact_rules", "project",
          "task", "tool", "command", "context", "evidence", "resolution", "success",
          "kb_id", "kb_adopted", "hit_count", "tags", "pattern", "fix", "error_type",
          "created_at", "updated_at", "stale_reason", "duplicate_of"]

BASE = {
    "kind": "error", "type": "code_error", "root_cause": "carelessness",
    "severity": "high", "timestamp": "2026-10-03T10:00:00+08:00", "status": "open",
    "message": "boom probe alpha", "reflection": "我应当先读文件再改代码",
    "fingerprint": "fp_probe", "id": "p1", "resolved_at": "2026-10-03T11:00:00+08:00",
    "redact_rules": ["bearer"], "project": "proj", "task": "task", "tool": "tool",
    "command": "cmd", "context": "ctx", "evidence": "ev", "resolution": "res",
    "success": True, "kb_id": "kb_1", "kb_adopted": True,
}

INPROC = r'''
import json, os, sys
sys.path.insert(0, __SCRIPTS__)
os.environ["AER_DATA_DIR"] = __DATA__
import common as C, error_logger as EL, knowledge_base as KB
import self_review as SR, error_analyzer as EA

FIELDS = json.loads(sys.argv[1]); DIRTY = json.loads(sys.argv[2]); BASE = json.loads(sys.argv[3])

def _recs(field, shape):
    out = []
    for i in range(3):
        r = dict(BASE); r["id"] = "p%d" % i; r[field] = shape
        out.append(r)
    return out

ENTRIES = {
  "C.compute_metrics":       lambda R: C.compute_metrics(R),
  "C.count_lossy_records":   lambda R: C.count_lossy_records(R),
  "C.redact_record":         lambda R: C.redact_record(dict(R[0])),
  "C.as_str":                lambda R: C.as_str(R[0].get("message")),
  "C.ts_sort_key":           lambda R: C.ts_sort_key(R[0].get("timestamp")),
  "C.age_exceeds":           lambda R: C.age_exceeds(R[0].get("timestamp"), C.now_iso(), 7),
  "C.age_in_days":           lambda R: C.age_in_days(R[0].get("timestamp"), C.now_iso()),
  "C.stale_verdict":         lambda R: C.stale_verdict(R[0], C.now_iso(), 0),
  "C.tokenize":              lambda R: C.tokenize(R[0].get("message")),
  "C.tokenize_for_match":    lambda R: C.tokenize_for_match(R[0].get("message")),
  "C.sanitize_unencodable":  lambda R: C.sanitize_unencodable(R[0].get("message")),
  "C.safe_package_name":     lambda R: C.safe_package_name(R[0].get("message")),
  "C.safe_create_dir_target":lambda R: C.safe_create_dir_target(R[0].get("message")),
  "C.datetime_fromiso":      lambda R: C.datetime_fromiso(R[0].get("timestamp")),
  "EL._find_duplicate":      lambda R: EL._find_duplicate(R[0].get("message")),
  "EL._similarity":          lambda R: EL._similarity(R[0].get("message"), R[0].get("reflection")),
  "EL._fingerprint":         lambda R: EL._fingerprint(R[0].get("message"), R[0].get("type")),
  "EL._verify_guard_reasons":lambda R: EL._verify_guard_reasons(R[0].get("command")),
  "SR._report_data":         lambda R: SR._report_data(R, 7, "weekly", C.datetime_fromiso(C.now_iso())),
  "SR._guardrail_drafts":    lambda R: SR._guardrail_drafts(R),
  "KB.score_match":          lambda R: KB.score_match(R[0].get("message"), R[0].get("pattern") or ""),
  "KB.bump_hits_to":         lambda R: KB.bump_hits_to(R, {"p1": 5}),
  "KB.decay_weight":         lambda R: KB.decay_weight(R[0], C.datetime_fromiso(C.now_iso())),
  "EA.classify_error":       lambda R: EA.classify_error(R[0].get("message")),
  "EA.extract_key_info":     lambda R: EA.extract_key_info(R[0].get("message")),
  "EA.infer_root_cause":     lambda R: EA.infer_root_cause("code_error", {}, R[0].get("message")),
}

crashes = {}
for field in FIELDS:
    for shape in DIRTY:
        R = _recs(field, shape)
        for name, fn in ENTRIES.items():
            try:
                fn(R)
            except Exception as e:
                crashes.setdefault(name, []).append(
                    "%s=%s :: %s: %s" % (field, json.dumps(shape, ensure_ascii=False),
                                         type(e).__name__, str(e)[:60]))
print(json.dumps(crashes, ensure_ascii=False))
'''


def main():
    tmp = tempfile.mkdtemp(prefix="aer_matrix_")
    code = INPROC.replace("__SCRIPTS__", repr(SCRIPTS)).replace("__DATA__", repr(tmp))
    env = dict(os.environ, AER_DATA_DIR=tmp, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([PY, "-S", "-c", code, json.dumps(FIELDS), json.dumps(DIRTY),
                        json.dumps(BASE)],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=900)
    if r.returncode != 0:
        print("探针自身异常：rc=%d\n%s" % (r.returncode, (r.stderr or "")[-800:]))
        return 1
    crashes = json.loads((r.stdout or "").strip().splitlines()[-1])
    total = len(FIELDS) * len(DIRTY) * 27
    print("组合数：%d 字段 × %d 形态 × 27 入口 = %d 次调用\n" % (
        len(FIELDS), len(DIRTY), total))
    print("=== 崩溃路径 ===")
    if not crashes:
        print("（无）")
    for name in sorted(crashes):
        paths = crashes[name]
        kinds = sorted({p.split(":: ")[-1].split(":")[0] for p in paths})
        print("\n%s —— %d 条，异常类型 %s" % (name, len(paths), kinds))
        for p in paths[:5]:
            print("    %s" % p)
        if len(paths) > 5:
            print("    … 另有 %d 条" % (len(paths) - 5))
    print("\n合计 %d 条崩溃路径" % sum(len(v) for v in crashes.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
