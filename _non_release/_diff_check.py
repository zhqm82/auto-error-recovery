# -*- coding: utf-8 -*-
"""差分验证：**上一个发布版** vs 当前工作树 —— 同一夹具、同一命令序列，逐字节比对。

判据：归一化（随机 id / 时间戳 / 临时目录路径）后，两者 rc + stdout + stderr
必须**完全一致**。任一不一致即为「行为变更」，本轮改动即判失败。

基线来源（2026-10-13 改造 · 建议 P2）：
    此前基线固定指向手工快照 `_non_release/_refactor_bak/` —— 一次性装置，
    下次改动**忘换快照**就会得到「看似全绿实则无效」的读数（比的是两个旧版本）。
    现改为**解压 `dist/` 里的发布包**：
      · 默认 = dist 中**低于当前版本**的最高版本（自动对齐发布节奏，零维护）；
      · `--baseline <x.y.z>` 可显式指定；
      · `--baseline-list` 只列出可用基线，不跑测试。

用法：
    python -B _non_release/_diff_check.py                  # 基线=上一个发布版
    python -B _non_release/_diff_check.py --baseline 1.10.2
    python -B _non_release/_diff_check.py --only "--since"  # 只跑匹配标签的子集
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(HERE, ".."))
SKILL = os.path.join(PROJ, "auto-error-recovery")
NEW = os.path.join(SKILL, "scripts")
DIST = os.path.join(PROJ, "dist")
PY = sys.executable
CWD = tempfile.mkdtemp(prefix="aer_diff_cwd_")


def current_version():
    with io.open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
        return re.search(r"^version:\s*(\S+)", f.read(), re.M).group(1)


def available_baselines():
    """dist 里的全部版本，升序。"""
    out = []
    if not os.path.isdir(DIST):
        return out
    for fn in os.listdir(DIST):
        m = re.match(r"auto-error-recovery-(\d+\.\d+\.\d+)\.zip$", fn)
        if m:
            out.append((tuple(int(x) for x in m.group(1).split(".")), m.group(1)))
    out.sort()
    return out


def resolve_baseline(explicit):
    """返回 (版本号, 解压出的 scripts 目录, 临时根)。调用方负责清理临时根。"""
    av = available_baselines()
    if explicit:
        ver = explicit
        if ver not in [v for _, v in av]:
            raise SystemExit("ERROR: dist 里没有版本 %s。可用：%s"
                             % (ver, ", ".join(v for _, v in av)))
    else:
        cur = tuple(int(x) for x in current_version().split("."))
        lower = [v for k, v in av if k < cur]
        if not lower:
            raise SystemExit("ERROR: dist 里没有低于当前版本 %s 的发布包；"
                             "请用 --baseline 显式指定。" % current_version())
        ver = lower[-1]
    tmp = tempfile.mkdtemp(prefix="aer_diff_base_")
    with zipfile.ZipFile(os.path.join(DIST, "auto-error-recovery-%s.zip" % ver)) as z:
        z.extractall(tmp)
    old = os.path.join(tmp, "auto-error-recovery", "scripts")
    if not os.path.isdir(old):
        raise SystemExit("ERROR: %s 里没有 auto-error-recovery/scripts/" % ver)
    return ver, old, tmp


if len(sys.argv) > 1 and sys.argv[1] == "--baseline-list":
    print("当前版本: %s" % current_version())
    for _, v in available_baselines():
        print("  %s" % v)
    sys.exit(0)

_EXPLICIT = None
_ONLY = None
_i = 1
while _i < len(sys.argv):
    if sys.argv[_i] == "--baseline-list":
        print("当前版本: %s" % current_version())
        for _, v in available_baselines():
            print("  %s" % v)
        sys.exit(0)
    elif sys.argv[_i] == "--baseline" and _i + 1 < len(sys.argv):
        _EXPLICIT = sys.argv[_i + 1]
        _i += 2
    elif sys.argv[_i] == "--only" and _i + 1 < len(sys.argv):
        _ONLY = re.compile(sys.argv[_i + 1])
        _i += 2
    else:
        raise SystemExit("ERROR: 未知参数 %r（可用：--baseline <ver> | "
                         "--baseline-list | --only <regex>）" % sys.argv[_i])

BASE_VER, OLD, _BASE_TMP = resolve_baseline(_EXPLICIT)
print("基线版本: %s（解压自 dist/auto-error-recovery-%s.zip）" % (BASE_VER, BASE_VER))
print("当前版本: %s\n" % current_version())

FIXTURE_ERRORS = [
    {"kind": "error", "type": "code_error", "message": "FileNotFoundError: [Errno 2] No such file or directory: '/app/main.py'",
     "severity": "high", "status": "open", "root_cause": "carelessness", "id": "e1",
     "timestamp": "2026-03-01T09:30:00Z", "reflection": "先检查路径再执行", "task": "t1", "project": "p1",
     "fingerprint": "code_error|filenotfounderror"},
    {"kind": "error", "type": "tool_error", "message": "bash: pip: command not found",
     "severity": "medium", "status": "resolved", "root_cause": "environment", "id": "e2",
     "timestamp": "2026-03-02T10:00:00+08:00", "resolution": "改用 python -m pip",
     "task": "t2", "project": "p2", "fingerprint": "tool_error|pip"},
    {"kind": "feedback", "type": "", "message": "输出格式不对，请用表格",
     "severity": "low", "status": "open", "root_cause": "user_feedback", "id": "e3",
     "timestamp": "2026-03-03T11:00:00+08:00", "project": "p1"},
    {"kind": "error", "type": "code_error", "message": "SyntaxError: invalid syntax",
     "severity": "critical", "status": "open", "root_cause": "carelessness", "id": "e4",
     "timestamp": "not-a-timestamp", "fingerprint": "code_error|syntaxerror"},
]

FIXTURE_KB = {
    "version": 2, "last_maintained": "2026-03-01T00:00:00+08:00",
    "entries": [
        {"id": "kb_0001", "error_type": "code_error", "pattern": "FileNotFoundError no such file",
         "fix": "先 os.path.exists 再打开", "status": "active", "hits": 3,
         "success_count": 2, "fail_count": 1, "created_at": "2026-01-01T00:00:00+08:00",
         "reflection": "路径判断前置于打开操作", "tags": ["file"]},
        {"id": "kb_0002", "error_type": "tool_error", "pattern": "command not found",
         "fix": "用 python -m 形式调用", "status": "active", "hits": 1,
         "success_count": 0, "fail_count": 0, "created_at": "2026-02-01T00:00:00+08:00",
         "reflection": "环境 PATH 不稳定时走模块入口", "tags": ["env"]},
        {"id": "kb_0003", "error_type": "code_error", "pattern": "SyntaxError invalid syntax",
         "fix": "跑 py_compile 提前发现", "status": "stale", "hits": 0,
         "success_count": 0, "fail_count": 0, "created_at": "2025-01-01T00:00:00+08:00",
         "reflection": "提交前编译检查", "tags": ["lint"]},
    ],
}


def seed(data_dir):
    os.makedirs(data_dir, exist_ok=True)
    with io.open(os.path.join(data_dir, "errors.jsonl"), "w", encoding="utf-8", newline="") as f:
        for r in FIXTURE_ERRORS:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with io.open(os.path.join(data_dir, "knowledge_base.json"), "w", encoding="utf-8", newline="") as f:
        json.dump(FIXTURE_KB, f, ensure_ascii=False, indent=2)


# (标签, argv, 是否写命令)
CMDS = [
    ("el stats", ["error_logger.py", "stats"], False),
    ("el stats --since", ["error_logger.py", "stats", "--since", "2026-01-01T00:00:00+08:00"], False),
    ("el query --limit 2", ["error_logger.py", "query", "--limit", "2"], False),
    ("el query --type", ["error_logger.py", "query", "--type", "code_error"], False),
    ("el query --limit 0", ["error_logger.py", "query", "--limit", "0"], False),
    ("el hotspots", ["error_logger.py", "hotspots", "--top", "3"], False),
    ("el metrics", ["error_logger.py", "metrics"], False),
    ("el metrics --since", ["error_logger.py", "metrics", "--since", "2026-01-01"], False),
    ("el archive dry", ["error_logger.py", "archive", "--before", "2026-06-01", "--dry-run"], False),
    ("el archive nofilter", ["error_logger.py", "archive"], False),
    ("el purge dry", ["error_logger.py", "purge", "--status", "resolved", "--dry-run"], False),
    ("el reclaim", ["error_logger.py", "reclaim"], False),
    ("el delete dry", ["error_logger.py", "delete", "--id", "e1", "--dry-run"], False),
    ("kb stats", ["knowledge_base.py", "stats"], False),
    ("kb query", ["knowledge_base.py", "query", "--message", "FileNotFoundError no such file", "--top", "3", "--min-score", "0.3"], False),
    ("kb top", ["knowledge_base.py", "top", "--n", "5"], False),
    ("kb top rate", ["knowledge_base.py", "top", "--sort", "success_rate", "--n", "5"], False),
    ("kb preflight", ["knowledge_base.py", "preflight", "--n", "3"], False),
    ("kb list", ["knowledge_base.py", "list"], False),
    ("kb prune dry", ["knowledge_base.py", "prune", "--dry-run"], False),
    ("kb export", ["knowledge_base.py", "export", "--format", "json", "--out", "@TMP@/kb_out.json"], False),
    ("sr checklist", ["self_review.py", "checklist", "--task-type", "code"], False),
    ("sr review", ["self_review.py", "review", "--days", "30"], False),
    ("sr review 0", ["self_review.py", "review", "--days", "0"], False),
    ("sr trend", ["self_review.py", "trend", "--days", "30"], False),
    ("sr blind-spots", ["self_review.py", "blind-spots"], False),
    ("sr improvement-plan", ["self_review.py", "improvement-plan", "--days", "30"], False),
    ("sr stale-check", ["self_review.py", "stale-check"], False),
    ("sr guardrails", ["self_review.py", "guardrails", "--days", "30"], False),
    ("sr session-start", ["self_review.py", "session-start", "--task-type", "code", "--keywords", "build"], False),
    ("sr report json", ["self_review.py", "report", "--format", "json", "--days", "30", "--output", "@TMP@/rep.json"], False),
    ("ea analyze", ["error_analyzer.py", "analyze", "--message", "FileNotFoundError: [Errno 2] No such file: /app/main.py", "--output", "text"], False),
    ("ea classify", ["error_analyzer.py", "classify", "--message", "ModuleNotFoundError: No module named 'requests'"], False),
    ("af fix dry", ["auto_fix.py", "fix", "--message", "ModuleNotFoundError: No module named 'requests'", "--dry-run"], False),
    # 写命令（各跑在独立副本上）
    ("el log autocause", ["error_logger.py", "log", "--type", "code_error", "--message", "boom /app/x.py", "--auto-cause"], True),
    ("el log plain", ["error_logger.py", "log", "--type", "tool_error", "--message", "boom cmd", "--context", "ctx"], True),
    ("el feedback", ["error_logger.py", "feedback", "--message", "不对，重来", "--context", "交付后"], True),
    ("el self-review", ["error_logger.py", "self-review", "--finding", "清单未走", "--severity", "high"], True),
    ("el resolve", ["error_logger.py", "resolve", "--id", "e2", "--resolution", "改用 python -m pip", "--success", "true", "--evidence", "重跑 exit 0", "--root-cause", "environment"], True),
    ("kb add", ["knowledge_base.py", "add", "--pattern", "boom error", "--fix", "重启服务", "--error-type", "code_error"], True),
    ("kb mark-stale", ["knowledge_base.py", "mark-stale", "--id", "kb_0002", "--reason", "环境已变"], True),
]

RE_ID = re.compile(r"\b[0-9a-f]{12}\b")
RE_TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?")
RE_HEX = re.compile(r"\b[0-9a-f]{32,}\b")


def norm(text, tmp):
    if not text:
        return text
    t = text
    # 数据目录会以多种形态出现：原生、正斜杠、JSON 转义（反斜杠加倍）
    for v in sorted({tmp, tmp.replace("\\", "/"), tmp.replace("\\", "\\\\"),
                     tmp.replace("\\", "\\\\").replace("/", "\\/")},
                    key=len, reverse=True):
        if v:
            t = t.replace(v, "<TMP>")
    t = RE_HEX.sub("<HEX>", t)
    t = RE_TS.sub("<TS>", t)
    t = RE_ID.sub("<ID>", t)
    return t


def run(scripts_dir, argv, data_dir):
    a = [PY, "-S", os.path.join(scripts_dir, argv[0])] + [
        x.replace("@TMP@", data_dir) for x in argv[1:]]
    env = dict(os.environ)
    env["AER_DATA_DIR"] = data_dir
    env.pop("PYTHONPATH", None)
    p = subprocess.run(a, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=CWD, env=env, timeout=120)
    return p.returncode, norm(p.stdout, data_dir), norm(p.stderr, data_dir)


fails = []
ran = 0
for label, argv, is_write in CMDS:
    if _ONLY and not _ONLY.search(label):
        continue
    ran += 1
    base = tempfile.mkdtemp(prefix="aer_diff_")
    d_old = os.path.join(base, "old")
    d_new = os.path.join(base, "new")
    seed(d_old)
    seed(d_new)
    r_old = run(OLD, argv, d_old)
    r_new = run(NEW, argv, d_new)
    ok = (r_old == r_new)
    print("  %-22s %s" % (label, "一致 ✓" if ok else "**不一致 ✗**"))
    if not ok:
        fails.append((label, r_old, r_new))
        for i, nm in enumerate(("rc", "stdout", "stderr")):
            if r_old[i] != r_new[i]:
                print("      [%s] OLD=%r" % (nm, str(r_old[i])[:300]))
                print("      [%s] NEW=%r" % (nm, str(r_new[i])[:300]))
    shutil.rmtree(base, ignore_errors=True)

shutil.rmtree(_BASE_TMP, ignore_errors=True)
shutil.rmtree(CWD, ignore_errors=True)

print("\n=== 差分结果：%d/%d 一致（基线 %s → 当前 %s）==="
      % (ran - len(fails), ran, BASE_VER, current_version()))
if fails:
    print("不一致清单:", [f[0] for f in fails])
    sys.exit(1)
