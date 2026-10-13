"""字段完整的 CLI 层脏数据探针（v1.9.9）——针对 error_logger.py。

为什么重做：v1.9.2 的 CLI 探针用**硬写的 REC_FIELDS（19 项）**，而 `make_record`
的字段集 + 调用方传入的 extra 键**更多**。实测漏了 9 项：
  cwd / suggested_kb_ids / kb_id / kb_adopted / kb_outcome /
  duplicate_of / duplicate_similarity / auto_cause / redact_skipped
其中 `cwd` 与 `suggested_kb_ids` 恰好在**写路径**上，各造成一条真缺陷
（`verify` / `resolve` 裸栈）。**这是 v1.9.6「表本身不完整」教训在探针层的重演。**

本探针的字段表**从 make_record 的源码推导 + 已知 extra 键**，不再手抄。
"""
import itertools
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "auto-error-recovery")
SCRIPTS = os.path.join(SKILL, "scripts")
PY = sys.executable

# ---- 字段表：从 make_record 源码推导 + 已知 extra 键 ----
COMMON_SRC = open(os.path.join(SCRIPTS, "common.py"), encoding="utf-8").read()
_i = COMMON_SRC.index("def make_record(")
_j = COMMON_SRC.index("\ndef ", _i + 10)
BODY = COMMON_SRC[_i:_j]
DERIVED = set()
for line in BODY.splitlines():
    line = line.strip()
    if line.startswith('"') and '":' in line:
        DERIVED.add(line.split('"')[1])
    if 'extra.pop("' in line:
        DERIVED.add(line.split('extra.pop("')[1].split('"')[0])
# 调用方（error_logger / 其他脚本）以 **extra 传入的键
KNOWN_EXTRA = {"cwd", "suggested_kb_ids", "kb_id", "kb_adopted", "kb_outcome",
               "duplicate_of", "duplicate_similarity", "auto_cause",
               "redact_skipped", "redact_rules", "success"}
FIELDS = sorted(DERIVED | KNOWN_EXTRA)
print("探针字段表（%d 项，由源码推导）：%s" % (len(FIELDS), ", ".join(FIELDS)))
missing = sorted(KNOWN_EXTRA - DERIVED)
print("  其中 extra 键：%s" % ", ".join(missing))

SHAPES = [123, ["dirty"], {"k": 1}, None, True]

BASE = {"kind": "error", "type": "code_error", "message": "probe msg",
        "severity": "high", "status": "open", "root_cause": "carelessness",
        "timestamp": "2026-10-09T10:00:00+08:00", "id": "dirtyrec",
        "command": "definitely_not_a_real_binary_xyz"}

# 命令与参数（dirtyrec 是被脏化的那条）
CMDS = [
    ("log", ["log", "--type", "code_error", "--message", "probe"]),
    ("feedback", ["feedback", "--message", "probe", "--context", "c"]),
    ("self-review", ["self-review", "--finding", "f"]),
    ("query", ["query"]),
    ("stats", ["stats"]),
    ("hotspots", ["hotspots"]),
    ("metrics", ["metrics"]),
    ("resolve", ["resolve", "--id", "dirtyrec", "--resolution", "r", "--success", "false"]),
    ("verify", ["verify", "--id", "dirtyrec", "--yes"]),
    ("delete", ["delete", "--id", "dirtyrec", "--dry-run"]),
    ("purge", ["purge", "--dry-run"]),
    ("archive", ["archive", "--dry-run"]),
]

KB = {"entries": [{"id": "kb_1", "pattern": "p", "fix": "f", "error_type": "code_error",
                   "tags": [], "created_at": "2026-09-01T00:00:00+08:00",
                   "hit_count": 0, "status": "active"}]}

hits = []
total = 0
for field, shape in itertools.product(FIELDS, SHAPES):
    d = tempfile.mkdtemp(prefix="probe_")
    rec = dict(BASE)
    rec[field] = shape
    with open(os.path.join(d, "errors.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(os.path.join(d, "knowledge_base.json"), "w", encoding="utf-8") as f:
        json.dump(KB, f, ensure_ascii=False)
    env = dict(os.environ, AER_DATA_DIR=d, PYTHONDONTWRITEBYTECODE="1")
    for name, argv in CMDS:
        if field == "command" and name == "verify":
            continue          # command 脏时 verify 会早返回，测不到 cwd 之后的行
        total += 1
        try:
            r = subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py")] + argv,
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=60)
        except subprocess.TimeoutExpired:
            hits.append((field, shape, name, "TIMEOUT", ""))
            continue
        blob = (r.stdout or "") + (r.stderr or "")
        if "Traceback" in blob:
            last = [l for l in blob.splitlines() if l.strip()][-1][:110]
            hits.append((field, shape, name, "rc=%d" % r.returncode, last))

print("\n运行 %d 次；崩溃路径 %d 条" % (total, len(hits)))
for h in hits:
    print("  %-22s %-12s %-12s %-6s %s" % (h[0], repr(h[1]), h[2], h[3], h[4]))
if not hits:
    print("  （无）")
