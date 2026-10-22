#!/usr/bin/env python3
"""冒烟子集：约 3 秒跑完**关键路径**，用于 pre-commit / 快速自检。

为什么不给 run_all.py 加 `--smoke`：
断言里的 `cond` 在调用 `check()` **之前**就已求值，所以在 `check()` 内部过滤
只是「不打印」，慢活（子进程）早就跑完了 —— 省不出时间。
要做真正的跳过，得在每个块外面套 `if not SMOKE:`，那是**40+ 处侵入式改动**，
为了让一条 P3 级的便利功能去动 8000 行套件，风险收益不划算。

故改为**独立脚本**：只挑「错了会导致数据损坏或安全失守」的几条，
直接调函数/单次 CLI，不做全量覆盖。

定位说明（诚实）：
  · 冒烟**不是**交付闸门 —— 交付必须跑 run_all.py 全量（597 项）；
  · 冒烟只回答「我这次改动有没有把最要命的东西弄坏」。
退出码：0 全过 / 1 有失败。
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

TMP = tempfile.mkdtemp(prefix="aer_smoke_")
os.environ["AER_DATA_DIR"] = TMP
PY = sys.executable

PASS, FAIL = 0, 0
_SECTION = ["(未进入任何分节)"]


def section(name):
    """标记当前分节。崩溃时用来定位「崩在哪一节」，而不是只留一个裸栈。"""
    _SECTION[0] = name
    print("\n=== %s ===" % name)


def ck(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("[PASS] " + name)
    else:
        FAIL += 1
        print("[FAIL] " + name + (" -- " + str(detail)[:160] if detail else ""))


def cli(script, *args):
    env = dict(os.environ)
    env["AER_DATA_DIR"] = TMP
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=60, cwd=TMP)


def main():
    import common as C
    import error_logger as EL
    import error_analyzer as EA

    section("1. 安全护栏（错了会真的执行危险命令）")
    for label, cmd in [("rm -r -f", "rm -r -f /tmp/x"),
                       ("sh -lc", 'sh -lc "rm -rf /x"'),
                       ("sudo + 内联 SQL", 'sudo sqlite3 db "drop table t"')]:
        ck("护栏拦截 %s" % label, bool(EL._verify_guard_reasons(cmd)), cmd)
    ck("护栏不误拦「引号内的文案」",
       not EL._verify_guard_reasons('git commit -m "rm -rf /"'))

    section("2. 数据完整性（错了会静默丢数据）")
    _clean, _n = C.sanitize_nonfinite({"x": float("nan"), "y": [float("inf")]})
    ck("非有限浮点被净化且计数", _n == 2 and _clean == {"x": None, "y": [None]}, _n)
    p = os.path.join(TMP, "smoke.json")
    C.atomic_write_json(p, {"x": float("nan")})
    raw = open(p, encoding="utf-8").read()
    ck("落盘产物不含 NaN（跨语言下游可解析）", "NaN" not in raw, raw.replace("\n", "")[:60])
    ck("success_rate 归一脏计数", abs(C.success_rate("3", "1") - 0.75) < 1e-9
       and C.success_rate("many", 1) is None)
    rec = C.make_record("error", "code_error", "smoke")
    ck("make_record 核心字段齐全",
       all(k in rec for k in ("id", "timestamp", "severity", "fingerprint", "status")))
    lp = os.path.join(TMP, "smoke.jsonl")
    with open(lp, "w", encoding="utf-8") as f:
        f.write('{"id":"a","timestamp":"2026-10-01T00:00:00+08:00","message":"ok"}\n')
        f.write("{ this is not json }\n")
    ck("坏行不影响好行读取", len(C.read_records(lp)) == 1)

    section("3. 危险路径（错了会让闸门变成崩溃点）")
    ok, _t, _w = C.safe_create_dir_target("D:\\data\\out", base=TMP)
    ck("跨盘符被安全拒绝而非抛异常", ok is False, _w)
    ck("root 内正常子目录仍放行",
       C.safe_create_dir_target("a/b", base=TMP)[0] is True)

    section("4. CLI 契约（错了调用方解析不到 JSON）")
    r = cli("knowledge_base.py", "stats")
    ck("knowledge_base stats 守 JSON 契约",
       r.returncode == 0 and json.loads(r.stdout or "{}").get("ok") is True,
       "rc=%s" % r.returncode)
    r = cli("error_analyzer.py", "analyze", "--message", "Permission denied")
    ck("analyze 守 JSON 契约",
       r.returncode == 0 and json.loads(r.stdout or "{}").get("category") == "permission",
       "rc=%s" % r.returncode)
    r = cli("error_logger.py", "stats")
    ck("error_logger stats 守 JSON 契约",
       r.returncode == 0 and json.loads(r.stdout or "{}").get("ok") is True,
       "rc=%s" % r.returncode)

    section("5. 交付包卫生（错了会污染上架包）")
    allow = {"CHANGELOG.md", "LICENSE.txt", "RELEASE.md", "SKILL.md",
             "references", "scripts", "templates", "test"}
    extra = sorted(set(os.listdir(SKILL_DIR)) - allow)
    ck("交付包顶层无多余条目", not extra, extra)

    print("\n==== SMOKE %d/%d passed ====" % (PASS, PASS + FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as _e:
        # v1.11.2：断言表达式本身抛异常时（如脏值让 `-` 变成 str 与 int 相减），
        # 旧实现直接冒裸栈 → 后续检查被**静默跳过**：rc=1 却没有 [FAIL] 行，
        # 看日志的人只能猜崩在哪。现改为转成一条**带分节名**的 FAIL，保持「失败可归因」。
        ck("<分节内抛异常>", False,
           "%s | %s: %s" % (_SECTION[0], type(_e).__name__, _e))
        rc = 1
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
