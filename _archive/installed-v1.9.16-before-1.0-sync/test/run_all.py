#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto-error-recovery 确定性验证套件（铁律 1/3/5 的落点）。

不依赖第三方包、不依赖模型 API。覆盖：
  - 全部脚本语法编译（E4）
  - error_logger：log -> stats -> query -> resolve 闭环
  - knowledge_base：add -> query 命中 -> 去重检测 -> mark-stale 退出匹配
  - error_analyzer：已知模式归类与根因推断
  - self_review：交付前自检清单非空

数据写入隔离目录（AER_DATA_DIR），跑完清理。
退出码：任一断言失败 -> 1；全过 -> 0。
"""
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time as _time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
PY = sys.executable

CHECKS = []  # (name, ok, detail)


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if (detail and not cond) else ""))


def run(script, *args):
    env = dict(os.environ)
    env["AER_DATA_DIR"] = TMP
    # 显式 utf-8：脚本输出含中文（提示语 / 报告），不指定 encoding 会走
    # locale 默认编码（Windows 上是 cp936），中文可能被解成乱码甚至抛
    # UnicodeDecodeError——这与 aer_wrap 里刻意写 encoding="utf-8" 是同一个纪律。
    return subprocess.run(
        [PY, os.path.join(SCRIPTS, script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )


def _json(r):
    """解析子进程 stdout 为对象；失败返回 {}（与原先各处 try/except: pass 完全等价）。"""
    try:
        return json.loads(r.stdout)
    except Exception:
        return {}


def main():
    global TMP
    TMP = tempfile.mkdtemp(prefix="aer_test_")
    try:
        # 1) 语法编译（E4）
        for s in ["common.py", "error_logger.py", "error_analyzer.py",
                  "knowledge_base.py", "self_review.py", "auto_fix.py",
                  "aer_wrap.py"]:
            try:
                py_compile.compile(os.path.join(SCRIPTS, s), doraise=True)
                check(f"compile {s}", True)
            except py_compile.PyCompileError as e:
                check(f"compile {s}", False, str(e))

        # 2) error_logger 闭环
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "TypeError: unsupported operand", "--context", "adding str+int")
        j = None
        try:
            j = json.loads(r.stdout)
        except Exception:
            pass
        check("error_logger log returns id",
              r.returncode == 0 and j and j.get("ok") and j.get("id"), r.stdout[:120])
        eid = (j or {}).get("id", "")

        r = run("error_logger.py", "stats")
        js = _json(r)
        check("error_logger stats total>=1", js.get("total", 0) >= 1, str(js.get("total")))

        r = run("error_logger.py", "resolve", "--id", eid,
                "--resolution", "convert to int first", "--success", "true",
                "--root-cause", "carelessness", "--reflection", "check types before op",
                "--evidence", "reran with int() cast, no recurrence")
        jr = _json(r)
        check("error_logger resolve ok", jr.get("ok") is True, r.stdout[:120])

        r = run("error_logger.py", "query", "--limit", "5")
        jq = _json(r)
        found = any(rec.get("id") == eid for rec in jq.get("records", []))
        check("error_logger query finds recorded id", found)

        # 3) knowledge_base 添加 + 查询命中 + 去重 + stale
        r = run("knowledge_base.py", "add",
                "--pattern", "ModuleNotFoundError No module named requests",
                "--fix", "pip install requests",
                "--error-type", "code_error", "--tags", "python,deps")
        ja = _json(r)
        check("knowledge_base add ok", ja.get("ok") is True, r.stdout[:120])
        kid = (ja or {}).get("id", "")

        r = run("knowledge_base.py", "query",
                "--message", "ModuleNotFoundError: No module named 'requests'",
                "--top", "3", "--min-score", "0.3")
        jq = _json(r)
        hit = any(m.get("score", 0) >= 0.3 for m in jq.get("matches", []))
        check("knowledge_base query hits added pattern", hit,
              str([m.get("score") for m in jq.get("matches", [])]))

        r = run("knowledge_base.py", "add",
                "--pattern", "ModuleNotFoundError No module named requests library",
                "--fix", "pip install requests", "--error-type", "code_error", "--tags", "python")
        jd = _json(r)
        check("knowledge_base detects duplicate (no auto-add)",
              jd.get("duplicate") is True, r.stdout[:120])

        r = run("knowledge_base.py", "mark-stale", "--id", kid, "--reason", "test")
        check("knowledge_base mark-stale ok", r.returncode == 0)
        r = run("knowledge_base.py", "query",
                "--message", "ModuleNotFoundError: No module named 'requests'", "--top", "3")
        jq2 = _json(r)
        still = any(m.get("id") == kid for m in jq2.get("matches", []))
        check("knowledge_base stale excluded from query", not still)

        # 4) error_analyzer 归类（期望值取自脚本确定性逻辑）
        cases = [
            ("ModuleNotFoundError: No module named 'requests'", "missing_module", "knowledge_gap", True),
            ("Permission denied: cannot write file", "permission", "environment", True),
            ("DeprecationWarning: foo is deprecated, use bar", "unknown", "outdated_knowledge", False),
            ("ZeroDivisionError: division by zero", "runtime", "knowledge_gap", True),
            ("FileNotFoundError: [Errno 2] No such file or directory: 'config.yaml'", "missing_file", "carelessness", True),
            ("FileExistsError: [Errno 17] File exists: 'out'", "file_exists", "process_flaw", True),
        ]
        for msg, exp_cat, exp_rc, exp_auto in cases:
            r = run("error_analyzer.py", "analyze", "--message", msg, "--output", "json")
            j = _json(r)
            cat_ok = j.get("category") == exp_cat
            rc_ok = j.get("root_cause") == exp_rc
            auto_ok = j.get("auto_fixable") == exp_auto
            check(f"analyzer[{exp_cat}/{exp_rc}]", cat_ok and rc_ok and auto_ok,
                  f"got cat={j.get('category')} rc={j.get('root_cause')} auto={j.get('auto_fixable')}")

        # 回归护栏（v1.9.12）：#2 extract_key_info 行号/缺失模块抽取 + #4 result 单一构造点
        # #2：extract_key_info 用带默认值的 next(...) 替代裸 next(生成器)，避免
        # 匹配成功但所有捕获组均为 falsy 时抛 StopIteration；此处锁定「能正确抽取」行为。
        r = run("error_analyzer.py", "analyze",
                "--message", "FileNotFoundError: [Errno 2] No such file: 'a.txt' at line 42",
                "--output", "json")
        _kj = _json(r)
        check("reg#2 extract_key_info extracts line number",
              (_kj.get("key_info") or {}).get("line") == "42", str(_kj.get("key_info")))
        r = run("error_analyzer.py", "analyze",
                "--message", "ModuleNotFoundError: No module named 'numpy' during import",
                "--output", "json")
        _km = _json(r)
        check("reg#2 extract_key_info extracts missing_module",
              (_km.get("key_info") or {}).get("missing_module") == "numpy", str(_km.get("key_info")))

        # #4：cmd_analyze 两个分支（命中 / 未命中）必须经由同一处 result 构造，产出的
        # 关键字集合完全一致；未命中分支 category 必须是 "unknown"、ok 为 True。
        _expected_keys = {"ok", "category", "auto_fixable", "root_cause", "reflection",
                          "strategy", "all_matches", "key_info", "suggestion"}
        r = run("error_analyzer.py", "analyze",
                "--message", "ZeroDivisionError: division by zero", "--output", "json")
        _jm = _json(r)
        check("reg#4 matched branch result schema is single-source",
              set(_jm.keys()) == _expected_keys, str(sorted(_jm.keys())))
        r = run("error_analyzer.py", "analyze",
                "--message", "zzqqxx random opaque string for regression guard 99173",
                "--output", "json")
        _ju = _json(r)
        check("reg#4 unmatched branch result schema is single-source",
              set(_ju.keys()) == _expected_keys, str(sorted(_ju.keys())))
        check("reg#4 unmatched branch returns ok + category=unknown",
              _ju.get("ok") is True and _ju.get("category") == "unknown",
              str((_ju.get("ok"), _ju.get("category"))))

        # 回归护栏（v1.9.13）：error_logger verify 重跑捕获命令，自动确认修复
        # 闭环「验证」环节此前全靠人工填 --evidence，从不自动重跑验证。
        _py = PY  # 用与测试同款的 python 绝对路径，避免依赖 PATH 上的 python
        # T1：无 --yes 仅预览，不执行、不 resolve
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-dryrun-regression",
                "--cmd", f'{_py} -c "import sys; sys.exit(0)"')
        _vid = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid)
        _jv = _json(r)
        check("verify without --yes is dry-run (no execute, no resolve)",
              _jv.get("dry_run") is True and _jv.get("ok") is True, str(_jv))

        # T2：重跑仍失败（exit 1）→ verified False，绝不标记成功
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-stillfailing-regression",
                "--cmd", f'{_py} -c "import sys; sys.exit(1)"')
        _vid2 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid2, "--yes")
        _jv2 = _json(r)
        check("verify reruns captured cmd and reports still-failing",
              _jv2.get("verified") is False and _jv2.get("exit_code") == 1, str(_jv2))

        # T3：重跑 exit 0 → 自动 resolve（复用 resolve 全链路 + KB 回填），verified True
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-success-regression",
                "--cmd", f'{_py} -c "import sys; sys.exit(0)"')
        _vid3 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid3, "--yes")
        _jv3 = _json(r)
        check("verify success auto-resolves the record",
              _jv3.get("verified") is True and _jv3.get("resolved") is True, str(_jv3))

        # T4：破坏性捕获命令默认拒绝自动重跑（需 --force 才放行），不真正执行
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-destructive-regression",
                "--cmd", "rm -rf C:/nonexistent_verify_test_xyz")
        _vid4 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid4, "--yes")
        _jv4 = _json(r)
        check("verify refuses destructive captured cmd without --force",
              _jv4.get("ok") is False and _jv4.get("resolved") is None, str(_jv4))

        # T5：verify 须在捕获命令时的工作目录下重跑，否则相对路径命令会误导结论
        _cwd_dir = os.path.join(TMP, "cwd_dir")
        os.makedirs(_cwd_dir, exist_ok=True)
        _marker = os.path.join(_cwd_dir, "verify_cwd_marker.txt")
        if os.path.exists(_marker):
            os.remove(_marker)
        # 相对路径写文件：若不在 cwd_dir 执行，标记会落到别处或失败
        _rel_cmd = f"{_py} -c \"open('verify_cwd_marker.txt','w').close()\""
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-cwd-regression",
                "--cmd", _rel_cmd, "--cwd", _cwd_dir)
        _vid5 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "query", "--type", "code_error")
        _rec5 = next((x for x in (_json(r) or {}).get("records", [])
                      if x.get("id") == _vid5), {})
        check("verify captured record stores non-empty cwd",
              bool(_rec5.get("cwd")), str(_rec5.get("cwd")))
        r = run("error_logger.py", "verify", "--id", _vid5, "--yes")
        _jv5 = _json(r)
        check("verify reruns captured cmd in its original cwd (marker lands in cwd_dir)",
              os.path.exists(_marker) and _jv5.get("verified") is True, str(_jv5))

        # T6：引号内的 rm -rf 只是被提及（如提交信息），不应被当成真实命令拒绝重跑
        _quoted_cmd = f"{_py} -c \"print('rm -rf / is just text')\""
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-quoted-destructive-regression",
                "--cmd", _quoted_cmd)
        _vid6 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid6, "--yes")
        _jv6 = _json(r)
        check("verify does NOT reject cmd quoting destructive pattern (runs & resolves)",
              _jv6.get("ok") is True and _jv6.get("verified") is True, str(_jv6))

        # T7：裸括号 subshell (ls -la) 含 shell 特性（括号），须被 shell-meta 护栏拒绝
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-subshell-regression",
                "--cmd", "(ls -la)")
        _vid7 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid7, "--yes")
        _jv7 = _json(r)
        check("verify refuses subshell (parentheses) cmd at shell-meta guard",
              _jv7.get("ok") is False and "shell" in (_jv7.get("error") or ""), str(_jv7))

        # 5) self_review 自检清单非空
        r = run("self_review.py", "checklist", "--task-type", "code", "--output", "json")
        j = _json(r)
        items = j.get("checklist", [])
        check("self_review checklist non-empty", len(items) >= 5, f"items={len(items)}")

        # 6) v1.3.0 新增能力
        # 6a) error_logger --task + 重复检测
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "pip: command not found", "--task", "build",
                "--root-cause", "environment", "--context", "ci step")
        jl1 = _json(r)
        tid = (jl1 or {}).get("id", "")
        check("error_logger log --task ok", bool(tid), r.stdout[:120])
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "pip: command not found", "--task", "build",
                "--root-cause", "environment", "--context", "ci step")
        jl2 = _json(r)
        check("error_logger duplicate detection",
              (jl2 or {}).get("duplicate_warning", {}).get("duplicate_of") == tid, r.stdout[:160])
        r = run("error_logger.py", "query", "--task", "build")
        jq = _json(r)
        check("error_logger query --task filters", jq.get("count", 0) >= 1, str(jq.get("count")))

        # 6b) knowledge_base 新增条目 + resolve --kb-id 累积成功率 + top --sort success_rate
        # 注：error_type 现为受控枚举（common.ERROR_TYPES），原用 "network" 不在其中
        r = run("knowledge_base.py", "add",
                "--pattern", "ConnectionResetError peer reset", "--fix", "retry with backoff",
                "--error-type", "other", "--tags", "net")
        jk = _json(r)
        kid2 = (jk or {}).get("id", "")
        check("knowledge_base add (for rate test) ok", bool(kid2), r.stdout[:120])
        r = run("error_logger.py", "resolve", "--id", tid,
                "--resolution", "install pip", "--success", "true",
                "--root-cause", "environment", "--kb-id", kid2,
                "--evidence", "ci step reran with pip installed, passed")
        jr = _json(r)
        check("error_logger resolve --kb-id updates KB", jr.get("kb_updated") is True, r.stdout[:160])
        r = run("knowledge_base.py", "top", "--sort", "success_rate", "--n", "5")
        jtop = _json(r)
        rate_match = any(
            e.get("id") == kid2 and e.get("success_rate") == 1.0 and e.get("success_count") == 1
            for e in jtop.get("top", [])
        )
        check("knowledge_base top --sort success_rate reflects rate", rate_match,
              str([(e.get("id"), e.get("success_rate")) for e in jtop.get("top", [])]))
        r = run("knowledge_base.py", "stats")
        jst = _json(r)
        check("knowledge_base stats overall_success_rate present",
              jst.get("overall_success_rate") is not None, str(jst.get("overall_success_rate")))

        # 6c) export / import 往返
        export_path = os.path.join(TMP, "kb_export.json")
        r = run("knowledge_base.py", "export", "--format", "json", "--out", export_path)
        check("knowledge_base export ok", r.returncode == 0, r.stdout[:120])
        r = run("knowledge_base.py", "import", "--file", export_path, "--mode", "replace")
        jimp = _json(r)
        check("knowledge_base import replace ok", r.returncode == 0,
              f"mode={jimp.get('mode')} count={jimp.get('count')}")

        # 6c2) CSV 导出/导入往返必须保留 last_hit_at / stale_reason / stale_at
        #      用隔离子目录，避免污染共享 TMP 影响下游断言
        csv_sub = os.path.join(TMP, "_csv_iso")
        os.makedirs(csv_sub, exist_ok=True)
        env_csv = dict(os.environ); env_csv["AER_DATA_DIR"] = csv_sub
        seed = {"entries": [
            {"id": "kb_csv1", "pattern": "csvP", "fix": "csvF", "error_type": "runtime",
             "tags": ["x"], "hit_count": 1, "success_count": 1, "fail_count": 0,
             "status": "active", "created_at": "2026-01-01T00:00:00+08:00",
             "updated_at": "2026-01-02T00:00:00+08:00",
             "last_hit_at": "2026-03-01T00:00:00+08:00", "stale_reason": "", "stale_at": ""},
            {"id": "kb_csv2", "pattern": "csvP2", "fix": "csvF2", "error_type": "permission",
             "tags": [], "hit_count": 0, "success_count": 0, "fail_count": 0,
             "status": "stale", "created_at": "2026-02-01T00:00:00+08:00",
             "updated_at": "2026-02-02T00:00:00+08:00",
             "last_hit_at": "", "stale_reason": "过期", "stale_at": "2026-04-01T00:00:00+08:00"},
        ], "version": 2, "last_maintained": ""}
        with open(os.path.join(csv_sub, "knowledge_base.json"), "w", encoding="utf-8") as f:
            json.dump(seed, f, ensure_ascii=False)
        csvp = os.path.join(csv_sub, "kb.csv")
        r = subprocess.run([PY, os.path.join(SCRIPTS, "knowledge_base.py"), "export",
                            "--format", "csv", "--out", csvp],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env_csv)
        check("knowledge_base csv export ok", r.returncode == 0, r.stdout[:120])
        r = subprocess.run([PY, os.path.join(SCRIPTS, "knowledge_base.py"), "import",
                            "--file", csvp, "--mode", "replace"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env_csv)
        check("knowledge_base csv import replace ok", r.returncode == 0, r.stdout[:120])
        r = subprocess.run([PY, os.path.join(SCRIPTS, "knowledge_base.py"), "export",
                            "--format", "json", "--out", os.path.join(csv_sub, "back.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env_csv)
        check("knowledge_base csv json re-export ok", r.returncode == 0, r.stdout[:120])
        # 注意：cmd_export 的 json 分支把条目写进文件、stdout 只打印元数据，
        # 必须从 back.json 文件读取条目，不能从 stdout 解析。
        with open(os.path.join(csv_sub, "back.json"), encoding="utf-8") as _bf:
            back_entries = json.load(_bf).get("entries", [])
        bm = {e.get("id"): e for e in back_entries}
        be1 = bm.get("kb_csv1")
        check("csv round-trip 保留 last_hit_at",
              be1 is not None and be1.get("last_hit_at") == "2026-03-01T00:00:00+08:00", str(be1))
        be2 = bm.get("kb_csv2")
        check("csv round-trip 保留 stale_reason",
              be2 is not None and be2.get("stale_reason") == "过期", str(be2))
        check("csv round-trip 保留 stale_at",
              be2 is not None and be2.get("stale_at") == "2026-04-01T00:00:00+08:00", str(be2))

        # 6c3) 损坏读取行隔离进 sidecar，主文件不动、好数据照常返回
        cor_sub = os.path.join(TMP, "_corrupt_iso")
        os.makedirs(cor_sub, exist_ok=True)
        env_cor = dict(os.environ); env_cor["AER_DATA_DIR"] = cor_sub
        logp = os.path.join(cor_sub, "errors.jsonl")
        sidecar = logp + ".corrupt-lines"
        if os.path.exists(sidecar):
            os.remove(sidecar)
        with open(logp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "g1", "type": "error", "message": "ok"}, ensure_ascii=False) + "\n")
            f.write("{ bad json ,,\n")
            f.write(json.dumps({"id": "g2", "type": "error", "message": "ok2"}, ensure_ascii=False) + "\n")
        r = subprocess.run([PY, os.path.join(SCRIPTS, "error_logger.py"), "query"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env_cor)
        check("error_logger 损坏行读取不崩", r.returncode == 0, r.stdout[:120])
        jq_cor = _json(r)
        check("error_logger 好数据返回 2 条", len(jq_cor.get("records", [])) == 2,
              str(len(jq_cor.get("records", []))))
        check("损坏行 sidecar 已生成", os.path.exists(sidecar), sidecar)
        check("主文件未被改名（好数据未丢）",
              os.path.exists(logp) and not os.path.exists(logp + ".corrupt"), logp)

        # 6d) auto_fix 安全闸门
        r = run("auto_fix.py", "fix", "--message", "ModuleNotFoundError: No module named 'yaml'")
        jaf = _json(r)
        fr = jaf.get("fix_result", {})
        check("auto_fix missing_module refuses without --yes",
              jaf.get("category") == "missing_module" and fr.get("executed") is False,
              str(fr.get("executed")))
        check("auto_fix legal package still gets a suggestion",
              fr.get("action") == "pip_install" and fr.get("rejected") is None,
              str(fr.get("reason")))

        def _fix_result(msg, *extra):
            """跑一次 auto_fix.fix 并取 fix_result 字典。"""
            rr = run("auto_fix.py", "fix", "--message", msg, *extra)
            try:
                return json.loads(rr.stdout).get("fix_result", {}) or {}
            except Exception:
                return {}

        # 6d-2) 输入不可信：包名白名单必须拦住注入（v1.9.0）
        # 证据：`--message "ModuleNotFoundError: No module named '../../tmp/evilpkg'"`
        #       在加白名单前会直接产出 `pip install ../../tmp/evilpkg`。
        injections = [
            ("路径穿越", "../../tmp/evilpkg"),
            ("flag 注入", "-r"),
            ("远端 URL", "https://evil.example/p.whl"),
            ("shell 元字符", "yaml; <injected>"),
            ("空格多参数", "yaml requests"),
            ("点开头", ".hidden"),
            ("超长", "a" * 200),
        ]
        unblocked = []
        for label, mod in injections:
            fxr = _fix_result("ModuleNotFoundError: No module named '%s'" % mod)
            if not (fxr.get("rejected") is True and fxr.get("executed") is False):
                unblocked.append(f"{label}:{mod}")
        check("auto_fix rejects injected module names", not unblocked, ";".join(unblocked))

        # 6d-3) 输入不可信：目录创建的落点必须限定在允许根之内
        target = os.path.join(TMP, "auto_fix_dir", "afile.txt").replace("\\", "/")
        r = run("auto_fix.py", "fix", "--message", f"No such file or directory: '{target}'", "--root", TMP)
        jaf2 = _json(r)
        parent_created = os.path.isdir(os.path.join(TMP, "auto_fix_dir"))
        check("auto_fix missing_file creates parent dir when --root granted", parent_created,
              f"fix_result={jaf2.get('fix_result', {}).get('action')}")

        escape_dir = os.path.join(TMP, "auto_fix_escape")
        fxr_unrooted = _fix_result("No such file or directory: '%s/b.txt'"
                                   % escape_dir.replace("\\", "/"))
        check("auto_fix missing_file blocks ungranted outside-root path",
              fxr_unrooted.get("rejected") is True and not os.path.isdir(escape_dir),
              str(fxr_unrooted.get("reason")))

        updir = os.path.abspath(os.path.join(os.getcwd(), "..", "..", "aer_escape_evil"))
        fxr_up = _fix_result("No such file or directory: '../../aer_escape_evil/x.txt'")
        check("auto_fix missing_file blocks '..' escape",
              fxr_up.get("rejected") is True and not os.path.isdir(updir),
              str(fxr_up.get("reason")))

        # 7) v1.4.0 新增能力（P0 / P1 / P2 三关之一关1 验证）
        # 7a) P0: report 落盘（自定义路径 + 默认 reports/ 路径）
        report_path = os.path.join(TMP, "report_v140.md")
        r = run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--output", report_path)
        check("self_review report custom output ok", r.returncode == 0, r.stdout[:120])
        check("self_review report file created", os.path.isfile(report_path), report_path)
        report_body = ""
        if os.path.isfile(report_path):
            with open(report_path, "r", encoding="utf-8") as f:
                report_body = f.read()
        check("self_review report has key sections",
              ("根因分布" in report_body) and ("每日错误数" in report_body),
              f"len={len(report_body)}")
        r = run("self_review.py", "report", "--days", "7", "--kind", "monthly")
        jrep = _json(r)
        def_path = (jrep or {}).get("path", "")
        check("self_review report default path written",
              bool(def_path) and os.path.isfile(def_path), str(def_path))

        # 7b) P0: hotspots 聚合 command / tool / file
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "Error reading C:/Users/steven/proj/main.py",
                "--cmd", "python build.py", "--tool", "bash", "--root-cause", "carelessness")
        r = run("error_logger.py", "hotspots", "--top", "50")
        jh = _json(r)
        cmds = {c.get("key"): c.get("count") for c in jh.get("top_commands", [])}
        files = {c.get("key") for c in jh.get("top_files", [])}
        check("error_logger hotspots aggregates command", cmds.get("python build.py", 0) >= 1, str(cmds))
        check("error_logger hotspots extracts file", "C:/Users/steven/proj/main.py" in files, str(files))

        # 7c) P0: log --auto-cause 自动归因，且尊重显式 root-cause
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "ModuleNotFoundError: No module named 'pandas'", "--auto-cause")
        ja = _json(r)
        check("error_logger auto-cause infers knowledge_gap",
              ja.get("auto_cause") is True and ja.get("root_cause") == "knowledge_gap",
              f"auto_cause={ja.get('auto_cause')} rc={ja.get('root_cause')}")
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "ModuleNotFoundError: No module named 'numpy'",
                "--root-cause", "environment", "--auto-cause")
        jae = _json(r)
        check("error_logger auto-cause respects explicit root-cause",
              jae.get("root_cause") == "environment" and "auto_cause" not in jae,
              f"rc={jae.get('root_cause')} has_auto={('auto_cause' in jae)}")

        # 7d) P0: resolve 反思质量评分（套话 → low）
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "IndexError list index out of range", "--root-cause", "carelessness")
        jlr = _json(r)
        low_id = (jlr or {}).get("id", "")
        r = run("error_logger.py", "resolve", "--id", low_id, "--resolution", "guard index",
                "--success", "true", "--reflection", "下次注意",
                "--evidence", "added bounds guard, reran, index in range")
        jrl = _json(r)
        check("error_logger resolve flags low-quality reflection",
              jrl.get("reflection_quality") == "low" and "reflection_warning" in jrl,
              str(jrl.get("reflection_quality")))

        # 7e) P1: trend 每日序列 + 根因趋势
        r = run("self_review.py", "trend", "--days", "30")
        jt = _json(r)
        rc_trend = jt.get("root_cause_trend", [])
        trend_ok = isinstance(rc_trend, list) and all(
            {"root_cause", "prior", "recent", "delta", "trend"} <= set(x) for x in rc_trend)
        check("self_review trend structure ok",
              ("daily" in jt) and trend_ok, f"daily={bool(jt.get('daily'))} trend_items={len(rc_trend)}")

        # 7f) P1: blind-spots 列表（无重复类别）
        r = run("self_review.py", "blind-spots")
        jb = _json(r)
        blind_cats = jb.get("blind_categories", [])
        check("self_review blind-spots returns lists",
              isinstance(blind_cats, list) and isinstance(jb.get("blind_error_types"), list),
              f"cats={len(blind_cats)}")
        check("self_review blind-spots no duplicate categories",
              len(blind_cats) == len(set(blind_cats)), str(blind_cats))

        # 7g) P2: --project 记录 / 查询 / 统计
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "project-specific failure in alpha", "--project", "alpha")
        jpg = _json(r)
        check("error_logger log --project ok", bool((jpg or {}).get("id")), r.stdout[:120])
        r = run("error_logger.py", "query", "--project", "alpha")
        jpq = _json(r)
        check("error_logger query --project filters", jpq.get("count", 0) >= 1, str(jpq.get("count")))
        r = run("error_logger.py", "stats")
        jps = _json(r)
        check("error_logger stats by_project tracks project",
              jps.get("by_project", {}).get("alpha", 0) >= 1, str(jps.get("by_project")))

        # 7h) P2: knowledge_base 过时条目仍高匹配 → stale_suggestions 复验
        r = run("knowledge_base.py", "add",
                "--pattern", "UniqueStaleErr token alpha beta gamma", "--fix", "rerun with cache clear",
                "--error-type", "code_error", "--tags", "stale")
        jsa = _json(r)
        skid = (jsa or {}).get("id", "")
        r = run("knowledge_base.py", "mark-stale", "--id", skid, "--reason", "test stale revalidate")
        check("knowledge_base mark-stale (for stale_suggestions) ok", r.returncode == 0)
        r = run("knowledge_base.py", "query",
                "--message", "UniqueStaleErr token alpha beta gamma delta", "--top", "3", "--min-score", "0.3")
        jsq = _json(r)
        sugg_ids = [s.get("id") for s in jsq.get("stale_suggestions", [])]
        check("knowledge_base stale revalidation returns suggestion",
              skid in sugg_ids and "stale_note" in jsq, str(sugg_ids))

        # 8) v1.5.0 新增能力（severity / fingerprint / resolve evidence 硬闸门）
        # 8a) severity：log --severity 写入并可在 stats/query 中过滤；默认 medium
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "SyntaxError: invalid syntax in build.py",
                "--severity", "critical", "--root-cause", "process_flaw")
        js = _json(r)
        check("error_logger log --severity returns severity + fingerprint",
              (js or {}).get("severity") == "critical" and bool((js or {}).get("fingerprint")),
              f"sev={js.get('severity')} fp={js.get('fingerprint')}")
        sev_id = (js or {}).get("id", "")
        r = run("error_logger.py", "stats")
        jst = _json(r)
        check("error_logger stats by_severity tracks critical",
              jst.get("by_severity", {}).get("critical", 0) >= 1, str(jst.get("by_severity")))
        r = run("error_logger.py", "query", "--severity", "critical")
        jq = _json(r)
        check("error_logger query --severity filters",
              jq.get("count", 0) >= 1 and all(rec.get("severity") == "critical" for rec in jq.get("records", [])),
              str(jq.get("count")))
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "ValueError plain default severity")
        jd = _json(r)
        check("error_logger default severity is medium",
              (jd or {}).get("severity") == "medium", str((jd or {}).get("severity")))

        # 8b) fingerprint：同类异常（不同路径/参数）聚合到同一指纹；hotspots 暴露
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "TypeError: unsupported operand type(s) for +: 'int' and 'str' in a.py")
        jf1 = _json(r)
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "TypeError: unsupported operand type(s) for +: 'list' and 'int' in b.py")
        jf2 = _json(r)
        fp1 = (jf1 or {}).get("fingerprint")
        fp2 = (jf2 or {}).get("fingerprint")
        check("error_logger fingerprint aggregates same exception type",
              bool(fp1) and fp1 == fp2 and (fp1 or "").startswith("code_error:typeerror"),
              f"fp1={fp1} fp2={fp2}")
        r = run("error_logger.py", "hotspots", "--top", "50")
        jh = _json(r)
        check("error_logger hotspots returns top_fingerprints",
              any(f.get("key") == fp1 for f in jh.get("top_fingerprints", [])),
              str([f.get("key") for f in jh.get("top_fingerprints", [])]))

        # 8c) resolve evidence 硬闸门：success=true 必须附带 evidence
        r = run("error_logger.py", "resolve", "--id", sev_id,
                "--resolution", "added pre-commit syntax check", "--success", "true")
        jg = _json(r)
        check("error_logger resolve --success true without --evidence rejected",
              jg.get("ok") is False, r.stdout[:160])
        r = run("error_logger.py", "resolve", "--id", sev_id,
                "--resolution", "added pre-commit syntax check", "--success", "true",
                "--evidence", "pre-commit run --all-files PASS on build.py")
        jg2 = _json(r)
        check("error_logger resolve --success true with --evidence accepted + stored",
              jg2.get("ok") is True and bool(jg2.get("evidence")), r.stdout[:160])
        r = run("error_logger.py", "resolve", "--id", low_id,
                "--resolution", "could not reproduce", "--success", "false")
        jg3 = _json(r)
        check("error_logger resolve --success false allowed without evidence",
              jg3.get("ok") is True, r.stdout[:160])

        # 8d) self_review report 含严重度分布 + 时间线（v1.5.0）
        report_path = os.path.join(TMP, "report_v150.md")
        r = run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--output", report_path)
        rb = ""
        if os.path.isfile(report_path):
            with open(report_path, "r", encoding="utf-8") as f:
                rb = f.read()
        check("self_review report has severity distribution",
              "严重度分布" in rb, f"len={len(rb)}")
        check("self_review report has timeline section",
              "时间线（按发生顺序）" in rb, f"len={len(rb)}")

        # 9) v1.6.0 新增能力（preflight 预检：命中数 × 时间衰减排序 + 关键词/任务类型过滤）
        # 直接构造知识库：一条同等命中数的「新鲜」条目 + 「老」条目 + 一条网络类条目。
        # 目的：验证软衰减排序（老但高频不应永远霸榜）+ 两种过滤模式 + 空库分支。
        preflight_kb = {
            "entries": [
                {"id": "kb_new", "pattern": "new error pattern Y", "fix": "fix Y",
                 "error_type": "code_error", "tags": ["y"],
                 "created_at": "2026-09-16T00:00:00+08:00", "updated_at": "",
                 "hit_count": 100, "success_count": 0, "fail_count": 0,
                 "status": "active", "stale_reason": ""},
                {"id": "kb_old", "pattern": "old error pattern X", "fix": "fix X",
                 "error_type": "code_error", "tags": ["x"],
                 "created_at": "2025-01-01T00:00:00+08:00", "updated_at": "",
                 "hit_count": 100, "success_count": 0, "fail_count": 0,
                 "status": "active", "stale_reason": ""},
                {"id": "kb_net", "pattern": "network error pattern Z", "fix": "fix Z",
                 "error_type": "network", "tags": ["z"],
                 "created_at": "2026-09-16T00:00:00+08:00", "updated_at": "",
                 "hit_count": 50, "success_count": 0, "fail_count": 0,
                 "status": "active", "stale_reason": ""},
            ],
            "version": 2, "last_maintained": "",
        }
        preflight_kb_path = os.path.join(TMP, "knowledge_base.json")
        with open(preflight_kb_path, "w", encoding="utf-8") as f:
            json.dump(preflight_kb, f, ensure_ascii=False, indent=2)

        # 9a) 默认模式：命中数 × 时间衰减排序；新鲜高命中条目应排在最前
        r = run("knowledge_base.py", "preflight", "--n", "5")
        jp = _json(r)
        tips = jp.get("preflight", [])
        ids = [t.get("id") for t in tips]
        check("knowledge_base preflight returns tips", len(tips) >= 3, str(ids))
        check("knowledge_base preflight decay ranks fresh above old (equal hits)",
              ("kb_new" in ids and "kb_old" in ids and ids.index("kb_new") < ids.index("kb_old")),
              str(ids))
        check("knowledge_base preflight attaches decay_weight",
              any("decay_weight" in t for t in tips) and tips[0].get("decay_weight") is not None,
              str([(t.get("id"), t.get("decay_weight")) for t in tips[:3]]))

        # 9b) --keywords 过滤（命中 score_match 才保留）
        r = run("knowledge_base.py", "preflight", "--n", "5", "--keywords", "network")
        jpk = _json(r)
        kw_ids = [t.get("id") for t in jpk.get("preflight", [])]
        check("knowledge_base preflight --keywords filters by match",
              kw_ids == ["kb_net"], str(kw_ids))

        # 9c) --task-type 过滤（按 error_type 匹配）
        r = run("knowledge_base.py", "preflight", "--n", "5", "--task-type", "network")
        jpt = _json(r)
        tt_ids = [t.get("id") for t in jpt.get("preflight", [])]
        check("knowledge_base preflight --task-type filters by error_type",
              tt_ids == ["kb_net"], str(tt_ids))

        # 9d) 空库分支（不崩溃，返回 ok + 空 tips）
        with open(preflight_kb_path, "w", encoding="utf-8") as f:
            json.dump({"entries": [], "version": 2, "last_maintained": ""}, f, ensure_ascii=False, indent=2)
        r = run("knowledge_base.py", "preflight", "--n", "5")
        jpe = _json(r)
        check("knowledge_base preflight empty kb ok + no tips",
              jpe.get("ok") is True and jpe.get("preflight") == [], str(jpe.get("preflight")))

        # 10) v1.7.0 批次一：静默出错 + 口径漂移（含「常量一致性」元测试）
        # 10a) 反思质量口径必须两引擎一致（曾真实漂移：logger 有「下次留神」、report 没有）
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "Reflection consistency probe delta")
        jdr = json.loads(r.stdout)
        did = jdr.get("id", "")
        drift_refl = "下次留神，先核对参数类型再执行，避免类型不匹配"  # 含「下次留神」且 >12 字
        r = run("error_logger.py", "resolve", "--id", did, "--resolution", "加类型校验",
                "--success", "true", "--reflection", drift_refl,
                "--evidence", "rerun with type check, passed")
        jdv = json.loads(r.stdout)
        rep2 = os.path.join(TMP, "report_v170.md")
        run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--output", rep2)
        rb2 = ""
        if os.path.isfile(rep2):
            with open(rep2, "r", encoding="utf-8") as f:
                rb2 = f.read()
        check("reflection quality: error_logger flags low",
              jdv.get("reflection_quality") == "low", str(jdv.get("reflection_quality")))
        check("reflection quality consistent: self_review report also flags it (no drift)",
              ("低质量反思" in rb2) and (drift_refl[:12] in rb2), f"len={len(rb2)}")

        # 10b) 严重度口径统一：self-review 必须接受 critical
        r = run("error_logger.py", "self-review", "--finding", "Critical gap found in guardrail",
                "--severity", "critical", "--root-cause", "process_flaw")
        check("self-review accepts critical (severity vocabulary unified)",
              r.returncode == 0, (r.stderr or "")[-160:])
        jcf = _json(r)
        check("self-review records severity critical", jcf.get("severity") == "critical", str(jcf.get("severity")))
        r = run("error_logger.py", "stats")
        jst = json.loads(r.stdout)
        check("stats by_severity counts critical across kinds",
              jst.get("by_severity", {}).get("critical", 0) >= 2, str(jst.get("by_severity")))

        # 10c) naive(无时区) 时间戳不得让 stale/prune 静默失效
        tz_kb = {"entries": [
            {"id": "kb_aware", "pattern": "旧条目 aware 时间戳", "fix": "x", "error_type": "code_error",
             "tags": [], "created_at": "2024-01-01T00:00:00+08:00", "updated_at": "",
             "hit_count": 0, "success_count": 0, "fail_count": 0, "status": "active", "stale_reason": ""},
            {"id": "kb_naive", "pattern": "旧条目 naive 时间戳", "fix": "x", "error_type": "code_error",
             "tags": [], "created_at": "2024-01-01T00:00:00", "updated_at": "",
             "hit_count": 0, "success_count": 0, "fail_count": 0, "status": "active", "stale_reason": ""},
        ], "version": 2, "last_maintained": ""}
        with open(os.path.join(TMP, "knowledge_base.json"), "w", encoding="utf-8") as f:
            json.dump(tz_kb, f, ensure_ascii=False, indent=2)
        r = run("self_review.py", "stale-check")
        jsk = json.loads(r.stdout)
        flagged = [c.get("id") for c in jsk.get("stale_candidates", [])]
        check("stale-check flags aware-timestamp old entry", "kb_aware" in flagged, str(flagged))
        check("stale-check flags naive-timestamp old entry (tz bug fixed)", "kb_naive" in flagged, str(flagged))
        r = run("knowledge_base.py", "prune", "--dry-run")
        jpr = json.loads(r.stdout)
        check("prune also detects naive-timestamp old entry",
              "kb_naive" in jpr.get("would_mark_stale", []), str(jpr.get("would_mark_stale")))

        # 10d) 补「此前从未被测试触达」的命令冒烟（覆盖率 66% → 提升）
        for script, args, label in [
            ("error_logger.py", ("feedback", "--message", "用户纠正在这里", "--context", "交付前",
                                 "--severity", "high", "--project", "beta"), "feedback"),
            ("self_review.py", ("review", "--days", "7", "--output", "json"), "review"),
            ("self_review.py", ("improvement-plan", "--days", "30"), "improvement-plan"),
            ("knowledge_base.py", ("list",), "list"),
            ("error_analyzer.py", ("classify", "--message", "No such file or directory: 'x.yaml'"), "classify"),
        ]:
            r = run(script, *args)
            ok = r.returncode == 0
            if ok:
                try:
                    ok = json.loads(r.stdout).get("ok") is True
                except Exception:
                    pass
            check(f"smoke {label} returns ok", ok, r.stdout[:120])

        # 11) v1.7.0 批次二：fingerprint 回退 + 受控枚举
        # 11a) 中文/无异常名错误不得塌缩成同一 generic 指纹
        fps = []
        for m in ["配置文件缺失导致启动失败", "网络请求三次超时后彻底放弃",
                  "Assertion failed at step 3 in pipeline"]:
            r = run("error_logger.py", "log", "--type", "code_error", "--message", m)
            fps.append(json.loads(r.stdout).get("fingerprint"))
        check("fingerprint distinguishes chinese errors (no generic collapse)",
              len(set(fps)) == 3 and not any((x or "").endswith(":generic") for x in fps),
              " | ".join(str(x) for x in fps))

        # 11b) 受控枚举校验
        r = run("error_logger.py", "log", "--type", "bogus_type", "--message", "enum validation probe")
        check("log rejects out-of-vocabulary --type", r.returncode != 0, (r.stderr or "")[-160:])
        r = run("knowledge_base.py", "add", "--pattern", "enum probe unique pattern zeta",
                "--fix", "f", "--error-type", "bogus_type")
        check("kb add rejects out-of-vocabulary --error-type", r.returncode != 0,
              (r.stdout or "")[-120:] + (r.stderr or "")[-120:])

        # 11c) ROOT_CAUSES 口径：unclassified 不得作为产出值
        r = run("error_logger.py", "log", "--type", "code_error", "--message", "rootcause probe omega")
        check("log works without explicit root-cause (still logs)", r.returncode == 0, (r.stdout or "")[:120])
        r = run("error_logger.py", "log", "--type", "code_error", "--message", "rootcause probe omega2",
                "--root-cause", "unclassified")
        check("log rejects explicit root-cause unclassified", r.returncode != 0, (r.stderr or "")[-160:])

        # 12) v1.7.0 批次三：字段补全 + 严格校验 + 破坏性操作护栏
        # 12a) feedback 必须进入 severity / project 统计（此前完全不可见）
        r = run("error_logger.py", "feedback", "--message", "用户明确指出这个结论不对",
                "--context", "交付审查", "--severity", "high", "--project", "gamma")
        jfb = json.loads(r.stdout)
        check("feedback carries severity", jfb.get("severity") == "high", str(jfb.get("severity")))
        r = run("error_logger.py", "stats")
        jst = json.loads(r.stdout)
        check("feedback visible in by_project (was invisible before)",
              jst.get("by_project", {}).get("gamma", 0) >= 1, str(jst.get("by_project")))
        check("feedback visible in by_severity",
              jst.get("by_severity", {}).get("high", 0) >= 1, str(jst.get("by_severity")))

        # 12b) resolve --success 严格校验，非法值不得静默记为失败
        r = run("error_logger.py", "log", "--type", "code_error", "--message", "success enum probe")
        senum_id = json.loads(r.stdout).get("id")
        r = run("error_logger.py", "resolve", "--id", senum_id, "--resolution", "x", "--success", "yes")
        check("resolve rejects invalid --success value", r.returncode != 0, (r.stderr or "")[-160:])

        # 12c) delete / purge 护栏（不可逆操作必须显式 --yes）
        r = run("error_logger.py", "log", "--type", "code_error", "--message", "delete guard probe")
        del_id = json.loads(r.stdout).get("id")
        r = run("error_logger.py", "delete", "--id", del_id)
        jdg = _json(r)
        check("delete without --yes refused", jdg.get("ok") is False, str(jdg)[:160])
        r = run("error_logger.py", "delete", "--id", del_id, "--dry-run")
        jdd = json.loads(r.stdout)
        check("delete --dry-run previews without deleting", jdd.get("dry_run") is True, str(jdd)[:120])
        r = run("error_logger.py", "delete", "--id", del_id, "--yes")
        jdd2 = json.loads(r.stdout)
        check("delete --yes actually deletes", jdd2.get("deleted") == del_id, str(jdd2)[:120])
        r = run("error_logger.py", "purge", "--status", "resolved")
        jpg2 = _json(r)
        check("purge without --yes refused with preview",
              jpg2.get("ok") is False and "would_delete_count" in jpg2, str(jpg2)[:160])

        # 12d) analyzer：编码误命中修复 + 真实编码错误仍识别
        r = run("error_analyzer.py", "analyze", "--message",
                "JSONDecodeError: Expecting value: line 1 column 1 (char 0). Ensure encoding='utf-8'")
        jan = json.loads(r.stdout)
        check("analyzer no longer misroutes utf-8 mention to encoding",
              jan.get("category") == "json_parse", f"got {jan.get('category')}")
        r = run("error_analyzer.py", "analyze", "--message",
                "UnicodeDecodeError: codec can't decode byte 0xb2 in position 1")
        jan2 = json.loads(r.stdout)
        check("analyzer still detects real encoding error",
              jan2.get("category") == "encoding", f"got {jan2.get('category')}")

        # 13) v1.8.0 闭环：KB 命中记账 + 过时判定单一出口 + id 防撞号 + 口径健康度
        # 背景：真实数据里 6 条经验 hit_count 全为 0——教训只进不出，自进化闭环从未闭合。
        kb_path13 = os.path.join(TMP, "knowledge_base.json")

        def write_kb(entries):
            with open(kb_path13, "w", encoding="utf-8") as f:
                json.dump({"entries": entries, "version": 2, "last_maintained": ""},
                          f, ensure_ascii=False, indent=2)

        def read_kb():
            with open(kb_path13, "r", encoding="utf-8") as f:
                return json.load(f)

        def kb_entry(kid, pattern, hits=0, created="2026-09-16T00:00:00+08:00", tags=None, etype="code_error"):
            return {"id": kid, "pattern": pattern, "fix": "fix-" + kid, "error_type": etype,
                    "tags": tags or [], "created_at": created, "updated_at": "",
                    "hit_count": hits, "success_count": 0, "fail_count": 0,
                    "status": "active", "stale_reason": ""}

        def hits_of():
            return {e["id"]: e.get("hit_count", 0) for e in read_kb()["entries"]}

        def read_kb_entry(kid):
            for e in read_kb().get("entries", []):
                if e.get("id") == kid:
                    return e
            return {}

        # 13a) log 必须回溯知识库并记账（此前 log 从不查 KB，这是闭环的断点）
        write_kb([kb_entry("kb_req", "ModuleNotFoundError No module named requests", tags=["requests"])])
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "ModuleNotFoundError: No module named 'requests' when importing deps")
        jl13 = json.loads(r.stdout)
        kf13 = jl13.get("known_fixes") or []
        check("log surfaces known fix from KB (previously never consulted)",
              any(t.get("id") == "kb_req" for t in kf13), str(kf13)[:160])
        check("log records KB hit_count (real data sat at 0 forever)",
              hits_of().get("kb_req") == 1, str(hits_of()))

        # 13b) preflight 记账语义：定向检索计命中，纯榜单浏览不计
        write_kb([kb_entry("kb_a", "requests install failure mounting volume", tags=["requests"]),
                  kb_entry("kb_z", "totally unrelated zebra photograph")])
        r = run("knowledge_base.py", "preflight", "--n", "5")
        jd13 = json.loads(r.stdout)
        check("preflight default (no filter) records no hits (leaderboard must not pollute)",
              jd13.get("recorded_hits") == 0 and "note" in jd13, str(jd13.get("recorded_hits")))
        check("preflight default leaves hit_count untouched",
              hits_of().get("kb_a") == 0 and hits_of().get("kb_z") == 0, str(hits_of()))
        r = run("knowledge_base.py", "preflight", "--n", "5", "--keywords", "requests")
        jk13 = json.loads(r.stdout)
        check("preflight --keywords records hits for retrieved lessons",
              jk13.get("recorded_hits") == 1, str(jk13.get("recorded_hits")))
        check("preflight --keywords keeps only relevant entry",
              [t.get("id") for t in jk13.get("preflight", [])] == ["kb_a"],
              str([t.get("id") for t in jk13.get("preflight", [])]))
        check("preflight --keywords persists hits only for surfaced entry",
              hits_of().get("kb_a") == 1 and hits_of().get("kb_z") == 0, str(hits_of()))

        # 13c) --no-record：纯预览不得污染用例统计
        r = run("knowledge_base.py", "preflight", "--n", "5", "--keywords", "requests", "--no-record")
        jn13 = json.loads(r.stdout)
        check("preflight --no-record previews without writing hits",
              jn13.get("recorded_hits") == 0 and hits_of().get("kb_a") == 1,
              str(jn13.get("recorded_hits")) + str(hits_of()))

        # 13d) 相关性门槛不得作用于衰减后的值：很老但高度相关的经验不能被静默剔除
        write_kb([kb_entry("kb_ancient", "docker daemon connection refused", created="2018-01-01T00:00:00+08:00")])
        r = run("knowledge_base.py", "preflight", "--n", "5",
                "--keywords", "docker daemon connection refused")
        ja13 = json.loads(r.stdout)
        check("preflight keeps highly relevant but very old entry (age ranks, not gates)",
              [t.get("id") for t in ja13.get("preflight", [])] == ["kb_ancient"], str(ja13)[:200])

        # 13e) id 防撞号：ids 有空洞时 len+1 会撞上已有条目
        write_kb([kb_entry("kb_0001", "alpha unique entry one"),
                  kb_entry("kb_0003", "gamma unique entry three"),
                  kb_entry("kb_0004", "delta unique entry four")])
        r = run("knowledge_base.py", "add", "--pattern", "epsilon sparse id collision probe",
                "--fix", "f", "--error-type", "code_error")
        jadd13 = json.loads(r.stdout)
        check("add avoids id collision when ids have holes (len+1 would collide)",
              jadd13.get("id") == "kb_0005", str(jadd13)[:160])
        ids13 = [e["id"] for e in read_kb()["entries"]]
        check("no duplicate ids remain in KB", len(ids13) == len(set(ids13)), str(ids13))

        # 13f) 过时判定单一出口：90 天（零命中）与 180 天（不论命中）两条规则必须两引擎一致
        write_kb([kb_entry("kb_idle", "idle long unused lesson", hits=0, created="2024-01-01T00:00:00+08:00"),
                  kb_entry("kb_busy", "frequently hit but never reviewed", hits=9, created="2024-01-01T00:00:00+08:00")])
        r = run("self_review.py", "stale-check")
        js13 = {c["id"]: c.get("reason", "") for c in json.loads(r.stdout).get("stale_candidates", [])}
        check("stale-check flags both stale stories (idle / never-reviewed)",
              set(js13) == {"kb_idle", "kb_busy"}, str(sorted(js13)))
        check("stale-check reason names the rule that fired",
              "90" in js13.get("kb_idle", "") and "180" in js13.get("kb_busy", ""), str(js13))
        r = run("knowledge_base.py", "prune", "--dry-run")
        jp13 = json.loads(r.stdout)
        check("prune shares the verdict incl. 180d rule (used to have its own partial copy)",
              set(jp13.get("would_mark_stale", [])) == {"kb_idle", "kb_busy"},
              str(jp13.get("would_mark_stale")))

        # 13g) 口径健康度：区分历史遗留值与绕过枚举的野值
        err13 = os.path.join(TMP, "errors.jsonl")
        with open(err13, "a", encoding="utf-8") as f:
            for _rid, _rc in [("vocablegacy1", "unclassified"), ("vocabbogus1", "totally_bogus_cause")]:
                f.write(json.dumps({
                    "id": _rid, "timestamp": "2026-09-16T12:00:00+08:00", "kind": "error",
                    "type": "code_error", "severity": "low", "message": "vocabulary probe",
                    "context": "", "root_cause": _rc, "reflection": "", "tool": "", "command": "",
                    "task": "", "project": "", "fingerprint": "code_error:probe",
                    "status": "open", "resolution": "", "resolved_at": "", "evidence": "",
                }, ensure_ascii=False) + "\n")
        r = run("error_logger.py", "stats")
        jv13 = json.loads(r.stdout)
        vh13 = jv13.get("vocabulary_health") or {}
        check("stats flags legacy root_cause values",
              (vh13.get("legacy_root_causes") or {}).get("unclassified", 0) >= 1, str(vh13)[:200])
        check("stats separates unknown values that bypassed the enum",
              (vh13.get("unknown_root_causes") or {}).get("totally_bogus_cause", 0) >= 1, str(vh13)[:200])

        # 13h) query 返回的 hit_count 必须与落盘一致（旧实现报的是 +1 之前的旧值）
        write_kb([kb_entry("kb_q", "import requests failure in pipeline", tags=["requests"])])
        r = run("knowledge_base.py", "query", "--top", "3", "--min-score", "0.2",
                "--message", "requests import failure during pipeline run")
        jq13 = json.loads(r.stdout)
        mq13 = [x for x in jq13.get("matches", []) if x.get("id") == "kb_q"]
        check("query reports post-increment hit_count (off-by-one fixed)",
              bool(mq13) and mq13[0].get("hit_count") == 1, str(jq13)[:200])
        check("query reported count equals persisted state",
              bool(mq13) and mq13[0].get("hit_count") == hits_of().get("kb_q"), str(hits_of()))

        # 14) v1.9.0 P2 收尾：闭环回填 + 数据增长治理
        # 背景：接口早已存在却几乎无人使用——log 时已在输出里给了命中的知识库 id，
        # resolve 却仍要求手填 --kb-id，等于让人重做一遍机器已知的事。
        # 实测真实数据：7 条经验 success_count 全为 0。
        write_kb([kb_entry("kb_adopt", "No module named 'yamlinstall' 缺包导致构建失败",
                           tags=["yamlinstall", "ModuleNotFoundError"]),
                  kb_entry("kb_flip", "flip outcome probe pattern unique zzz"),
                  kb_entry("kb_other", "other attribution probe pattern unique qqq")])
        adopt_id = "kb_adopt"
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "No module named 'yamlinstall' 缺包导致构建失败 at step3",
                "--context", "build")
        j14 = json.loads(r.stdout)
        check("log emits known_fix_ids from KB recall",
              j14.get("known_fix_ids") == [adopt_id], str(j14.get("known_fix_ids")))
        rec14 = {}
        for ln in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            obj = json.loads(ln)
            if obj.get("id") == j14.get("id"):
                rec14 = obj
        check("log persists suggested_kb_ids on the record",
              rec14.get("suggested_kb_ids") == [adopt_id], str(rec14.get("suggested_kb_ids")))

        r = run("error_logger.py", "resolve", "--id", j14.get("id"),
                "--resolution", "pip install 成功", "--success", "true",
                "--evidence", "pip show 有输出，构建通过")
        jr14 = json.loads(r.stdout)
        check("resolve auto-adopts kb_id without manual --kb-id",
              jr14.get("kb_auto_adopted") is True and jr14.get("kb_id") == adopt_id,
              str(jr14.get("kb_id")))
        check("auto-adoption grows success_count",
              read_kb_entry(adopt_id).get("success_count") == 1,
              str(read_kb_entry(adopt_id).get("success_count")))
        # 重复 resolve 不得重复计数，否则成功率会随复核次数虚高
        r = run("error_logger.py", "resolve", "--id", j14.get("id"),
                "--resolution", "再次确认", "--success", "true", "--evidence", "重新跑通过")
        check("repeat resolve does not double-count success",
              read_kb_entry(adopt_id).get("success_count") == 1,
              str(read_kb_entry(adopt_id).get("success_count")))

        # 14a-2) resolve 翻转成败：先记 success 再改记 fail，KB 成功率必须随之修正
        # 修复前若只 +1 不 -1，成功率会从真实的 0% 失真成 100%（旧贡献残留）。
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "flip outcome probe message unique", "--context", "build")
        jflip = json.loads(r.stdout)
        flip_eid = jflip.get("id")
        r = run("error_logger.py", "resolve", "--id", flip_eid,
                "--resolution", "first attempt ok", "--success", "true",
                "--kb-id", "kb_flip", "--evidence", "ran and passed")
        check("resolve --success true grows kb_flip success_count",
              read_kb_entry("kb_flip").get("success_count") == 1,
              str(read_kb_entry("kb_flip")))
        r = run("error_logger.py", "resolve", "--id", flip_eid,
                "--resolution", "actually regressed", "--success", "false",
                "--kb-id", "kb_flip")
        check("resolve outcome-flip corrects KB (success--, fail++)",
              read_kb_entry("kb_flip").get("success_count") == 0
              and read_kb_entry("kb_flip").get("fail_count") == 1,
              str(read_kb_entry("kb_flip")))
        # 归属变更：回退旧条目、记新条目，净贡献仍为 1（不双计）
        r = run("error_logger.py", "resolve", "--id", flip_eid,
                "--resolution", "credited to other lesson", "--success", "true",
                "--kb-id", "kb_other", "--evidence", "rerun with other fix")
        check("resolve attribution change rolls back old and credits new",
              read_kb_entry("kb_flip").get("fail_count") == 0
              and read_kb_entry("kb_other").get("success_count") == 1,
              f"flip={read_kb_entry('kb_flip')} other={read_kb_entry('kb_other')}")

        # 15d) v1.9.3：resolve 显式 --kb-id 不存在时回退到 suggested_kb_ids（而非记幽灵条目）
        # 根因：旧实现把任意 --kb-id 直接写进 rec["kb_id"]，而 increment_outcome 对不存在的
        # id 仅返回 False 不报错，导致记录永久绑幽灵 id、且 suggested 自动回填被悄悄忽略。
        existing = read_kb().get("entries", [])
        write_kb(existing + [
            kb_entry("kb_fb", "fallback probe pattern unique fff", tags=["fallback"]),
            kb_entry("kb_fb2", "fallback probe pattern valid ggg", tags=["fallback2"]),
        ])
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "fallback probe pattern unique fff triggered at build", "--context", "build")
        jfb = json.loads(r.stdout)
        fbid = jfb.get("id")
        # 场景 A：显式给出不存在的 id，记录本身曾命中 kb_fb（suggested_kb_ids=[kb_fb]）
        r = run("error_logger.py", "resolve", "--id", fbid,
                "--resolution", "退回到命中经验", "--success", "true",
                "--kb-id", "kb_PHANTOM", "--evidence", "rerun passed")
        jrfb = json.loads(r.stdout)
        check("resolve flags fallback when explicit --kb-id missing",
              jrfb.get("kb_id_fallback") is True and jrfb.get("kb_id_invalid") == "kb_PHANTOM",
              str(jrfb.get("kb_id_invalid")))
        check("resolve falls back to suggested_kb_ids[0] not phantom",
              jrfb.get("kb_id") == "kb_fb" and jrfb.get("kb_auto_adopted") is True,
              str(jrfb.get("kb_id")))
        check("resolve still credits the valid fallback entry",
              jrfb.get("kb_updated") is True and read_kb_entry("kb_fb").get("success_count") == 1,
              str(read_kb_entry("kb_fb").get("success_count")))
        rec_fb = {}
        for ln in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8"):
            ln = ln.strip()
            if ln and json.loads(ln).get("id") == fbid:
                rec_fb = json.loads(ln)
        check("record not poisoned with phantom kb_id",
              rec_fb.get("kb_adopted") == "kb_fb", str(rec_fb.get("kb_adopted")))

        # 场景 B：显式给出真实存在的 id，不应触发回退
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "fallback probe pattern valid ggg at run", "--context", "run")
        jfb2 = json.loads(r.stdout)
        fbid2 = jfb2.get("id")
        r = run("error_logger.py", "resolve", "--id", fbid2,
                "--resolution", "用真实 id", "--success", "true",
                "--kb-id", "kb_fb2", "--evidence", "ok")
        jrfb2 = json.loads(r.stdout)
        check("resolve no fallback for valid explicit --kb-id",
              jrfb2.get("kb_id_fallback") is not True and jrfb2.get("kb_id") == "kb_fb2",
              str(jrfb2.get("kb_id")))

        # 场景 C：显式不存在 + 记录无 suggested 无 prev_kb → 不关联任何 KB，但 resolve 仍成功且告警
        r = run("error_logger.py", "log", "--type", "tool_error",
                "--message", "compiler crash SIGSEGV in libc allocator during fork at steady state",
                "--context", "run")
        jfb3 = json.loads(r.stdout)
        fbid3 = jfb3.get("id")
        r = run("error_logger.py", "resolve", "--id", fbid3,
                "--resolution", "无经验可关联", "--success", "true",
                "--kb-id", "kb_GHOST", "--evidence", "manual fix")
        jrfb3 = json.loads(r.stdout)
        check("resolve fallback with no suggested -> no KB link but warns",
              jrfb3.get("kb_id_fallback") is True
              and (jrfb3.get("kb_id") in (None, ""))
              and jrfb3.get("ok") is True,
              str(jrfb3.get("kb_id")))

        # 14b) archive：移动而非删除（purge 是删，archive 是卸載）
        r = run("error_logger.py", "archive")
        jar0 = json.loads(r.stdout)
        check("archive refuses to run without any filter",
              jar0.get("ok") is False and "过滤条件" in (jar0.get("error") or ""), str(jar0)[:160])
        before_lines = sum(1 for ln in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8") if ln.strip())
        r = run("error_logger.py", "archive", "--before", "2099-01-01")
        jar1 = json.loads(r.stdout)
        after_lines = sum(1 for ln in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8") if ln.strip())
        arc_lines = sum(1 for ln in open(os.path.join(TMP, "errors.archive.jsonl"), encoding="utf-8") if ln.strip())
        check("archive moves records out of the main log",
              jar1.get("moved_count") == before_lines and after_lines == 0,
              f"before={before_lines} after={after_lines} moved={jar1.get('moved_count')}")
        check("archive keeps the records instead of deleting them",
              arc_lines == before_lines, f"archived={arc_lines} expected={before_lines}")
        js14 = json.loads(run("error_logger.py", "stats").stdout)
        check("stats exposes archived_total", js14.get("archived_total") == before_lines,
              str(js14.get("archived_total")))

        # 14c) report --keep N：轮转只清理本工具生成的报告，不得误删用户自己的文件
        REPORT_DIR14 = os.path.join(TMP, "reports")
        os.makedirs(REPORT_DIR14, exist_ok=True)
        # 先清掉前面各块生成过的报告：轮转只按「最近 N 份」计数，
        # 混进无关文件会让预期数量失真（这也是第一版断言写错的原因）。
        for _f in os.listdir(REPORT_DIR14):
            if _f.endswith(".md"):
                try:
                    os.remove(os.path.join(REPORT_DIR14, _f))
                except OSError:
                    pass
        user_file = os.path.join(REPORT_DIR14, "handmade-note.md")
        with open(user_file, "w", encoding="utf-8") as f:
            f.write("not generated by the skill\n")
        now_t = _time.time()
        for idx, day in enumerate(["2026-01-01", "2026-02-01", "2026-03-01"]):
            p14 = os.path.join(REPORT_DIR14, f"{day}-weekly.md")
            with open(p14, "w", encoding="utf-8") as f:
                f.write("old report\n")
            os.utime(p14, (now_t - (900 - idx * 100),) * 2)
        r = run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--keep", "2")
        jrep = json.loads(r.stdout)
        left = sorted(os.listdir(REPORT_DIR14))
        check("report --keep rotates old reports",
              ("2026-01-01-weekly.md" not in left) and ("2026-03-01-weekly.md" in left),
              str(left))
        check("report --keep preserves non-generated files",
              "handmade-note.md" in left, str(left))
        check("report --keep reports what it removed",
              len((jrep.get("rotated") or {}).get("removed", [])) >= 1, str(jrep.get("rotated")))

        # 14d) auto_fix 召回 KB 但不重复计命中（log 已记过一次）
        hits_before = read_kb_entry(adopt_id).get("hit_count", 0)
        r = run("auto_fix.py", "fix", "--message", "No module named 'yamlinstall' 缺包导致构建失败")
        jaf14 = json.loads(r.stdout)
        check("auto_fix surfaces known_fixes from KB",
              bool(jaf14.get("known_fixes")), str(jaf14.get("known_fixes"))[:160])
        check("auto_fix recall does not double-count hits",
              read_kb_entry(adopt_id).get("hit_count", 0) == hits_before,
              f"before={hits_before} after={read_kb_entry(adopt_id).get('hit_count')}")

        # 15) v1.9.0：拿不到写锁必须给出可读可执行的失败，而不是抛一张栈
        # 首次实战教训：只报「可能有另一个进程正在写入」，使用者无从区分
        # 「确实有活进程在写」与「上次被中断留下的孤儿锁」，只能干等或盲目删锁。
        lock_path = os.path.join(TMP, ".aer.lock")
        os.environ["AER_LOCK_TIMEOUT_SECONDS"] = "0.5"
        try:
            with open(lock_path, "w", encoding="utf-8") as f:
                f.write("99999 %f\n" % _time.time())  # 伪装成刚被别的进程持有
            r = run("knowledge_base.py", "add", "--pattern", "lock contention probe",
                    "--fix", "probe", "--error-type", "other", "--force")
            jlock = _json(r)
            check("lock contention fails as actionable JSON, not a traceback",
                  r.returncode == 2 and jlock.get("error_type") == "lock_timeout"
                  and "Traceback" not in (r.stderr or ""),
                  f"rc={r.returncode} out={r.stdout[:120]} err={(r.stderr or '')[:120]}")
            check("lock timeout names the holder and the stale window",
                  "pid=99999" in (jlock.get("error") or "") and "陈旧阈值" in (jlock.get("error") or ""),
                  str(jlock.get("error"))[:200])
            check("contended write does not silently modify data",
                  not any(e.get("pattern") == "lock contention probe" for e in read_kb().get("entries", [])),
                  str([e.get("pattern") for e in read_kb().get("entries", [])])[:160])
        finally:
            os.environ.pop("AER_LOCK_TIMEOUT_SECONDS", None)

        # 陈旧锁必须能被抢占，否则一次中断会把数据目录永久锁死
        old = _time.time() - 300
        with open(lock_path, "w", encoding="utf-8") as f:
            f.write("99999 %f\n" % old)
        # 陈旧判定以文件系统 mtime 为准（不得看内容里的时间戳），故同时回拨 mtime
        os.utime(lock_path, (old, old))
        r = run("knowledge_base.py", "add", "--pattern", "stale lock recovers",
                "--fix", "probe", "--error-type", "other", "--force")
        jstale = _json(r)
        check("stale lock is preempted so writes can resume",
              r.returncode == 0 and jstale.get("ok") is True, f"rc={r.returncode} out={r.stdout[:120]}")
        check("lock file is released after the write",
              not os.path.exists(lock_path), "锁文件未清理")

        # 15b) v1.9.2：safe_create_dir_target 必须拦住符号链接穿越（TOCTOU 逃逸）
        # 旧实现只用 commonpath 做字符串比较，不解析软链：base 内若有指向 base 之外的
        # 软链（base/evil -> D:\evil），字符串层 target 看似在 base 内，makedirs 却会
        # 跟随软链在 base 外落盘。新实现逐段 readlink 解析，越界即拒。
        # 该攻击依赖真实文件系统软链；部分环境（无开发者模式/非 admin/沙箱）不支持，
        # 故「真实软链」分支只在 islink 真能识别时才跑，否则跳过；并额外用 monkeypatch
        # 模拟软链，使断言与运行环境无关、确能触达判定分支。
        import sys as _tsys
        _tsys.path.insert(0, SCRIPTS)
        import common as _common
        from common import safe_create_dir_target as _safe_dir
        _root = os.path.join(TMP, "safe_dir_root")
        os.makedirs(_root, exist_ok=True)
        _outside = os.path.join(TMP, "safe_dir_outside")
        os.makedirs(_outside, exist_ok=True)

        def _assert_dir(name, parent, expect_ok):
            ok, tgt, _ = _safe_dir(parent, base=_root)
            check(f"safe_create_dir_target {name}", ok is expect_ok, f"ok={ok} target={tgt}")

        # 真实软链：能建且被识别才跑，否则跳过（不报失败）
        _sym = os.path.join(_root, "evil")
        _real_link = False
        try:
            os.symlink(_outside, _sym, target_is_directory=True)
            _real_link = os.path.islink(_sym)
        except (OSError, NotImplementedError, PermissionError):
            _real_link = False
        # 两个软链断言**在任何环境下都恰好各产出 1 条**：支持真实软链就跑真品，
        # 不支持就各记一条 skipped 占位。此前 `if _real_link:` 分支里第二条嵌在 try 中、
        # 建链失败会被 except 吞掉，于是同一套代码在有无 symlink 权限的机器上
        # 总断言数是 2 或 1 —— 直接让元断言 #18（基线对齐）在另一台机器上误报漂移。
        # 「跳过时补一条同数占位」换来的是基线可移植。
        if _real_link:
            _assert_dir("blocks real symlink escape", "evil/sub", False)
        else:
            check("blocks real symlink escape (real FS unsupported, skipped)",
                  True, "no OS symlink support in this env")
        _inner = os.path.join(_root, "inner_target")
        os.makedirs(_inner, exist_ok=True)
        _good_ok = False
        try:
            os.symlink(_inner, os.path.join(_root, "good"), target_is_directory=True)
            _good_ok = os.path.islink(os.path.join(_root, "good"))
        except (OSError, NotImplementedError, PermissionError):
            _good_ok = False
        if _real_link and _good_ok:
            _assert_dir("allows benign in-root symlink", "good/sub", True)
        else:
            check("allows benign in-root symlink (real FS unsupported, skipped)",
                  True, "no OS symlink support in this env")
        # 回归：普通子目录仍放行（不能因加了软链检测把正常路径误杀）
        _assert_dir("allows normal in-root subdir", "normal/sub", True)

        # 确定性模拟软链（与运行环境无关）：让 common 把 root/evil 当作指向 outside 的软链
        _orig_islink = _common.os.path.islink
        _orig_readlink = _common.os.readlink

        def _fake_islink(path):
            if os.path.abspath(path) == os.path.abspath(os.path.join(_root, "evil")):
                return True
            return _orig_islink(path)

        def _fake_readlink(path):
            if os.path.abspath(path) == os.path.abspath(os.path.join(_root, "evil")):
                return _outside
            return _orig_readlink(path)

        _common.os.path.islink = _fake_islink
        _common.os.readlink = _fake_readlink
        try:
            _assert_dir("blocks simulated symlink escape (OS-independent)", "evil/sub", False)
            # 良性模拟软链（指向 base 内部）仍应放行
            _good_link = os.path.join(_root, "good")
            _inner2 = os.path.join(_root, "inner2")
            os.makedirs(_inner2, exist_ok=True)

            def _fake_islink2(path):
                if os.path.abspath(path) == os.path.abspath(_good_link):
                    return True
                return _orig_islink(path)

            def _fake_readlink2(path):
                if os.path.abspath(path) == os.path.abspath(_good_link):
                    return _inner2
                return _orig_readlink(path)

            _common.os.path.islink = _fake_islink2
            _common.os.readlink = _fake_readlink2
            _assert_dir("allows simulated benign in-root symlink", "good/sub", True)
        finally:
            _common.os.path.islink = _orig_islink
            _common.os.readlink = _orig_readlink

        # 15c) v1.9.2：archive 两步写必须「全有或全无」。主日志收缩失败时回滚归档，
        # 避免同一批记录同时出现在主日志与归档（否则 stats 重复计数、破坏「记录优先」）。
        # 注：`import error_logger` 依赖 15b 块已把 SCRIPTS 放进 sys.path——
        # 若将来删除或移位 15b，本块的 import 会 ModuleNotFoundError。
        _os_environ = dict(os.environ)
        os.environ["AER_DATA_DIR"] = TMP
        import error_logger as _el
        try:
            _el.ensure_dir()
            # 隔离护栏（v1.9.9 重写）：路径已改为函数式解析（common.error_log_path /
            # archive_log_path），不再有模块级固化的 LOG_DIR，因此不再依赖
            # 「先设环境变量还是先 import」的行序——旧陷阱从根上消失。
            # 护栏相应升级：直接验证「不固化」这一属性本身（改环境变量后路径必须立即跟着变）。
            # 旧护栏只检查落点，函数化后它会变成永远绿的装饰性断言，故一并替换。
            _tmp_abs = os.path.abspath(TMP) + os.sep
            _p1 = _el.error_log_path()
            _saved_dir = os.environ.get("AER_DATA_DIR")
            os.environ["AER_DATA_DIR"] = os.path.join(TMP, "_alt")
            _p2 = _el.error_log_path()
            if _saved_dir is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _saved_dir
            check("15c path resolution is not frozen at import (env change takes effect)",
                  _p1 != _p2 and os.path.abspath(_p1).startswith(_tmp_abs),
                  f"p1={_p1} p2={_p2}")
            _err_path = _el.error_log_path()
            _arc_path = _el.archive_log_path()
            # 截断写入前仍断言落点：即便路径已函数化，也要防住「解析到了真实数据目录」。
            _isolated = (os.path.abspath(_err_path).startswith(_tmp_abs)
                         and os.path.abspath(_arc_path).startswith(_tmp_abs))
            check("15c in-process paths resolve inside temp data dir (no real-data clobber)",
                  _isolated, f"err={_err_path} arc={_arc_path} tmp={TMP}")
            if not _isolated:
                _err_path = os.path.join(TMP, "errors.jsonl")
                _arc_path = os.path.join(TMP, "errors.archive.jsonl")
            with open(_err_path, "w", encoding="utf-8") as f:
                for i in range(3):
                    f.write(json.dumps({"id": f"arc_{i}", "kind": "error",
                                        "timestamp": "2020-01-0%dT00:00:00+08:00" % (i + 1),
                                        "type": "code_error", "message": "m"}) + "\n")
            with open(_arc_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"id": "arc_old", "kind": "error", "message": "old"}) + "\n")
            _before_main = sum(1 for ln in open(_err_path, encoding="utf-8") if ln.strip())
            _before_arc = sum(1 for ln in open(_arc_path, encoding="utf-8") if ln.strip())
            _orig_write = _el._atomic_write_lines

            def _boom(path, lines):
                if path == _err_path:
                    raise OSError("simulated main-log write failure")
                return _orig_write(path, lines)

            _el._atomic_write_lines = _boom

            class _ArchiveArgs:
                before = "2021-01-01"
                kind = ""
                status = ""
                dry_run = False

            try:
                _el.cmd_archive(_ArchiveArgs())
            except Exception:
                pass
            finally:
                _el._atomic_write_lines = _orig_write
            _after_main = sum(1 for ln in open(_err_path, encoding="utf-8") if ln.strip())
            _after_arc = sum(1 for ln in open(_arc_path, encoding="utf-8") if ln.strip())
            check("archive rollback keeps main log intact on failure",
                  _after_main == _before_main, f"before={_before_main} after={_after_main}")
            check("archive rollback restores archive to prior state (no duplication)",
                  _after_arc == _before_arc, f"before={_before_arc} after={_after_arc}")
        finally:
            os.environ.clear()
            os.environ.update(_os_environ)

        # 15d) v1.9.4：query 与 consult 的 min_score 边界必须一致（>=）。
        # 修复前 query 用严格 >，恰为 0.3 的命中被排除；consult/preflight 用 >=。
        # 先 add 一条已知 pattern，再用 token 重叠恰为 3/10=0.3 的消息 query 0.3，
        # 该条目必须出现在 matches 中（否则边界不闭合）。
        _ra = run("knowledge_base.py", "add", "--pattern",
                  "alpha beta gamma delta epsilon zeta eta theta iota kappa",
                  "--fix", "do the thing", "--error-type", "code_error", "--tags", "t1")
        _ja = {}
        try:
            _ja = json.loads(_ra.stdout)
        except Exception:
            pass
        _edge_id = (_ja or {}).get("id", "")
        r = run("knowledge_base.py", "query", "--message", "alpha beta gamma somethingelse",
                "--min-score", "0.3", "--top", "5")
        jq = _json(r)
        check("query min-score boundary inclusive (>=0.3)",
              bool(_edge_id) and any(m.get("id") == _edge_id for m in jq.get("matches", [])),
              f"id={_edge_id} matches={[m.get('id') for m in jq.get('matches', [])]}")

        # 15e) v1.9.4：import --mode merge 不得用 imported 的统计字段覆盖 live 累计值。
        # 修复前 existing[eid].update(e) 会把旧快照的 hit_count 直接压过 live，倒扣统计。
        # 现在内容字段以导入为准、统计字段取 max（不倒退）。
        _before = json.loads(run("knowledge_base.py", "stats").stdout).get("total_hits", 0)
        _exp = os.path.join(TMP, "kb_merge.json")
        run("knowledge_base.py", "export", "--format", "json", "--out", _exp)
        _raw = json.load(open(_exp, encoding="utf-8"))
        for _e in _raw["entries"]:
            _e["hit_count"] = 2  # 模拟一份较早的快照（只有 2 次命中）
        json.dump(_raw, open(_exp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        run("knowledge_base.py", "import", "--file", _exp, "--mode", "merge")
        _after = json.loads(run("knowledge_base.py", "stats").stdout).get("total_hits", 0)
        check("import merge never decreases hit_count (max not overwrite)",
              _after >= _before, f"before={_before} after={_after}")

        # 15f) v1.9.4：log --auto-cause 未匹配任何已知模式时不得谎报自动归因成功。
        # 修复前 infer_root_cause 对空匹配返回 "unclassified"，auto_cause 仍标 True——
        # 与 CLI 拒绝 --root-cause unclassified 的口径自相矛盾，还污染 stats 的 by_root_cause。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "a completely novel failure nobody has seen before", "--auto-cause")
        jb = _json(r)
        check("auto-cause on unmatched message stays unclassified but not flagged",
              jb.get("root_cause") == "unclassified" and jb.get("auto_cause") is None,
              f"rc={jb.get('root_cause')} auto_cause={jb.get('auto_cause')}")

        # ---------------- v1.9.5：跨时区正确性与脏数据健壮性 ----------------
        # 16a) 时间过滤必须走 datetime_fromiso 单一出口，混时区不得误判。
        # 修复前 query/stats/purge/archive 四处用裸字符串比较 timestamp 与边界：
        # 同一时刻的 Z 与 +08:00 写法被判成「早于」→ purge 误删（不可逆！）；
        # 反向又会把真实更早的记录判成「不早于」→ 漏删。两个方向都必须是真实时间语义。
        _errf = os.path.join(TMP, "errors.jsonl")
        _errbak = ""
        if os.path.exists(_errf):
            with open(_errf, encoding="utf-8") as _f:
                _errbak = _f.read()

        def _mk_rec(_id, _ts):
            return {"id": _id, "timestamp": _ts, "kind": "error", "type": "other",
                    "message": "tz probe", "root_cause": "environment", "status": "open",
                    "severity": "low", "fingerprint": "tzfp", "task": "", "project": "",
                    "tool": "", "command": "", "context": "", "reflection": "",
                    "resolution": "", "resolved_at": "", "evidence": ""}

        try:
            with open(_errf, "w", encoding="utf-8") as _f:
                _f.write(json.dumps(_mk_rec("tzsame01", "2026-09-16T02:00:00Z")) + "\n")
            r = run("error_logger.py", "purge", "--before", "2026-09-16T10:00:00+08:00", "--dry-run")
            _j = _json(r)
            check("16a tz-safe: same instant across zones is not before (no false delete)",
                  _j.get("would_delete_count") == 0, f"count={_j.get('would_delete_count')}")

            with open(_errf, "w", encoding="utf-8") as _f:
                _f.write(json.dumps(_mk_rec("tzearl02", "2026-09-16T10:00:00+08:00")) + "\n")
            r = run("error_logger.py", "purge", "--before", "2026-09-16T03:00:00Z", "--dry-run")
            _j = _json(r)
            check("16a tz-safe: genuinely earlier across zones is before (no missed delete)",
                  _j.get("would_delete_count") == 1, f"count={_j.get('would_delete_count')}")
        finally:
            with open(_errf, "w", encoding="utf-8") as _f:
                _f.write(_errbak)

        # 16e) self_review 的时间窗口与 error_logger 同源，也必须走 datetime_fromiso。
        # 修复前 load_errors 裸比较 `ts < cutoff`：构造一条 UTC(Z) 时间戳、与 cutoff
        # 同一天但「小时数更小」的记录——真实时间上它晚于 cutoff（应统计），
        # 字符串比较却判它更早而漏掉，直接让 review/report/trend 少统计记录。
        _errf2 = os.path.join(TMP, "errors.jsonl")
        _errbak2 = ""
        if os.path.exists(_errf2):
            with open(_errf2, encoding="utf-8") as _f:
                _errbak2 = _f.read()
        try:
            from datetime import datetime as _dt, timedelta as _td, timezone as _tz
            _cst = _tz(_td(hours=8))
            _nowdt = _dt.now(_cst)
            _yday = (_nowdt - _td(days=1)).strftime("%Y-%m-%d")
            # 小时取 now-1：字符串上小于 cutoff 小时（触发旧实现的误判），
            # 真实时间上 +8h 后仍晚于 cutoff（理应被统计）。
            _hh = max(_nowdt.hour - 1, 0)
            with open(_errf2, "w", encoding="utf-8") as _f:
                _f.write(json.dumps(_mk_rec("tzwin01", f"{_yday}T{_hh:02d}:00:00Z")) + "\n")
            r = run("self_review.py", "review", "--days", "1", "--output", "json")
            _j = _json(r)
            check("16e self_review honors real time across tz (no missed records)",
                  r.returncode == 0 and _j.get("total", 0) >= 1,
                  f"rc={r.returncode} total={_j.get('total')}")
        finally:
            with open(_errf2, "w", encoding="utf-8") as _f:
                _f.write(_errbak2)

        # 16b/16c/16d) load_kb 出口规范化：脏数据不得让检索/写入崩溃，也不得吞掉用户分类。
        _kbf = os.path.join(TMP, "knowledge_base.json")
        _kbbak = ""
        if os.path.exists(_kbf):
            with open(_kbf, encoding="utf-8") as _f:
                _kbbak = _f.read()
        _impf = os.path.join(TMP, "import_probe.json")
        try:
            # 缺 id 的条目：下游 _rank_entries 用 e["id"] 硬下标 → 修复前 KeyError 崩溃
            json.dump({"entries": [{"pattern": "no id probe", "fix": "f", "error_type": "other",
                                    "tags": [], "hit_count": 0, "status": "active"}]},
                      open(_impf, "w", encoding="utf-8"), ensure_ascii=False)
            run("knowledge_base.py", "import", "--file", _impf, "--mode", "replace")
            r = run("knowledge_base.py", "query", "--message", "no id probe", "--min-score", "0.3")
            check("16b missing id does not crash query (normalize at load)",
                  r.returncode == 0 and '"ok": true' in r.stdout, f"rc={r.returncode}")

            # 缺 pattern 的条目：find_duplicate 用 entry["pattern"] 硬下标 → 修复前 add 崩溃
            json.dump({"entries": [{"id": "kb_0001", "fix": "f", "error_type": "other",
                                    "tags": [], "hit_count": 0, "status": "active"}]},
                      open(_impf, "w", encoding="utf-8"), ensure_ascii=False)
            run("knowledge_base.py", "import", "--file", _impf, "--mode", "replace")
            r = run("knowledge_base.py", "add", "--pattern", "brand new pattern zzz",
                    "--fix", "brand new fix qqq", "--error-type", "other")
            check("16c missing pattern does not crash add (normalize at load)",
                  r.returncode == 0 and '"ok": true' in r.stdout, f"rc={r.returncode}")

            # 自定义 error_type 必须原样保留：preflight --task-type 正是按它做定向检索，
            # 若规范化把非受控枚举值改写为 other，用户分类会静默丢失、检索不到。
            json.dump({"entries": [{"id": "kb_netx", "pattern": "custom net category vv",
                                    "fix": "f", "error_type": "network", "tags": [],
                                    "hit_count": 2, "status": "active",
                                    "created_at": "2026-09-18T10:00:00+08:00"}]},
                      open(_impf, "w", encoding="utf-8"), ensure_ascii=False)
            run("knowledge_base.py", "import", "--file", _impf, "--mode", "replace")
            r = run("knowledge_base.py", "preflight", "--n", "5", "--task-type", "network")
            _j = _json(r)
            _ids = [t.get("id") for t in _j.get("preflight", [])]
            check("16d custom error_type preserved for preflight --task-type",
                  "kb_netx" in _ids, str(_ids))

            # 16f) stale-check 曾绕过 load_kb 直接 json.load，脏数据会 KeyError 崩溃
            json.dump({"entries": [{"fix": "f", "error_type": "other", "tags": [],
                                    "hit_count": 0, "status": "active",
                                    "created_at": "2020-01-01T00:00:00+08:00"}]},
                      open(_impf, "w", encoding="utf-8"), ensure_ascii=False)
            run("knowledge_base.py", "import", "--file", _impf, "--mode", "replace")
            r = run("self_review.py", "stale-check")
            check("16f stale-check survives dirty entry without id",
                  r.returncode == 0 and '"ok": true' in r.stdout, f"rc={r.returncode}")

            # 16g) auto_fix 的 --analyze-json 非法时须给出 ok:false，而不是抛栈
            r = run("auto_fix.py", "fix", "--analyze-json", "not-json")
            _j = _json(r)
            check("16g auto_fix rejects invalid --analyze-json with ok:false",
                  r.returncode == 0 and _j.get("ok") is False,
                  f"rc={r.returncode} out={(r.stdout or '')[:60]}")

            # 16h) import 的计数字段非数字时不得崩溃（CSV 是人工可编辑的）
            _csv = os.path.join(TMP, "bad_counters.csv")
            with open(_csv, "w", encoding="utf-8", newline="") as _f:
                _f.write("id,pattern,fix,error_type,tags,hit_count,success_count,fail_count,"
                         "status,created_at,updated_at\n")
                _f.write("kb_0001,p,f,other,,abc,,,active,,\n")
            r = run("knowledge_base.py", "import", "--file", _csv, "--mode", "merge")
            check("16h import tolerates non-numeric counters (no crash)",
                  r.returncode == 0 and '"ok": true' in r.stdout, f"rc={r.returncode}")

            # 16i) query 的时间排序必须经 datetime 解析，不能按裸字符串字典序。
            # 09:30:00Z 实际晚于 10:00:00+08:00（相差 7.5h），字符串里却排在前面
            # ——裸字符串排序会把旧记录当成最新错误推给用户。
            _errf16 = os.path.join(TMP, "errors.jsonl")
            with open(_errf16, "a", encoding="utf-8") as _f:
                _f.write(json.dumps({"id": "tzsort_old", "kind": "error", "type": "code_error",
                                     "message": "tz-sort-older", "status": "open",
                                     "timestamp": "2026-09-19T10:00:00+08:00"},
                                    ensure_ascii=False) + "\n")
                _f.write(json.dumps({"id": "tzsort_new", "kind": "error", "type": "code_error",
                                     "message": "tz-sort-newer", "status": "open",
                                     "timestamp": "2026-09-19T09:30:00Z"},
                                    ensure_ascii=False) + "\n")
            r = run("error_logger.py", "query", "--type", "code_error")
            _msgs = [x.get("message") for x in (_json(r) or {}).get("records", [])]
            check("16i query sorts by real instant across timezones (not string order)",
                  "tz-sort-newer" in _msgs and "tz-sort-older" in _msgs
                  and _msgs.index("tz-sort-newer") < _msgs.index("tz-sort-older"),
                  str(_msgs[:6]))

            # 16j) KB JSON import：顶层列表须收下且与 CSV 共用同一字段集补齐。
            # 条目故意缺 pattern、tags 写成列表、计数字段写成字符串——
            # 缺 pattern 昔日要到下游 score_match(tokenize(None)) 才崩，离数据源很远。
            # 条目故意缺 pattern、tags 写成管道串/列表、计数字段写成字符串。
            # 其中 tags 是关键：load_kb 的规范化对 tags 是 `isinstance(list) else []`，
            # 管道串会被**静默丢弃**成 []，只有入口处的 _norm_entry 会把它拆开——
            # 故第二条断言考验的是「正确的类型被落盘」，而不是简单的「没崩」。
            _js = os.path.join(TMP, "list_toplevel.json")
            with open(_js, "w", encoding="utf-8") as _f:
                _f.write(json.dumps(
                    [{"id": "kb_x1", "fix": "f1", "tags": "alpha|beta",
                      "hit_count": "7", "success_count": None},
                     {"id": "kb_x2", "pattern": "p2", "fix": "f2", "tags": ["a", "b"]}],
                    ensure_ascii=False))
            r = run("knowledge_base.py", "import", "--file", _js, "--mode", "replace")
            check("16j import accepts top-level list without crash",
                  r.returncode == 0 and _json(r).get("ok") is True,
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")
            r = run("knowledge_base.py", "list")
            _ents = (_json(r) or {}).get("entries", [])
            _bymsg = {e.get("id"): e for e in _ents}
            check("16j import keeps pipe-string and list tags (not silently dropped)",
                  (_bymsg.get("kb_x1", {}).get("tags") == ["alpha", "beta"])
                  and (_bymsg.get("kb_x2", {}).get("tags") == ["a", "b"]),
                  str({k: (v or {}).get("tags") for k, v in _bymsg.items()}))

            # 16k) KB JSON import：畸形 JSON 须给 ok:false 而非抛栈（输出契约）
            _bad = os.path.join(TMP, "broken.json")
            with open(_bad, "w", encoding="utf-8") as _f:
                _f.write("{not-json")
            r = run("knowledge_base.py", "import", "--file", _bad, "--mode", "merge")
            check("16k malformed JSON import returns ok:false (no traceback)",
                  r.returncode == 0 and _json(r).get("ok") is False, f"rc={r.returncode}")

            # 16l) auto_fix --analyze-json 是合法 JSON 但非对象（[1,2]）同样须
            # ok:false：下游一律 analysis.get(...)，非 dict 会 AttributeError 抛栈。
            r = run("auto_fix.py", "fix", "--analyze-json", "[1,2]")
            check("16l auto_fix rejects non-dict --analyze-json with ok:false",
                  r.returncode == 0 and _json(r).get("ok") is False,
                  f"rc={r.returncode} out={(r.stdout or '')[:60]}")

            # 16m) 脏时间戳（不足 6 字符）不得让任何命令崩溃。
            # common.datetime_fromiso 的降级分支原用 txt[-6] 判时区后缀，
            # 短串越界抛 IndexError，而全部调用方只捕获 ValueError/TypeError——
            # 一条脏记录就能让 query / stats 整个崩掉（脏数据不得崩是本技能硬纪律）。
            with open(_errf16, "a", encoding="utf-8") as _f:
                _f.write(json.dumps({"id": "dirtysts", "kind": "error", "type": "code_error",
                                     "message": "dirty-ts-record", "status": "open",
                                     "timestamp": "abc"}, ensure_ascii=False) + "\n")
            r = run("error_logger.py", "query", "--type", "code_error")
            check("16m dirty short timestamp does not crash query",
                  r.returncode == 0 and _json(r).get("ok") is True, f"rc={r.returncode}")
            r = run("error_logger.py", "stats", "--since", "2026-01-01T00:00:00+08:00")
            check("16m dirty short timestamp does not crash stats --since",
                  r.returncode == 0 and _json(r).get("ok") is True, f"rc={r.returncode}")

            # 16n) --analyze-json 的 key_info 非对象不得崩（下游一律按 dict .get 取用）
            r = run("auto_fix.py", "fix", "--analyze-json",
                    "{\"category\":\"missing_module\",\"key_info\":[1,2]}")
            check("16n auto_fix tolerates non-dict key_info (no crash)",
                  r.returncode == 0 and _json(r).get("ok") is True, f"rc={r.returncode}")

            # 16o) missing_module 是非字符串时，安全闸门须「拒绝」而不是自己崩掉
            # （原实现 (name or "").strip() 对 int 直接 AttributeError）
            r = run("auto_fix.py", "fix", "--analyze-json",
                    "{\"category\":\"missing_module\",\"key_info\":{\"missing_module\":123}}")
            _fr = (_json(r) or {}).get("fix_result") or {}
            check("16o package gate rejects non-string module instead of crashing",
                  r.returncode == 0 and (_json(r) or {}).get("ok") is True
                  and _fr.get("rejected") is True,
                  f"rc={r.returncode} fr={str(_fr)[:120]}")

            # 16p) 错误日志里出现「合法 JSON 但不是记录对象」的行（如 [1,2]）不得让
            # 任何命令崩溃：旧实现只要 json.loads 成功就 append，而下游一律 rec.get(...)，
            # 一条这样的行就能让整份错误库不可查询（脏数据不得崩是本技能硬纪律）。
            with open(_errf16, "a", encoding="utf-8") as _f:
                _f.write("[1,2]\n")
            r = run("error_logger.py", "query", "--type", "code_error")
            _recs16p = (_json(r) or {}).get("records", [])
            check("16p non-dict line in log does not crash query (and stays out of records)",
                  r.returncode == 0 and _json(r).get("ok") is True
                  and all(isinstance(x, dict) for x in _recs16p),
                  f"rc={r.returncode} n={len(_recs16p)} types={[type(x).__name__ for x in _recs16p][:4]}")
            r = run("error_logger.py", "hotspots")
            check("16p non-dict line in log does not crash hotspots",
                  r.returncode == 0 and _json(r).get("ok") is True, f"rc={r.returncode}")

            # 16q) 知识库文件顶层不是对象（第三方导出的裸列表）时不得崩溃：
            # 旧实现接着执行 kb["version"] = 2 → TypeError，add/query/stats/preflight
            # 无一幸免——知识库不可用在闭环里等于「经验全部失忆」。
            with open(_kbf, "w", encoding="utf-8") as _f:
                _f.write(json.dumps([{"id": "kb_top1", "pattern": "p", "fix": "f"}]))
            r = run("knowledge_base.py", "stats")
            check("16q KB file with non-dict top level does not crash stats",
                  r.returncode == 0 and _json(r).get("ok") is True,
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")

            # 16r) 条目 tags 里混入非字符串元素不得让检索崩溃：
            # score_match 会对每个 tag 调 tag.lower()，脏 tags 让崩溃点落在 matcher 里，
            # 而数据是别处写入的——典型「处理错误的代码自己也崩」。
            write_kb([{"id": "kb_dirtytag", "pattern": "dirty tag probe xyz", "fix": "f",
                       "error_type": "code_error", "tags": [1, {"k": "v"}],
                       "created_at": "2026-09-16T00:00:00+08:00", "updated_at": "",
                       "hit_count": 0, "success_count": 0, "fail_count": 0,
                       "status": "active", "stale_reason": ""}])
            r = run("knowledge_base.py", "query", "--message", "dirty tag probe xyz", "--min-score", "0.3")
            check("16r non-string tag elements do not crash query (normalized at load)",
                  r.returncode == 0 and _json(r).get("ok") is True
                  and (_json(r) or {}).get("total_kb") == 1,
                  f"rc={r.returncode} out={(r.stdout or '')[:100]}")

            # 16s) add --force 更新已有条目时，未给 --tags 不得静默抹掉原标签：
            # tags 参与 score_match 的 +0.1 加成，抹掉等于让该经验在检索里悄悄降级，
            # 用户看到的只是「最近好像没再命中它」，无从归因（静默数据丢失）。
            # 注：必须让 find_duplicate 真的判定为重复（阈值 0.7，取 pattern/fix 相似度均值），
            # 否则会走进「新增」分支、压根不执行那条被修的赋值，断言就变成永远绿的装饰品
            # ——这一点是反证跑出来的（旧的第一版用例 fix 文本 token 零重叠，相似度 0.5，
            # 于是断言 while green even when the fix is reverted）。故这里连 action=="updated"
            # 一起断言：先证明走的确实是更新分支，再验证标签没被抹掉。
            write_kb([{"id": "kb_tagkeep", "pattern": "force-update keeps tags alpha beta",
                       "fix": "restart the worker pool", "error_type": "code_error",
                       "tags": ["keepme"], "created_at": "2026-09-16T00:00:00+08:00",
                       "updated_at": "", "hit_count": 0, "success_count": 0,
                       "fail_count": 0, "status": "active", "stale_reason": ""}])
            r = run("knowledge_base.py", "add", "--pattern", "force-update keeps tags alpha beta",
                    "--fix", "restart the worker pool and clear cache",
                    "--error-type", "code_error", "--force")
            check("16s add --force without --tags preserves existing tags",
                  r.returncode == 0 and _json(r).get("ok") is True
                  and _json(r).get("action") == "updated"
                  and read_kb_entry("kb_tagkeep").get("tags") == ["keepme"],
                  f"action={(_json(r) or {}).get('action')} tags={read_kb_entry('kb_tagkeep').get('tags')}")

            # 16t) list --sort date 必须按真实时刻排，不能按裸字符串字典序：
            # created_at 可能来自另一台机器导出的条目（Z 后缀 vs +08:00），
            # 那时 09:30:00Z（晚）在字符串里排在 10:00:00+08:00（早）之前。
            # list --sort date 的用途正是「看最新沉淀了什么」，排错即看错。
            write_kb([
                kb_entry("kb_sortolder", "sort probes one", created="2026-09-19T10:00:00+08:00"),
                kb_entry("kb_sortnewer", "sort probes two", created="2026-09-19T09:30:00Z"),
            ])
            r = run("knowledge_base.py", "list", "--sort", "date")
            _ids16t = [e.get("id") for e in (_json(r) or {}).get("entries", [])]
            check("16t list --sort date orders by real instant across timezones",
                  "kb_sortnewer" in _ids16t and "kb_sortolder" in _ids16t
                  and _ids16t.index("kb_sortnewer") < _ids16t.index("kb_sortolder"),
                  str(_ids16t))

            # 16u) query --limit 负数必须显式报错：records[:-1] 是合法切片，
            # 会静默返回「除最后一条以外的全部记录」——比崩溃更坏的失败是给错数据。
            r = run("error_logger.py", "query", "--limit", "-1")
            check("16u query rejects negative --limit instead of silent wrong slice",
                  r.returncode == 0 and _json(r).get("ok") is False,
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")
        finally:
            with open(_kbf, "w", encoding="utf-8") as _f:
                _f.write(_kbbak)

        # 17) v1.9.9：命令包装器 aer_wrap——把「执行」与「记录」绑在一起。
        # 背景：闭环第一步「捕获并记录」此前完全依赖使用者自觉；忘了跑 log，
        # 后面七步（归因/查库/反思/修复/沉淀/自检/回顾）全是空谈。
        # 包装器让「命令失败」这件事本身触发记录，不再需要记得补一步。
        _errf17 = os.path.join(TMP, "errors.jsonl")

        def _err_line_count():
            if not os.path.exists(_errf17):
                return 0
            with open(_errf17, encoding="utf-8") as _f:
                return sum(1 for _ln in _f if _ln.strip())

        _n0 = _err_line_count()
        _r = run("aer_wrap.py", "--type", "code_error", "--", PY, "-c", "print('wrap-ok')")
        check("17a aer_wrap passes success through (exit 0, stdout intact, no record)",
              _r.returncode == 0 and "wrap-ok" in (_r.stdout or "")
              and _err_line_count() == _n0,
              f"rc={_r.returncode} out={(_r.stdout or '')[:60]} n={_err_line_count()}")

        _r = run("aer_wrap.py", "--type", "code_error", "--tool", "python", "--auto-cause",
                 "--", PY, "-c", "raise ValueError('wrap-boom')")
        check("17b aer_wrap records on failure and preserves the exit code",
              _r.returncode != 0 and _err_line_count() == _n0 + 1
              and "[aer_wrap] 错误已自动记录" in (_r.stderr or ""),
              f"rc={_r.returncode} n={_err_line_count()}")

        _n1 = _err_line_count()
        _r = run("aer_wrap.py", "--type", "code_error", "--no-log", "--",
                 PY, "-c", "import sys; sys.exit(7)")
        check("17c aer_wrap --no-log suppresses recording (exit code still propagates)",
              _r.returncode == 7 and _err_line_count() == _n1,
              f"rc={_r.returncode} n={_err_line_count()}")

        _r = run("aer_wrap.py", "--type", "tool_error", "--no-log", "--",
                 "definitely-not-a-real-cmd-xyz")
        check("17d aer_wrap maps a missing command to exit 127",
              _r.returncode == 127, f"rc={_r.returncode}")

        # 19) v1.9.11：query 默认 min_score=0 不得注水 hit_count（与 consult/preflight 同纪律）
        # 修复前 cmd_query 只要 score>=min_score 就 bump_hits，min_score 默认 0 →
        # 任意无相关性 query 都把 score 降序的 top-N 条目各 +1，污染命中信号、干扰 prune 过时判断。
        write_kb([kb_entry("kb_qdef", "unique default-min-score probe pattern aaa", tags=["qdef"])])
        _before_q = hits_of().get("kb_qdef", 0)
        run("knowledge_base.py", "query", "--message", "totally unrelated zzz no overlap at all", "--top", "5")
        _after_q = hits_of().get("kb_qdef", 0)
        check("query default min_score(0) does NOT bump hit_count",
              _after_q == _before_q, f"before={_before_q} after={_after_q}")
        run("knowledge_base.py", "query", "--message", "unique default-min-score probe pattern aaa",
            "--min-score", "0.3", "--top", "5")
        _after_q2 = hits_of().get("kb_qdef", 0)
        check("query with min_score>0 still bumps hit_count",
              _after_q2 == _before_q + 1, f"before={_before_q} after={_after_q2}")

        # 18) v1.9.7 元断言：SKILL.md 声明的基线断言数必须与本套件实际断言数一致。
        # 背景：这个数字历史上漂移过多次（v1.9.4 的说明里就写着「同步修正 SKILL.md 断言基线」），
        # 一旦加了断言忘了同步文档，「基线」就失去参照意义，而人工看不出来。
        # 现在把一致性本身变成断言，漂移即红——与 common.py 集中常量的思路同源。
        _claimed = None
        try:
            with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as _f:
                _m = re.search(r"当前基线：\*\*(\d+) 项断言\*\*", _f.read())
            if _m:
                _claimed = int(_m.group(1))
        except OSError:
            pass
        _actual_total = len(CHECKS) + 1  # +1 = 本条自身（此刻尚未 append）
        check("18 SKILL.md baseline count matches actual assertions (no doc drift)",
              _claimed == _actual_total,
              f"claimed={_claimed} actual={_actual_total}")

        failed = [c for c in CHECKS if not c[1]]
        print(f"\n==== {len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed ====")
        if failed:
            for name, _, detail in failed:
                print(f"  FAILED: {name} {detail}")
            return 1
        return 0
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
        # 清理本套件运行产生的 __pycache__（.pyc 是 import 副产物，避免后续上传闸门 J1 MINOR 误报）
        for dp, _dirs, fs in os.walk(SKILL_DIR):
            for f in fs:
                if f.endswith(".pyc"):
                    try:
                        os.remove(os.path.join(dp, f))
                    except OSError:
                        pass
        for dp, dirs, _fs in os.walk(SKILL_DIR, topdown=False):
            if os.path.basename(dp) == "__pycache__" and not os.listdir(dp):
                try:
                    os.rmdir(dp)
                except OSError:
                    pass


if __name__ == "__main__":
    sys.exit(main())
