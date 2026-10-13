#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核查 qoder v1.7.7/v1.7.8 的主张是否也适用于我们（确定性构造，全部只读我们的代码）。"""
import os
import subprocess
import sys
import tempfile
import unittest.mock as mk

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "auto-error-recovery", "scripts")
PY = sys.executable

MSG = "FileNotFoundError: [Errno 2] No such file or directory: '/home/user/my project/main.py'"


def run(script, *args, data=None):
    env = dict(os.environ, AER_DATA_DIR=data, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=90)


def main():
    d = tempfile.mkdtemp(prefix="aer_xcheck_")
    print("=== ① F1 类：同一条报错，analyze 与 hotspots 是否给出同一个文件名 ===")
    r1 = run("error_analyzer.py", "analyze", "--message", MSG, data=d)
    import json
    try:
        file_analyze = json.loads(r1.stdout).get("key_info", {}).get("file")
    except Exception as e:
        file_analyze = "解析失败 %s" % e
    run("error_logger.py", "log", "--type", "code_error", "--message", MSG, data=d)
    r2 = run("error_logger.py", "hotspots", data=d)
    try:
        h = json.loads(r2.stdout)
        keys = []
        for k in ("top_files", "top_file", "files"):
            v = h.get(k)
            if isinstance(v, list):
                keys = [x.get("name") if isinstance(x, dict) else x for x in v]
                break
            if isinstance(v, dict):
                keys = list(v.keys())
                break
        if not keys:
            keys = [k for k in h if "file" in k.lower()]
    except Exception as e:
        keys = ["解析失败 %s" % e]
    print("   analyze  key_info.file  = %r" % (file_analyze,))
    print("   hotspots 的文件聚合键  = %r" % (keys,))
    same = file_analyze in keys if isinstance(file_analyze, str) else False
    print("   >>> 两者一致：%s %s" % (same, "✅" if same else "❌ 同一事实两个答案"))

    print()
    print("=== ② F4 类：rotate_reports 遇到 getmtime 失败会怎样 ===")
    sys.path.insert(0, SCRIPTS)
    os.environ["AER_DATA_DIR"] = d
    import importlib
    import self_review as SR
    importlib.reload(SR)
    rd = SR.reports_dir()
    os.makedirs(rd, exist_ok=True)
    for i, name in enumerate(("2026-01-01-weekly.md", "2026-01-02-weekly.md", "2026-01-03-weekly.md")):
        p = os.path.join(rd, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("x")
        os.utime(p, (1000 + i, 1000 + i))
    real = os.path.getmtime

    def boom(p):
        if os.path.basename(p) == "2026-01-01-weekly.md":
            raise OSError(13, "Permission denied")
        return real(p)

    with mk.patch.object(os.path, "getmtime", side_effect=boom):
        try:
            out = SR.rotate_reports(1)
            print("   rotate_reports 返回 = %r  ✅ 未崩" % (out,))
        except Exception as e:
            print("   ❌ 抛异常：%s: %s" % (type(e).__name__, e))

    print()
    print("=== ③ F7 类：archive 回滚失败时是否仍报 rolled_back:true ===")
    import error_logger as EL
    importlib.reload(EL)
    d2 = tempfile.mkdtemp(prefix="aer_xcheck2_")
    os.environ["AER_DATA_DIR"] = d2
    importlib.reload(EL)
    for i in range(4):
        EL.cmd_log(type("A", (), {"type": "code_error", "message": "boom %d" % i,
                                  "context": "", "root_cause": "", "reflection": "",
                                  "tool": "", "cmd": "", "cwd": os.getcwd(), "task": "",
                                  "project": "", "severity": "medium", "auto_cause": False,
                                  "no_redact": False})())
    real_w = EL._atomic_write_lines
    calls = {"n": 0}

    def flaky(path, lines):
        calls["n"] += 1
        if calls["n"] >= 2:          # 第 2 次起（主日志收缩 + 归档回滚）都失败
            raise OSError(28, "No space left on device")
        return real_w(path, lines)

    with mk.patch.object(EL, "_atomic_write_lines", side_effect=flaky):
        try:
            EL.cmd_archive(type("A", (), {"status": "open", "before": "", "kind": "",
                                          "dry_run": False, "yes": True})())
        except SystemExit:
            pass
        except Exception as e:
            print("   (cmd_archive 抛 %s)" % type(e).__name__)

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
