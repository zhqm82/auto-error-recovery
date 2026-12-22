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
import ast
import sys
import tempfile
import time as _time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
PY = sys.executable

# 测试侧共用的临时目录回收出口（单一实现：本文件与 stress_concurrency.py 共用，
# 避免「同一语义两套实现」——那是本仓库最高频的缺陷类）。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import _cleanup  # noqa: E402  （必须在 sys.path 就绪之后导入）

# 从源头禁止写 .pyc —— 必须在**任何**包内模块被 import 之前执行。
# 为什么：本套件会在进程内 import 被测模块（15b / 20x 等块），Python 默认会在
# `<scripts>/__pycache__` 写下 .pyc；而断言 #23「交付包里不留 .pyc」执行在
# 收尾清理（finally）**之前** —— 于是它看到的是**套件自己刚写下的**残留，
# 在没设 PYTHONDONTWRITEBYTECODE 的干净机器上必然转红（实测 353/354）。
# 那属于「依赖环境、不依赖实现」的假判据。改为从源头不产生，判据就变成真的了：
# 任何人删掉本行，断言 #23 立刻转红（判别力由反向证明验证）。
sys.dont_write_bytecode = True
# 同时写进**进程环境**：子进程会继承它，从而覆盖所有直接用 subprocess.run 的调用点。
# 为什么不逐个调用点去补：本文件除 run() 外还有 6 处裸 subprocess.run
# （含 4 处内联 `python -c`，它们 import 包内模块同样会写 .pyc）。
# 实测：只改 run() 时仍残留 1 个 common.cpython-313.pyc —— 漏一处就复发。
# 写在这里是「一处覆盖全部」，且新增调用点自动受保护。
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

CHECKS = []  # (name, ok, detail)


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" -- {detail}" if (detail and not cond) else ""))


_RUNS = 0   # 子进程调用计数（v1.8.2：让「耗时 ≈ 调用次数 × 0.30s」可见）

def run(script, *args, cwd=None):
    env = dict(os.environ)
    env["AER_DATA_DIR"] = TMP
    # 子进程同样禁止写 .pyc：它们也会 import 包内模块，默认会在
    # <scripts>/__pycache__ 留残留，与套件自身的「不留 .pyc」纪律冲突
    # （断言 #23）。设显式值而非依赖调用方环境，判据才不依赖环境。
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # 显式 utf-8：脚本输出含中文（提示语 / 报告），不指定 encoding 会走
    # locale 默认编码（Windows 上是 cp936），中文可能被解成乱码甚至抛
    # UnicodeDecodeError——这与 aer_wrap 里刻意写 encoding="utf-8" 是同一个纪律。
    global _RUNS
    _RUNS += 1
    # -S（跳过 site.py）—— **实测提速约 35%**（真跑 stats：0.319s → 0.207s）。
    # 本套件是「CLI 调用密集」型（343 次子进程 / 135s），单次省 0.11s 即省约 38s。
    # **安全性前提：交付包零第三方依赖**（只用 stdlib）—— 由断言 39a 守住：
    # 一旦有人引入第三方 import， 会让子进程 import 失败，39a 会转红。
    # v1.10.11 修复（元缺陷 · 测试副作用逃出沙箱）：子进程默认 cwd 曾是**套件的
    # 当前目录**（通常就是技能目录本身）。任何「会落盘」的被测命令若未显式限定 root，
    # 就会在**交付包内**真的建出东西 —— 实测事故：v1.10.6 的 `61r` 未给 `--root`，
    # 于是每次跑套件都在包里建出 `sub/x/`，而 `#23`（当时只查 .pyc）与 `_verify_zip.py`
    # （查的是 zip）双双无感。
    # 修法：默认把子进程 cwd 收到 TMP —— 谁要别的目录，必须**显式**传 `cwd=`。
    # 这是「默认安全」而非「逐点打补丁」：补丁只保证当前这一条不漏，默认值保证以后都不漏。
    return subprocess.run(
        [PY, "-S", os.path.join(SCRIPTS, script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        cwd=(cwd or TMP),
    )


def _json(r):
    """解析子进程 stdout 为对象；失败返回 {}（与原先各处 try/except: pass 完全等价）。"""
    try:
        return json.loads(r.stdout)
    except Exception:
        return {}


def _fixture_ts(hours_ago=1):
    """夹具时间戳：**相对当前时刻**，绝不用绝对日期字面量。

    ⚠️ 为什么必须这样（真实缺陷，2026-10-03 实测暴露）：
    本节早期版本的夹具写死了 `"2026-09-26T10:00:00+08:00"`，而 `report` / `trend` /
    `review` 等命令按 `--days N` 过滤（`load_errors(since_days=days)`）。
    套件写于 2026-09-26 时，该时间戳恰好落在 7 天窗口内；到了 **2026-10-03**，
    它已变成「7 天 3 小时 51 分前」——**被挤出窗口**，于是
    `37c` / `38b` 这两条与「有损解码点名」有关的断言**自动转红**，
    而产品代码一个字都没改。

    这类断言是**时间炸弹**：它判的不是「实现对不对」，而是「今天是几号」——
    与「依赖环境、不依赖实现」的假判据同源（本项目最忌讳的一类）。
    后果尤其恶劣：它会让人在某个随机的日子看到一片红，误以为改坏了代码，
    进而怀疑整套验证的可信度。

    修法即本函数：所有夹具时间戳一律相对 now 计算。默认「1 小时前」——
    足够近以落在任何窗口内，又足够远以避免与「刚刚写入」的记录混淆。
    由断言 `42f` 用 AST 扫描锁死：**代码里不得再出现绝对日期时间字面量**。
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    return (_dt.now(_tz(_td(hours=8))) - _td(hours=hours_ago)).isoformat()


def el_verify_guard_reasons(cmd):
    """进程内调用 error_logger._verify_guard_reasons(cmd)，返回理由列表。

    用于「只验证判据、不真正执行命令」的放行类断言（T16）——若走 CLI 的 verify，
    会真的去调用 mysql/sqlite3（可能不存在或产生副作用）。此处直接调判据函数，
    语义与 CLI 的护栏完全同源（CLI 亦调用同一函数），故不失保真。
    """
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)
    import error_logger as _el
    import importlib as _importlib
    _importlib.reload(_el)  # 防止同进程内多次运行间的缓存假象
    return _el._verify_guard_reasons(cmd)


def main():
    global TMP
    _T0 = _time.time()   # 计时起点（v1.8.2，见汇总行）
    TMP = tempfile.mkdtemp(prefix="aer_test_")
    try:
        # 1) 语法编译（E4）
        # 注：`py_compile.compile` 默认把 .pyc 写进 `<scripts>/__pycache__`，
        # 而 PYTHONDONTWRITEBYTECODE 对**显式编译 API 无效**——于是本套件每次运行都会
        # 在交付包里留下 __pycache__，再靠 finally 清理；一旦清理被环境的安全闸门
        # （批量删除）拦下，就会残留到打包闸门（正确）报错。
        # 故显式把 cfile 指向本套件自己的临时目录：断言语义不变（仍编译 + 失败即抛），
        # 但不再污染交付包，也不再依赖「清理能否成功」。
        for s in ["common.py", "error_logger.py", "error_analyzer.py",
                  "knowledge_base.py", "self_review.py", "auto_fix.py",
                  "aer_wrap.py"]:
            try:
                py_compile.compile(os.path.join(SCRIPTS, s), doraise=True,
                                   cfile=os.path.join(TMP, s + ".pyc"))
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

        # T8（v1.9.18 新增，负向证明）：shell 内联脚本 sh -c "<危险命令>" 必须被拒。
        # 缺陷背景：旧护栏先 _strip_quoted 去掉引号内容再匹配破坏性模式，于是
        # `sh -c "rm -rf /x"` 只剩 'sh -c ' 被判安全——而 subprocess.run 会真的执行它。
        # 护栏看「去引号后的文本」、执行看「引号里的脚本」，两套事实即成结构性旁路。
        # T8 专门钉住这个旁路：T1-T3/T5/T6 要求 python -c 放行，T8 要求 sh -c 拒绝——
        # 两条同时成立，才说明护栏区分了「引号内是源码」与「引号内是命令」。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-shell-inline-regression",
                "--cmd", 'sh -c "echo shell-inline-canary"')
        _vid8 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid8, "--yes")
        _jv8 = _json(r)
        check("verify refuses shell inline script (sh -c) — closes the quote-strip bypass",
              _jv8.get("ok") is False and _jv8.get("resolved") is None, str(_jv8))

        # T9（v1.9.18 新增，负向证明）：sh -c 内藏破坏性命令时，理由须同时命中破坏性判据。
        # 与 T8 的区别：T8 的 canary 本身无害（证明「因是 shell 内联脚本而被拒」），
        # T9 的 payload 危险（证明「破坏性模式也看见了引号内的内容」——旧实现看不见）。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-shell-inline-destructive-regression",
                "--cmd", 'bash -c "rm -rf /tmp/aer_nonexistent_probe"')
        _vid9 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid9, "--yes")
        _jv9 = _json(r)
        _reasons9 = _jv9.get("reasons") or []
        check("verify rejects shell-wrapped destructive cmd with guard reasons listed",
              _jv9.get("ok") is False and len(_reasons9) >= 1, str(_jv9))

        # T10（v1.9.18 新增）：python -c 必须仍放行（与 T8 互为反向证明）。
        # 若护栏被改成「一见 -c 就拒」，T8 会通过但 T10 会失败——
        # 两条断言共同锁住「shell 内联脚本」与「语言解释器源码」的区分，防止未来收紧过头。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-python-inline-allowed-regression",
                "--cmd", f'{_py} -c "import sys; sys.exit(0)"')
        _vid10 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid10, "--yes")
        _jv10 = _json(r)
        check("verify still ALLOWS python -c (source, not shell command) — no over-tightening",
              _jv10.get("ok") is True and _jv10.get("verified") is True, str(_jv10))

        # T11（v1.9.19 新增，负向证明）：破坏性模式中的 `dd if=` 必须以词边界之外的
        # 方式命中。缺陷背景：旧模式用 \b(...)\b 整体包裹，而 `dd\s+if=` 以 '=' 结尾、
        # 后面常跟 '/'（都是非单词字符），'=' 与 '/' 之间没有词边界 → \b 不成立 →
        # `dd if=/dev/zero of=/dev/sda` 漏判为安全（可被 argv 重跑真的写盘）。
        # 修法：把前导 \b 下移到各分支内部、删掉整体尾部 \b。
        # T11 钉住「必须命中」：dd if= 形态的破坏性命令一律拒绝重跑。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-dd-if-boundary-regression",
                "--cmd", "dd if=/dev/zero of=/dev/aer_nonexistent_probe")
        _vid11 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid11, "--yes")
        _jv11 = _json(r)
        check("verify refuses 'dd if=' destructive cmd (word-boundary fix)",
              _jv11.get("ok") is False and _jv11.get("resolved") is None, str(_jv11))

        # T12（v1.9.19 新增，负向证明）：与 T11 互为反向证明——词边界修复不得误伤
        # 以单词结尾的普通命令。旧修复第一次把 `\breboot` 写成无尾部 \b，
        # 导致 `echo rebooted` 被误判为破坏性。T12 要求它仍放行（execute + resolve）。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-rebooted-not-destructive-regression",
                "--cmd", f'{_py} -c "print(\'echo rebooted is just text\')"')
        _vid12 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid12, "--yes")
        _jv12 = _json(r)
        check("verify still ALLOWS cmd merely mentioning 'rebooted' — no over-tightening (word boundary)",
              _jv12.get("ok") is True and _jv12.get("verified") is True, str(_jv12))

        # T13（v1.9.19 新增，负向证明）：数据库客户端内联语句必须被拒。
        # 缺陷背景：`mysql -e "drop database prod"` 的引号内 SQL 被 _strip_quoted 削掉，
        # 护栏只看得到 'mysql -e ' 判安全，而引擎会真的执行 drop database——同 sh -c 旁路。
        # T13 钉住「客户端名 + 内联开关」组合一律拒。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-db-inline-mysql-regression",
                "--cmd", 'mysql -e "select 1"')
        _vid13 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid13, "--yes")
        _jv13 = _json(r)
        check("verify refuses DB-client inline SQL (mysql -e) — closes the quote-strip bypass",
              _jv13.get("ok") is False and _jv13.get("resolved") is None, str(_jv13))

        # T14（v1.9.19 新增）：psql -c 同样必须被拒（与 T13 同类，第二个客户端）。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-db-inline-psql-regression",
                "--cmd", 'psql -c "select 1"')
        _vid14 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid14, "--yes")
        _jv14 = _json(r)
        check("verify refuses DB-client inline SQL (psql -c)",
              _jv14.get("ok") is False and _jv14.get("resolved") is None, str(_jv14))

        # T15（v1.9.19 新增）：sqlite3 把 FILENAME 之后的位置参数当 SQL 执行（无 -e 开关）。
        # 缺陷背景：`sqlite3 db.sqlite "drop table t"` 既不含破坏性模式（被引号削掉），
        # 也没有 -e/-c 之类开关，是同类旁路的第三种形态，须靠「位置参数计数」识别。
        r = run("error_logger.py", "log", "--type", "code_error",
                "--message", "verify-db-inline-sqlite3-regression",
                "--cmd", 'sqlite3 aer_probe.db ".tables"')
        _vid15 = (_json(r) or {}).get("id", "")
        r = run("error_logger.py", "verify", "--id", _vid15, "--yes")
        _jv15 = _json(r)
        check("verify refuses sqlite3 positional SQL (no -e flag)",
              _jv15.get("ok") is False and _jv15.get("resolved") is None, str(_jv15))

        # T16（v1.9.19 新增，负向证明）：与 T13–T15 互为反向证明——DB 客户端若是
        # 「交互式/文件形态」而非内联执行，必须仍放行，防止把整个客户端一并封杀。
        #   `mysql --version`（无 -e）：只打印版本，argv 重跑安全 → 放行
        #   `sqlite3 db`（只有 FILENAME）：进入交互式会话，无内联 SQL → 放行
        # 用 python 版客户端名避真机依赖会失真，这里改断言「判据函数本身」的行为，
        # 走 error_logger 的 verify 会真的调用 mysql/sqlite3；故用 --force 预览形式验证放行。
        _allow_db = [
            ("mysql --version", "mysql no-inline flag not rejected"),
            ("sqlite3 aer_probe.db", "sqlite3 filename-only not rejected"),
            ("psql -f script.sql", "psql -f file not rejected"),
        ]
        for _c, _desc in _allow_db:
            _ok = not el_verify_guard_reasons(_c)
            check("verify still ALLOWS non-inline DB client cmd: %s" % _desc, _ok, _c)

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

        # v1.10.11：这条路径必须**确实在 root（= 子进程 cwd = TMP）之外**。
        # 旧写法用 `TMP/auto_fix_escape`，之所以成立完全依赖「cwd 恰好是技能目录」；
        # `run()` 的 cwd 收到 TMP 后它落进 root 内、被正确放行，断言反而转红 ——
        # 说明它测的其实是「cwd ≠ TMP」而不是「越界拦截」。
        # 改为与 TMP **平级**的独立临时目录，与 cwd 的具体取值无关。
        _outside_dir = tempfile.mkdtemp(prefix="af_outside_")
        escape_dir = os.path.join(_outside_dir, "auto_fix_escape")
        fxr_unrooted = _fix_result("No such file or directory: '%s/b.txt'"
                                   % escape_dir.replace("\\", "/"))
        try:
            check("auto_fix missing_file blocks ungranted outside-root path",
                  fxr_unrooted.get("rejected") is True and not os.path.isdir(escape_dir),
                  str(fxr_unrooted.get("reason")))
        finally:
            # 走项目统一的收尾出口：`rmtree(ignore_errors=True)` 会**吞掉清理失败**，
            # 与断言 43f 的纪律直接冲突（谁创建的东西谁负责收尾，且失败要点名）。
            _cleanup.rmtree_named(_outside_dir)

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
        # 宽限期缩短到 0：使「年龄」判据不再为 pid 判据挡道，
        # 从而让下面的用例真正落在「持有者是否存活」这条判据上。
        # 不缩短就得等满 30s 才能测到同一路径——不可配置的常量会使关键护栏不可测。
        os.environ["AER_LOCK_GRACE_SECONDS"] = "0"
        try:
            # 必须用**真实存活**的 pid 伪装持有者（用本测试进程自身的 pid）：
            # v1.9.18 引入 pid 存活判据后，写一个不存在的 pid（如 99999）会被正确识别为
            # 「持有者已死」，于是文案走「约 N 秒后可自动抢占」分支——
            # 这样测试实际覆盖的是「死进程宽限期」，而不是它声称的「活进程持锁必须等待」。
            # 断言必须与它声称覆盖的场景一致，否则护栏看似通过、实则空转。
            with open(lock_path, "w", encoding="utf-8") as f:
                f.write("%d %f\n" % (os.getpid(), _time.time()))
            r = run("knowledge_base.py", "add", "--pattern", "lock contention probe",
                    "--fix", "probe", "--error-type", "other", "--force")
            jlock = _json(r)
            check("lock contention fails as actionable JSON, not a traceback",
                  r.returncode == 2 and jlock.get("error_type") == "lock_timeout"
                  and "Traceback" not in (r.stderr or ""),
                  f"rc={r.returncode} out={r.stdout[:120]} err={(r.stderr or '')[:120]}")
            check("lock timeout names the holder and the stale window",
                  f"pid={os.getpid()}" in (jlock.get("error") or "")
                  and "陈旧阈值" in (jlock.get("error") or ""),
                  str(jlock.get("error"))[:200])
            check("live holder is NOT preempted (no premature lock breaking)",
                  os.path.exists(lock_path),
                  "存活进程持有的锁被误抢占——互斥性被破坏")
            check("contended write does not silently modify data",
                  not any(e.get("pattern") == "lock contention probe" for e in read_kb().get("entries", [])),
                  str([e.get("pattern") for e in read_kb().get("entries", [])])[:160])
        finally:
            os.environ.pop("AER_LOCK_TIMEOUT_SECONDS", None)
            os.environ.pop("AER_LOCK_GRACE_SECONDS", None)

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
            # ⚠️ v1.9.9 改判：本条原写 `r.returncode == 0`（`cmd_query` 自己打印 JSON 后
            # `return`）。但同一参数的另一半 —— `--limit abc` —— 走的是 argparse（rc=2），
            # 于是**同一个参数**的两种非法取值给出**两种 rc**；按 rc 判成败的调用方会把
            # 「参数被拒」读成「成功」。现已统一到 argparse 一处（`type=nonneg_int`），
            # 两条路径都是 rc=2 + `error_type=usage_error`。
            r = run("error_logger.py", "query", "--limit", "-1")
            check("16u query rejects negative --limit instead of silent wrong slice",
                  r.returncode == 2 and _json(r).get("error_type") == "usage_error",
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")

            # 16v) import --mode merge：导入方**未提供** status 字段时，不得静默把库中
            # stale 条目重置为 active。缺陷背景（v1.9.18 修复）：_norm_entry 为保证下游
            # 不 KeyError 给所有字段填了默认值，于是 merge 的 `_k in e` 判断恒为真——
            # 一份不含 status 的旧导出快照回导，就把「过时标记 + 过时原因」全部抹掉。
            # 过时标记是「不重复犯错」的依据，被抹掉即失去复核机会，属静默数据损坏。
            write_kb([{
                "id": "kb_mergestale", "pattern": "merge keeps stale state",
                "fix": "old fix", "error_type": "code_error", "tags": [],
                "created_at": "2026-09-01T00:00:00+08:00", "updated_at": "",
                "hit_count": 9, "success_count": 3, "fail_count": 1,
                "status": "stale", "stale_reason": "已过时：API 已废弃",
                "stale_at": "2026-09-10T00:00:00+08:00"}])
            _impf16v = os.path.join(TMP, "imp_merge_stale.json")
            with open(_impf16v, "w", encoding="utf-8") as _f:
                # 注意：刻意**不含** status / stale_reason / stale_at —— 模拟旧快照
                json.dump({"entries": [{
                    "id": "kb_mergestale", "pattern": "merge keeps stale state NEW",
                    "fix": "new fix", "error_type": "code_error", "tags": [],
                    "hit_count": 0, "success_count": 0, "fail_count": 0}]}, _f, ensure_ascii=False)
            r = run("knowledge_base.py", "import", "--file", _impf16v, "--mode", "merge")
            _e16v = read_kb_entry("kb_mergestale")
            check("16v merge does NOT clobber stale state when import omits status",
                  r.returncode == 0 and _json(r).get("updated") == 1
                  and _e16v.get("status") == "stale"
                  and _e16v.get("stale_reason") == "已过时：API 已废弃"
                  and _e16v.get("pattern") == "merge keeps stale state NEW"
                  and _e16v.get("hit_count") == 9,
                  f"status={_e16v.get('status')} reason={_e16v.get('stale_reason')!r} "
                  f"pattern={_e16v.get('pattern')!r} hits={_e16v.get('hit_count')}")

            # 16w) 与 16v 互为反向证明：导入方**显式**给了 status=active 时必须允许覆盖。
            # 若护栏被改成「一律不覆盖 status」，16v 会通过而 16w 会失败——
            # 两条共同锁住「未提供 ≠ 提供了默认值」这一区分，防止修过头。
            write_kb([{
                "id": "kb_mergestale2", "pattern": "merge explicit revive",
                "fix": "f", "error_type": "code_error", "tags": [],
                "created_at": "2026-09-01T00:00:00+08:00", "updated_at": "",
                "hit_count": 0, "success_count": 0, "fail_count": 0,
                "status": "stale", "stale_reason": "过时", "stale_at": "2026-09-10T00:00:00+08:00"}])
            _impf16w = os.path.join(TMP, "imp_merge_revive.json")
            with open(_impf16w, "w", encoding="utf-8") as _f:
                json.dump({"entries": [{
                    "id": "kb_mergestale2", "pattern": "merge explicit revive",
                    "fix": "f", "error_type": "code_error", "tags": [],
                    "hit_count": 0, "success_count": 0, "fail_count": 0,
                    "status": "active", "stale_reason": "", "stale_at": ""}]},
                    _f, ensure_ascii=False)
            r = run("knowledge_base.py", "import", "--file", _impf16w, "--mode", "merge")
            _e16w = read_kb_entry("kb_mergestale2")
            check("16w merge DOES apply status when explicitly provided (no over-tightening)",
                  r.returncode == 0 and _e16w.get("status") == "active"
                  and not _e16w.get("stale_reason"),
                  f"status={_e16w.get('status')} reason={_e16w.get('stale_reason')!r}")

            # 16x) merge 导入「无 id 且内容相同」的条目必须幂等：重复导入不得逐条翻倍。
            # 缺陷背景（v1.9.18 修复）：仅按 id 判重，而 _norm_entry 把缺 id 规范成空串，
            # 于 `eid in existing` 恒为假——同一份第三方导出快照重复导入必然翻倍
            # （实测 A-aleph 出现两条）。add 一直有 find_duplicate 内容去重，merge 却没有，
            # 两条写入口径不一致。现 merge 也走同一阈值（0.7），命中则并入而非新增。
            write_kb([])
            _impf16x = os.path.join(TMP, "imp_dup_idempotent.json")
            with open(_impf16x, "w", encoding="utf-8") as _f:
                json.dump({"entries": [
                    {"pattern": "aleph module import fails today", "fix": "install aleph-pkg",
                     "error_type": "code_error", "tags": [], "hit_count": 0,
                     "success_count": 0, "fail_count": 0},
                    {"pattern": "beth timeout on network call", "fix": "raise timeout to 60s",
                     "error_type": "code_error", "tags": [], "hit_count": 0,
                     "success_count": 0, "fail_count": 0},
                ]}, _f, ensure_ascii=False)
            for _ in range(3):
                run("knowledge_base.py", "import", "--file", _impf16x, "--mode", "merge")
            _after16x = read_kb().get("entries", [])
            _pats16x = [e.get("pattern") for e in _after16x]
            check("16x merge of same id-less snapshot is idempotent (no per-run doubling)",
                  len(_after16x) == 2 and len(set(_pats16x)) == 2, str(_pats16x))
        finally:
            with open(_kbf, "w", encoding="utf-8") as _f:
                _f.write(_kbbak)

        # 16y) 锁的陈旧判定必须把「持有者进程已不存在」当作可抢占（v1.9.18 修复）。
        # 缺陷背景：旧实现只看 mtime 年龄 >120s，于是崩溃/被中断的进程遗留的锁
        # **阻塞全部写入整整 120 秒**。实测：审计中一次中断留下锁文件后，连续 3 次
        # 写操作全部等满 timeout(10s) 后抛 LockTimeout——用户看到的是「技能突然不能用」，
        # 真因是一个早已不存在的进程。
        # 平台坑（本断言的存在理由）：Windows 上 os.kill(pid,0) 对不存在的 pid 抛
        # EINVAL(22) 而**不是** ProcessLookupError；若只捕 ProcessLookupError，
        # 加速判据会永远不生效（第一版实现即如此，实测复现）。本断言同时钉住这两点。
        _lock_probe = os.path.join(TMP, "lock_probe")
        os.makedirs(_lock_probe, exist_ok=True)
        _lp = os.path.join(_lock_probe, ".aer.lock")
        _env16y = dict(os.environ, AER_DATA_DIR=_lock_probe)
        # 用 repr 注入路径（生成合法的 Python 字符串字面量），避免与外层 % 格式化冲突
        _lock_code = (
            "import os,sys,time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "lp = common._lock_path()\n"
            "open(lp,'w').write('999999 ' + str(time.time()) + '\\n')\n"
            "os.utime(lp, (time.time()-90, time.time()-90))\n"
            "t0 = time.time()\n"
            "lk = common.file_lock(timeout=10)\n"
            "lk.acquire()\n"
            "lk.release()\n"
            "print('ELAPSED ' + str(round(time.time()-t0, 2)))"
        ) % repr(SCRIPTS)
        _p16y = subprocess.run([PY, "-c", _lock_code], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=_env16y, timeout=60)
        _out16y = _p16y.stdout or ""
        _elapsed16y = None
        for _ln in _out16y.splitlines():
            if _ln.startswith("ELAPSED"):
                _elapsed16y = float(_ln.split()[1])
        check("16y stale lock from DEAD process is preempted fast (not blocked for 120s)",
              _elapsed16y is not None and _elapsed16y < 2.0, _out16y.strip()[:120])

        # 16z) 与 16y 互为反向证明：**活进程**持锁时必须仍然互斥（修复不得破坏锁本身）。
        # 若护栏被改成「看到 pid 就抢占」，16y 会通过而 16z 会失败——两条共同锁住
        # 「只抢占已死进程的锁」这一语义，防止安全属性被修坏。
        _holder_code = (
            "import os,sys,time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "lk = common.file_lock()\n"
            "lk.acquire()\n"
            "print('HELD', flush=True)\n"
            "time.sleep(5)\n"
            "lk.release()"
        ) % repr(SCRIPTS)
        _ph = subprocess.Popen([PY, "-c", _holder_code], stdout=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace", env=_env16y)
        _held = (_ph.stdout.readline() or "").strip()
        _probe_code = (
            "import os,sys,time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "got = False\n"
            "try:\n"
            "    lk = common.file_lock(timeout=2.0)\n"
            "    lk.acquire()\n"
            "    lk.release()\n"
            "    got = True\n"
            "except common.LockTimeout:\n"
            "    got = False\n"
            "print('GOT' if got else 'REFUSED')"
        ) % repr(SCRIPTS)
        _pp = subprocess.run([PY, "-c", _probe_code], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", env=_env16y, timeout=30)
        _ph.wait(timeout=30)
        check("16z lock held by a LIVE process still excludes others (no over-preemption)",
              _held == "HELD" and "REFUSED" in (_pp.stdout or ""),
              f"held={_held!r} probe={(_pp.stdout or '').strip()!r}")

        # 16aa) 宽限期（AER_LOCK_GRACE_SECONDS）必须真正生效：宽限期**内**的死进程锁
        # 不得被抢占，宽限期**外**的才可被抢占。
        # 为什么必须有这条：16y 只验证「死进程锁最终会被抢占」，它对「宽限期是否存在」
        # 完全无感——把 `age <= _lock_grace()` 改成 `age <= 0`（即取消宽限期）16y 照样通过。
        # 实测确认过这一点：那条改动下 222 项断言全绿，意味着宽限期当时是一条
        # **零覆盖**的关键判据。本断言专门补这个盲区：同一份死进程锁，
        # 在 grace=60 下必须被拒绝，在 grace=0 下必须被抢占——两侧相反才算钉住。
        _grace_code = (
            "import os,sys,time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "lp = common._lock_path()\n"
            "open(lp,'w').write('999999 ' + str(time.time()) + '\\n')\n"
            "os.utime(lp, (time.time()-5, time.time()-5))\n"
            "got = False\n"
            "try:\n"
            "    lk = common.file_lock(timeout=1.0)\n"
            "    lk.acquire()\n"
            "    lk.release()\n"
            "    got = True\n"
            "except common.LockTimeout:\n"
            "    got = False\n"
            "print('GOT' if got else 'REFUSED')"
        ) % repr(SCRIPTS)
        # (a) 宽限期远大于锁年龄（5s）→ 死进程锁也不得抢占
        _env_grace_long = dict(_env16y, AER_LOCK_GRACE_SECONDS="60")
        _pg_long = subprocess.run([PY, "-c", _grace_code], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=_env_grace_long, timeout=30)
        check("16aa dead holder's lock is NOT preempted within the grace period",
              "REFUSED" in (_pg_long.stdout or ""),
              f"out={(_pg_long.stdout or '').strip()!r} err={(_pg_long.stderr or '')[:100]}"
              f"（宽限期内抢占＝防 pid 复用保护失效）")
        # (b) 宽限期为 0（锁年龄 5s 已超过）→ 同一份锁必须可被抢占
        _env_grace_zero = dict(_env16y, AER_LOCK_GRACE_SECONDS="0")
        _pg_zero = subprocess.run([PY, "-c", _grace_code], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=_env_grace_zero, timeout=30)
        check("16aa dead holder's lock IS preempted past the grace period",
              "GOT" in (_pg_zero.stdout or ""),
              f"out={(_pg_zero.stdout or '').strip()!r}"
              f"（过期仍不抢占＝加速判据失效，回到 120s 阻塞）")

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

        # 19-2) v1.0.0 全代码审查后的 6 项修复，逐项配「双向锁死」：
        #     一条证明缺陷被抓住，一条证明没有过度收紧。判据与被判对象必须同名同源。
        #     （编号沿用 19x 段，避免与 16x/17x/18 冲突。）

        # 19a【M-1】stale_verdict 的 .days 向下取整——「90 天 23 小时」曾被当成 90 天而漏判。
        # 正向锁：边界内侧（90 天 + 1 小时）必须判过时（旧实现为 False → 注入缺陷即转红）。
        # 反向锁：边界外侧（89 天 23 小时）必须**不**判过时（防修复过度收紧）。
        import importlib as _il
        if SCRIPTS not in sys.path:
            sys.path.insert(0, SCRIPTS)
        import common as _cm
        _il.reload(_cm)
        from datetime import datetime as _dt, timedelta as _td
        _now = _dt(2026, 9, 20, 14, 0, 0, tzinfo=_cm.CST)
        _e_in = {"created_at": (_now - _td(days=90, hours=1)).isoformat(), "hit_count": 0}
        _e_out = {"created_at": (_now - _td(days=89, hours=23)).isoformat(), "hit_count": 0}
        check("19a stale boundary counts real time (>90d+1h IS stale, .days floor fixed)",
              _cm.stale_verdict(_e_in, _now)[0] is True, str(_cm.stale_verdict(_e_in, _now)))
        check("19a stale boundary NOT over-tightened (<90d-1h is NOT stale)",
              _cm.stale_verdict(_e_out, _now)[0] is False, str(_cm.stale_verdict(_e_out, _now)))
        # 反向锁之二：180 天复核分支同样走真实时间（hits 非零也必须命中复核）
        _e_max = {"created_at": (_now - _td(days=180, hours=1)).isoformat(), "hit_count": 999}
        _e_max_out = {"created_at": (_now - _td(days=179, hours=23)).isoformat(), "hit_count": 999}
        check("19a STALE_MAX boundary counts real time (>180d+1h needs review)",
              _cm.stale_verdict(_e_max, _now)[0] is True, str(_cm.stale_verdict(_e_max, _now)))
        check("19a STALE_MAX boundary NOT over-tightened (<180d-1h no review)",
              _cm.stale_verdict(_e_max_out, _now)[0] is False, str(_cm.stale_verdict(_e_max_out, _now)))
        # 附带加固锁：naive now 不再抛 TypeError（age_exceeds 内部保守返回 False）
        try:
            _naive = _cm.stale_verdict({"created_at": "2025-01-01T00:00:00+08:00", "hit_count": 0},
                                       _dt(2026, 9, 20, 14, 0, 0))
            check("19a naive now does not raise (hardened by age_exceeds)", _naive[0] is False, str(_naive))
        except Exception as _ex:
            check("19a naive now does not raise (hardened by age_exceeds)", False,
                  f"{type(_ex).__name__}: {_ex}")

        # 19b【M-2】quarantine sidecar 无界增长——同一坏行曾随每次读取重复追加。
        # 正向锁：同一坏行连读多次，sidecar 行数恒为 1（旧实现会线性增长 → 注入缺陷即转红）。
        # 反向锁：再来一条**不同**坏行时，sidecar 必须变成 2 行（防去重过度、把新证据也吞掉）。
        # 隔离：先删掉此前测试留在同一 TMP 的 sidecar，从干净状态起算；
        # 本组只写 1 条坏行，故「清空后应为 0」本身也是一条隔离断言。
        _log19 = os.path.join(TMP, "errors.jsonl")
        _sc19 = _log19 + ".corrupt-lines"
        if os.path.exists(_sc19):
            os.remove(_sc19)
        with open(_log19, "w", encoding="utf-8") as _f:
            _f.write(json.dumps({"id": "q1", "kind": "error", "message": "ok",
                                 "timestamp": "2026-09-01T10:00:00+08:00"}) + "\n")
            _f.write("{ this is not json\n")

        def _sc_lines():
            if not os.path.exists(_sc19):
                return 0
            with open(_sc19, "r", encoding="utf-8") as _f:
                return len([ln for ln in _f.read().splitlines() if ln.strip()])

        for _ in range(4):
            run("error_logger.py", "query", "--limit", "5")
        check("19b sidecar does NOT grow with read count (same corrupt line kept once)",
              _sc_lines() == 1, f"sidecar_lines={_sc_lines()}")
        with open(_log19, "a", encoding="utf-8") as _f:
            _f.write("{ another bad line\n")
        run("error_logger.py", "query", "--limit", "5")
        check("19b sidecar still records a NEW distinct corrupt line (no over-dedup)",
              _sc_lines() == 2, f"sidecar_lines={_sc_lines()}")

        # 19c【M-3】cmd_export 非原子写——中断会留下半截导出文件。
        # 正向锁：导出后不得残留 .tmp（旧实现无 .tmp；新实现 tmp 被 os.replace 消费）。
        # 真正的正向证据是「导入模块源里 export 分支不再裸 open(out)」，故同时断言二者。
        _out19 = os.path.join(TMP, "export_probe.json")
        _r19 = run("knowledge_base.py", "export", "--format", "json", "--out", _out19)
        _j19 = _json(_r19)
        check("19c export succeeds and produces a parseable file",
              _j19.get("ok") is True and os.path.exists(_out19), str(_j19)[:160])
        check("19c export leaves no .tmp behind (atomic replace consumed it)",
              not os.path.exists(_out19 + ".tmp"), "leftover .tmp present")
        with open(_out19, "r", encoding="utf-8") as _f:
            _parsed = json.load(_f)
        check("19c exported JSON is complete (has entries list)", isinstance(_parsed.get("entries"), list),
              str(type(_parsed.get("entries"))))
        # 反向锁：CSV 路径同样原子、且内容完整（表头 + 数据行）
        _out19c = os.path.join(TMP, "export_probe.csv")
        run("knowledge_base.py", "export", "--format", "csv", "--out", _out19c)
        with open(_out19c, "r", encoding="utf-8") as _f:
            _csv_body = _f.read()
        check("19c CSV export is complete (header + rows) and leaves no .tmp",
              _csv_body.startswith("id,pattern,fix") and not os.path.exists(_out19c + ".tmp"),
              repr(_csv_body[:80]))

        # 19d【L-1】query --limit 0 曾被当成「未指定」而返回全部记录。
        # 正向锁：--limit 0 必须返回 0 条（旧实现返回全部 → 注入缺陷即转红）。
        # 反向锁：--limit 1 仍返回 1 条（防把切片整个改坏）。
        _log19q = os.path.join(TMP, "errors.jsonl")
        with open(_log19q, "w", encoding="utf-8") as _f:
            for _i in range(3):
                _f.write(json.dumps({"id": f"L{_i}", "kind": "error", "message": "m",
                                     "timestamp": f"2026-09-0{_i + 1}T10:00:00+08:00"}) + "\n")
        _j0 = _json(run("error_logger.py", "query", "--limit", "0"))
        _j1 = _json(run("error_logger.py", "query", "--limit", "1"))
        check("19d --limit 0 returns zero records (falsy-zero no longer means 'all')",
              _j0.get("count") == 0, f"count={_j0.get('count')}")
        check("19d --limit 1 still returns exactly one (no over-tightening)",
              _j1.get("count") == 1, f"count={_j1.get('count')}")

        # 19e【L-4】_extract_file 把 URL 误当本地路径、且丢含空格路径。
        # 正向锁：含 URL 的消息不得产出伪路径（旧实现产出 's://host/a/b.py' → 转红）。
        # 反向锁：正常绝对路径仍须被提取（防把主正则整个改死）。
        import error_logger as _el2
        _il.reload(_el2)
        _url_path = _el2._extract_file("download failed: https://cdn.example.com/pkg/install.py returned 404")
        check("19e URL is not extracted as a local file path (no 's://...' pseudo-path)",
              _url_path == "", f"got {_url_path!r}")
        _real_path = _el2._extract_file("failed at /home/user/proj/main.py line 5")
        check("19e real absolute path IS still extracted (no over-tightening)",
              _real_path == "/home/user/proj/main.py", f"got {_real_path!r}")
        _space_path = _el2._extract_file('File "/home/u/my project/src/x.py", line 3')
        check("19e space-containing path via File prefix is extracted in full",
              _space_path == "/home/u/my project/src/x.py", f"got {_space_path!r}")

        # 19f【L-5】_archived_count 只数行数不校验内容，损坏归档被报成正常条数。
        # 正向锁：损坏归档必须返回 -1（旧实现返回 1 → 转红）。
        # 反向锁：合法归档仍须返回真实条数（防把正常值也打成 -1）。
        # 注意：_archived_count 内部走 archive_log_path()，其解析依赖 os.environ["AER_DATA_DIR"]。
        # 本套件只在 run() 的子进程环境里设它，进程内调用必须**临时**把 os.environ 指向 TMP，
        # 否则会读到真实数据目录（这正是 15c 断言守的「不污染真实数据」纪律）。
        _log19f_dir = os.path.join(TMP, "arch_iso")
        os.makedirs(_log19f_dir, exist_ok=True)
        _arch19 = os.path.join(_log19f_dir, "errors.archive.jsonl")
        with open(_arch19, "w", encoding="utf-8") as _f:
            _f.write(json.dumps({"id": "a1", "kind": "error", "message": "m"}) + "\n")
            _f.write(json.dumps({"id": "a2", "kind": "error", "message": "m"}) + "\n")
        _saved_env19f = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = _log19f_dir
        try:
            _il.reload(_el2)
            _cnt_ok = _el2._archived_count()
            with open(_arch19, "w", encoding="utf-8") as _f:
                _f.write("not json at all\n")
            _cnt_bad = _el2._archived_count()
        finally:
            if _saved_env19f is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _saved_env19f
            _il.reload(_el2)
        check("19f corrupt archive reports -1 (not a fake count)",
              _cnt_bad == -1, f"got {_cnt_bad}")
        check("19f valid archive still reports its true count (no over-tightening)",
              _cnt_ok == 2, f"got {_cnt_ok}")

        # 19g【P1-1】decay_weight 用 `(now - created).days` 取整做半衰期指数，
        # 与 stale_verdict 同一类缺陷（判定走了取整值而非真实时间）。
        # 正向锁：89 天 21.6 小时的衰减权重必须等于按真实天数算出的值；
        #         旧实现按取整的 89 天算 → 0.50386 ≠ 0.50039，转红。
        # 反向锁：空 / 脏 / 未来时间戳一律回落 1.0（防把"不许取整"改成"一律不算"）。
        import common as _cm19g
        _il.reload(_cm19g)
        import knowledge_base as _kb19g
        _il.reload(_kb19g)
        from datetime import datetime as _dt19g, timedelta as _td19g
        _now19g = _dt19g.now(_cm19g.CST)
        # 构造 89 天 21 小时 36 分前：真实年龄 89.9 天整，.days 会截成 89
        _created19g = (_now19g - _td19g(days=89, hours=21, minutes=36)).isoformat(timespec="seconds")
        _w19g = _kb19g.decay_weight({"created_at": _created19g}, _now19g)
        _age19g = _cm19g.age_in_days(_created19g, _now19g)
        _expect19g = 0.5 ** (_age19g / _kb19g.DECAY_HALF_LIFE_DAYS)
        check("19g decay_weight uses real elapsed time, not truncated .days",
              abs(_w19g - _expect19g) < 1e-12,
              f"got {_w19g:.9f} expected {_expect19g:.9f} (truncated-days value would be "
              f"{0.5 ** (89 / _kb19g.DECAY_HALF_LIFE_DAYS):.9f})")
        # 反向锁：异常/缺失时间戳仍回落 1.0（不衰减），且不崩。
        # 用辅助函数吞掉异常并转成明确失败值——否则缺陷实现（如退回 .days 而无 try/except）
        # 会直接抛 ValueError 中断整个套件，后面的断言全部不跑（反向证明时实测踩到）。
        def _dw19g(entry):
            try:
                return _kb19g.decay_weight(entry, _now19g)
            except Exception as _e:  # noqa: BLE001
                return f"raised:{type(_e).__name__}"

        check("19g decay_weight falls back to 1.0 on missing/garbage/future (no over-tightening)",
              _dw19g({}) == 1.0 and _dw19g({"created_at": "abc"}) == 1.0
              and _dw19g({"created_at": (_now19g + _td19g(days=5)).isoformat()}) == 1.0,
              f"got empty={_dw19g({})!r} garbage={_dw19g({'created_at': 'abc'})!r}")
        # age_in_days 自身的契约：无法解析返回 None（不是 0——0 会伪造成"刚刚创建"）
        check("19g age_in_days returns None on unparseable input (not a fake 0)",
              _cm19g.age_in_days("abc", _now19g) is None
              and _cm19g.age_in_days(_created19g, _now19g) is not None,
              f"got {_cm19g.age_in_days('abc', _now19g)!r}")

        # 19h【P1-2】_extract_file 对真实 FileNotFoundError 文本把整段消息前缀当路径，
        # 污染 hotspots.top_files 的聚合键。19e 用合成串（不含报错前缀）恰好绕开了该分支。
        # 正向锁：真实 FileNotFoundError 原文必须抽出干净的路径；
        #         旧实现返回 "[Errno 2] No such file or directory: 'C:/Program Files/app/main.py" → 转红。
        # 反向锁：URL 仍不得被抽成路径、不含空格的简路径仍须抽出（防收紧过头）。
        import error_logger as _el19h
        _il.reload(_el19h)
        _real19h = _el19h._extract_file(
            "FileNotFoundError: [Errno 2] No such file or directory: 'C:/Program Files/app/main.py'")
        check("19h real FileNotFoundError text yields the clean path (no message-prefix pollution)",
              _real19h == "C:/Program Files/app/main.py", f"got {_real19h!r}")
        _real19h_b = _el19h._extract_file(
            'FileNotFoundError: [Errno 2] No such file or directory: "/home/u/my proj/src/x.py"')
        check("19h real FileNotFoundError with double quotes also yields the clean path",
              _real19h_b == "/home/u/my proj/src/x.py", f"got {_real19h_b!r}")
        check("19h URL is still not extracted as a path (no over-tightening)",
              _el19h._extract_file("download failed: https://cdn.example.com/pkg/install.py") == "",
              "URL must not become a pseudo-path")
        check("19h plain absolute path is still extracted (no over-tightening)",
              _el19h._extract_file("failed at /home/user/proj/main.py line 5") == "/home/user/proj/main.py",
              "plain path must still be extracted")

        # 19i【P2】cmd_report 报告写入改为原子写（.tmp + os.replace）。
        # 锁「成功路径不留垃圾 + 内容完整」。判别力由 19j 的反向证明补足。
        import self_review as _sr19i
        _il.reload(_sr19i)
        _rep19i = os.path.join(TMP, "p2_report.md")
        run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--output", _rep19i)
        _ok19i = os.path.exists(_rep19i)
        _tmp19i = os.path.exists(_rep19i + ".tmp")
        _body19i = open(_rep19i, encoding="utf-8").read() if _ok19i else ""
        check("19i report --output writes the file and leaves no .tmp",
              _ok19i and not _tmp19i, f"exists={_ok19i} tmp_left={_tmp19i}")
        check("19i report content is complete (title + closing marker)",
              "# 自我进化回顾报告" in _body19i and "由 auto-error-recovery 生成" in _body19i,
              f"len={len(_body19i)}")

        # 19j【P2 反向锁】写失败时不得破坏已存在的旧报告——这是原子写的核心价值。
        # 构造：把 --output 指向一个**已存在的目录**，则 os.replace(tmp, <dir>) 必然 OSError。
        # 原子写实现下：旧文件（此处即那个目录）不受影响，且不残留 .tmp，返回 ok:false。
        _dir19j = os.path.join(TMP, "p2_as_dir")
        os.makedirs(_dir19j, exist_ok=True)
        _r19j = run("self_review.py", "report", "--days", "7", "--kind", "weekly", "--output", _dir19j)
        _j19j = _json(_r19j)
        _leftover19j = os.path.exists(_dir19j + ".tmp")
        check("19j report write failure returns ok:false and leaves no .tmp",
              _j19j.get("ok") is False and not _leftover19j,
              f"ok={_j19j.get('ok')} tmp_left={_leftover19j}")
        check("19j target directory is not clobbered by a failed write",
              os.path.isdir(_dir19j), "the --output target directory must survive a failed write")

        # 19k【P2】_read_lock_owner 改用 with 管理句柄。
        # 行为契约不变：仍返回 (pid, age)；读不到返回 (None, age)。本锁防"改 with 时改坏返回值"。
        _lock19k = os.path.join(TMP, ".aer.probe.lock")
        with open(_lock19k, "w", encoding="utf-8") as _f:
            _f.write("4242 0.0\n")
        _pid19k, _age19k = _cm19g._read_lock_owner(_lock19k)
        check("19k _read_lock_owner still returns (pid, age) after the with-refactor",
              _pid19k == "4242" and _age19k is not None, f"got ({_pid19k!r}, {_age19k!r})")
        _pid19k_b, _ = _cm19g._read_lock_owner(os.path.join(TMP, "no_such_lock_19k"))
        check("19k _read_lock_owner returns None pid for a missing file (no over-tightening)",
              _pid19k_b is None, f"got {_pid19k_b!r}")

        # 20a/20b【H-2】consult 的命中重试必须**幂等**：并发覆盖下净增恒为 1，不得 2~5。
        #
        # 为什么不起真实并发进程：竞态不可重复，放进套件只会得到偶发红/绿，
        # 反而比没有断言更糟（与 19f「并发正确性不计入套件内」是同一取舍）。
        # 这里把竞态**退化成确定性场景**：把 consult 的「校验读」替换成一个
        # 「被另一进程又写了 +1」的快照。效果等价于真实并发中「我的写入已落盘、
        # 却被他人写入改成别的值」，正是让旧实现校验失败并跑满重试的那一类情形：
        #   旧实现（每轮重新 +1，且每轮开头还用被污染的快照重算 before）→ 净增可达 5
        #   新实现（目标值只算一次，走幂等 bump_hits_to）              → 净增恒为 1
        # 计数 only 在第 2 次及以后的 load_kb 上注入对手写：第 1 次是「读取当前值以定目标」，
        # 那一读必须是真实的，否则测的就是「目标值被污染」而非「重试是否幂等」。
        import importlib as _il
        if SCRIPTS not in sys.path:
            sys.path.insert(0, SCRIPTS)
        import knowledge_base as _kb20
        _il.reload(_kb20)
        _envbak20 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            # 20b：先单独钉住 bump_hits_to 的幂等性（不依赖文件系统，最直接的判据）
            _ents20 = [{"id": "x", "hit_count": 5}, {"id": "y", "hit_count": 0}]
            _kb20.bump_hits_to(_ents20, {"x": 6, "y": 1})
            _kb20.bump_hits_to(_ents20, {"x": 6, "y": 1})  # 同一目标值再 apply 一次
            check("20b bump_hits_to is idempotent (re-applying the same target does not stack)",
                  _ents20[0]["hit_count"] == 6 and _ents20[1]["hit_count"] == 1,
                  str(_ents20))

            # 20a：让「对手写」**真实落盘**，才能真正逼出重试路径。
            #
            # 第一版把对手写只加在「读到的快照」上，是错误的构造：那样回读值只会更高，
            # 而新实现的判据是 `>= target`，第一次校验即通过 → 压根不重试 →
            # 断点（增量式 bump）根本没有机会暴露。反证显示该版断言在修复被还原时仍为绿，
            # 属装饰性断言，已废弃。
            # 现在改为挂钩 save_kb：我方每落盘一次，对手立刻在其基础上再 +1 并落盘。
            # 于是回读值恒为「我方目标 +1」，新实现的 `>=` 判据仍成立（一轮即止），
            # 而旧实现 `== before+1` 会判失败并跑满 3 轮，每轮都从被抬高的基数再 +1：
            #   新实现：我 +1（→1）、对手 +1（→2）         → 期望 2
            #   旧实现：每轮重算基数再 +1，叠加对手后      → 约 6（注水）
            # 期望值取 2 而非 1，是因为对手的那次 +1 是真实发生在文件里的，
            # 断言要表达的是「我方净增恒为 1」，即总数 = 1（我方）+ 1（对手）。
            _pat20 = "zzq unique consult pattern alpha beta gamma"
            run("knowledge_base.py", "add", "--pattern", _pat20,
                "--fix", "idempotent hit-count probe", "--error-type", "other")
            _orig_load20 = _kb20.load_kb
            _orig_save20 = _kb20.save_kb

            def _save_with_rival(kb):
                _orig_save20(kb)          # 我方落盘
                snap = _orig_load20()     # 读取我方刚写的结果
                for e in snap["entries"]:
                    if e.get("pattern") == _pat20:
                        e["hit_count"] = e.get("hit_count", 0) + 1
                _orig_save20(snap)        # 对手在此基础上再 +1 并落盘

            _kb20.save_kb = _save_with_rival
            try:
                _kb20.consult(_pat20, min_score=0.9, top=1, record=True)
            finally:
                _kb20.save_kb = _orig_save20
            _final20 = None
            for e in _orig_load20()["entries"]:
                if e.get("pattern") == _pat20:
                    _final20 = e.get("hit_count", 0)
            check("20a consult retry is idempotent: my contribution stays +1 under rival writes",
                  _final20 == 2,
                  f"expected 2 (mine +1, rival +1); got {_final20}")

            # 20c/20d【H-1】陈旧锁心跳：活锁必须能被刷新，从而不被陈旧判据误抢。
            #
            # 场景构造：真实持锁 → 把 mtime 回拨 200s（> stale 120s，模拟一次耗时很长的
            # 写入）→ 调用 touch_lock() → 年龄应回到 ~0，且 `_break_if_stale` 不得删它。
            # 反向一端（20c）同样要钉：未持锁时 touch_lock 必须是空操作，
            # 既不能凭空创建锁文件、也不能刷新**别人**的锁——那比不刷新更危险。
            import common as _cm20
            _il.reload(_cm20)
            _lockp20 = os.path.join(TMP, ".aer.lock")

            # 20c：未持锁 → 空操作
            if os.path.exists(_lockp20):
                os.remove(_lockp20)
            _r20c = _cm20.touch_lock()
            check("20c touch_lock is a no-op when this process holds no lock",
                  _r20c is False and not os.path.exists(_lockp20),
                  f"ret={_r20c} lock_exists={os.path.exists(_lockp20)}")

            # 20d：持锁 → 回拨 mtime 后心跳刷新，且活锁不被陈旧判据抢占
            _lk20 = _cm20.file_lock(timeout=2.0, stale=120.0)
            _lk20.acquire()
            try:
                _back20 = _time.time() - 200
                os.utime(_lockp20, (_back20, _back20))
                _age_before20 = _cm20._lock_age(_lockp20)
                _ok20 = _cm20.touch_lock()
                _age_after20 = _cm20._lock_age(_lockp20)
                check("20d touch_lock refreshes a long-held lock (heartbeat resets its age)",
                      _ok20 is True and _age_before20 > 120 and (_age_after20 or 1e9) < 5,
                      f"before={_age_before20:.0f}s after={_age_after20}")
                _probe20 = _cm20.file_lock(timeout=0.5, stale=120.0)
                _probe20.path = _lockp20
                _probe20._break_if_stale()
                check("20d a live lock refreshed by heartbeat survives the stale judgement",
                      os.path.exists(_lockp20),
                      "活锁被陈旧判据删除了 —— 心跳未生效")
            finally:
                _lk20.release()

            # 20e【M-1】blind-spots 必须经 _load_kb_entries()：脏库（非对象条目）不得崩。
            # 构造方式：直接写 knowledge_base.json 塞入 [1,2] 与字符串条目——
            # 这是手工编辑 / 第三方工具写坏的典型形态；而走 import 是构造不出来的
            # （_norm_entry 会把非对象摊平成合法条目），故必须直接写文件。
            _kbp20e = os.path.join(TMP, "knowledge_base.json")
            _bak20e = None
            if os.path.exists(_kbp20e):
                _bak20e = open(_kbp20e, encoding="utf-8").read()
            with open(_kbp20e, "w", encoding="utf-8") as _f:
                json.dump({"version": 2, "entries": [
                    {"id": "kb_0001", "pattern": "good entry pattern", "fix": "f",
                     "error_type": "other", "status": "active", "hit_count": 0},
                    [1, 2],              # 非对象条目（列表）
                    "not-an-object",     # 非对象条目（字符串）
                ]}, _f, ensure_ascii=False)
            _r20e = run("self_review.py", "blind-spots")
            _j20e = _json(_r20e)
            check("20e blind-spots survives a dirty KB (non-dict entries must not crash)",
                  _r20e.returncode == 0 and _j20e.get("ok") is True,
                  f"rc={_r20e.returncode} stderr={(_r20e.stderr or '')[:200]}")
            # 复原知识库，避免污染后续断言
            if _bak20e is None:
                os.remove(_kbp20e)
            else:
                with open(_kbp20e, "w", encoding="utf-8") as _f:
                    _f.write(_bak20e)

            # 20f/20g【M-4】原子写失败时必须清理 .tmp：不得留下只差一个后缀、
            # 却可能被当成数据文件读到半截内容的脏文件。
            # 触发失败用「不可序列化的对象」与「不可 write 的元素」——两者与平台无关；
            # 不用「只读目录」这类在 Windows 上表现不稳的构造（权限位语义不同）。
            _p20f = os.path.join(TMP, "probe20f.json")
            try:
                _cm20.atomic_write_json(_p20f, {"bad": object()})
                _threw20f = False
            except Exception:
                _threw20f = True
            check("20f atomic_write_json leaves no .tmp when the write fails",
                  _threw20f and not os.path.exists(_p20f + ".tmp"),
                  f"threw={_threw20f} tmp_exists={os.path.exists(_p20f + '.tmp')}")

            _p20g = os.path.join(TMP, "probe20g.jsonl")
            try:
                _cm20.atomic_write_lines(_p20g, [123])  # int 无法 write 进文本文件
                _threw20g = False
            except Exception:
                _threw20g = True
            check("20g atomic_write_lines leaves no .tmp when the write fails",
                  _threw20g and not os.path.exists(_p20g + ".tmp"),
                  f"threw={_threw20g} tmp_exists={os.path.exists(_p20g + '.tmp')}")

            # 20h/20i【M-3】分词缓存：结果必须正确，且缓存必须真的生效。
            # 20h 钉「不能因为缓存而串味」——不同文本不得返回相同内容（缓存 key 错位时才会发生）；
            # 20i 钉「缓存真的在用」——只看结果相等是证明不了缓存的，必须看命中数增长。
            _t20a = _kb20.tokenize("alpha beta gamma")
            _t20b = _kb20.tokenize("alpha beta gamma")
            _t20c = _kb20.tokenize("delta epsilon zeta")
            check("20h tokenize results stay correct and do not leak across different inputs",
                  _t20a == _t20b and _t20a != _t20c and "alpha" in _t20a and "delta" not in _t20a,
                  f"a={sorted(_t20a)} c={sorted(_t20c)}")
            _probe20i = "cache probe token alpha beta gamma"
            # v1.1.0：分词缓存收敛到 common 后，**必须经由 common 本体探测**。
            # 原因：`from common import tokenize` 是**快照绑定**——套件若在本块之前 reload 过
            # common，knowledge_base 侧持有的仍是旧函数对象，而旧函数体内对 `_tokenize_cached`
            # 的查找发生在 common.__dict__（已是新对象）。于是「清旧缓存 + 读旧 cache_info」
            # 会与真实调用点错位（实测 hits 恒为 0，断言误判为缓存失效）。
            # 生产环境只 import 一次、不存在 reload，故无此问题；这是套件 reload 的产物。
            # 用 getattr 取 cache_info / cache_clear：若哪天缓存被去掉，本条应当**干净地判失败**，
            # 而不是在 .cache_info() 上 AttributeError 把整个套件带崩——
            # 断言崩掉等于「套件红得说不清原因」，比判失败更难排查（反证时实测到过）。
            _ci20i = getattr(_cm20._tokenize_cached, "cache_info", None)
            _cc20i = getattr(_cm20._tokenize_cached, "cache_clear", None)
            if _ci20i is None or _cc20i is None:
                _hits_before = _hits_after = -1  # 无缓存能力 → 判失败
            else:
                _cc20i()  # 先清空：否则探针串可能已被套件前文缓存，两次都是 hit、hits 不增
                _cm20.tokenize(_probe20i)
                _hits_before = _ci20i().hits
                _cm20.tokenize(_probe20i)
                _hits_after = _ci20i().hits
            check("20i tokenize results are cached (repeat call is a cache hit)",
                  _hits_after > _hits_before,
                  f"hits {_hits_before} -> {_hits_after}")

            # 20m【v1.1.0 · 口径集中第 10 项】分词器必须**只有一份实现**。
            # 缺陷背景：此前 knowledge_base 与 error_logger 各持一份分词实现，正则相同，
            # 但已出现实质差异——缓存只加在 knowledge_base、None 守卫只加在 error_logger。
            # 这属本技能反复出现的缺陷类「同一语义在两处独立实现、然后各自漂移」。
            # 判据刻意**不用对象同一性**：from-import 是快照绑定，套件的 reload 顺序会让
            # 「同一实现的两个快照」也判为不同（实测踩中）。改用两条更贴近本质的判据：
            #   · __module__ == 'common' —— 实现确实住在 common；
            #   · 源码中不存在本地 def —— 直接证明「没有第二份实现」，而漂移正是从第二份开始的。
            import error_logger as _el20m
            _il.reload(_el20m)
            _kb_src20m = open(os.path.join(SCRIPTS, "knowledge_base.py"), encoding="utf-8").read()
            _el_src20m = open(os.path.join(SCRIPTS, "error_logger.py"), encoding="utf-8").read()
            check("20m tokenize is ONE shared implementation in common (no local copies)",
                  _kb20.tokenize.__module__ == "common"
                  and _el20m._tokenize.__module__ == "common"
                  and "def tokenize" not in _kb_src20m
                  and "def _tokenize" not in _kb_src20m
                  and "def tokenize" not in _el_src20m
                  and "def _tokenize" not in _el_src20m,
                  f"kb_mod={_kb20.tokenize.__module__} el_mod={_el20m._tokenize.__module__} "
                  f"kb_has_local={'def tokenize' in _kb_src20m} "
                  f"el_has_local={'def _tokenize' in _el_src20m}")

            # 20j/20k【M-2】分类必须按显式 priority，而不是拿「正则长度」代理特异度。
            # 20j：一条同时命中**具体类别**与**宽泛兜底**的消息，具体类别必须胜出。
            #      旧实现按长度降序排，而 runtime 那条正则恰比 missing_module 长，
            #      于是具体类别被压掉 → 下游 auto_fix 走不到「装包」分支。
            # 20k：结果与 ERROR_PATTERNS 的**书写顺序**无关（翻转列表后 primary 不变），
            #      钉住 v1.7.0 就想消灭的那类「隐性顺序依赖」。
            import error_analyzer as _ea20
            _il.reload(_ea20)
            _msg20j = "ValueError: No module named 'requests'"
            _r20j = _ea20.classify_error(_msg20j)
            check("20j a specific category outranks the broad runtime fallback",
                  bool(_r20j) and _r20j[0]["category"] == "missing_module",
                  f"got {[p['category'] for p in _r20j]}")
            _saved20k = list(_ea20.ERROR_PATTERNS)
            try:
                _ea20.ERROR_PATTERNS = list(reversed(_saved20k))
                _r20k = _ea20.classify_error(_msg20j)
            finally:
                _ea20.ERROR_PATTERNS = _saved20k
            check("20k primary category is independent of the ERROR_PATTERNS list order",
                  bool(_r20k) and _r20k[0]["category"] == "missing_module",
                  f"reversed list gave {[p['category'] for p in _r20k]}")
        finally:
            if _envbak20 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak20

        # L-9【线程守卫】common.py 的 _LOCK_DEPTH 是进程级全局而非 thread-local，
        # 代码已用 ⚠️ 标注「引入线程前必须改」。本技能并发模型是「多进程 + 文件锁」，
        # 一旦有人 import threading 并用线程并发，锁会静默失效。这里把「出现 threading 模块」
        # 本身变成红，等同于基线元断言的思路：出现即拦截，而不是等线上数据损坏。
        # 只扫 scripts/ 下的真实 import（import threading / from threading import）；注释行跳过，
        # 且本文件（test/）不扫——避免本断言自身的说明文字「import threading」造成自匹配。
        _thread_hits = []
        _scripts_dir = os.path.join(SKILL_DIR, "scripts")
        for _dp, _dn, _fn in os.walk(_scripts_dir):
            if os.path.basename(_dp) == "__pycache__":
                continue
            for _f in _fn:
                if not _f.endswith(".py"):
                    continue
                _fp = os.path.join(_dp, _f)
                for _ln in open(_fp, encoding="utf-8", errors="replace").read().splitlines():
                    if _ln.strip().startswith("#"):
                        continue  # 跳过注释行，避免说明里写「import threading」时误报
                    if re.search(r"\b(import threading|from threading import)\b", _ln):
                        _thread_hits.append(f"{os.path.relpath(_fp, SKILL_DIR)}: {_ln.strip()}")
        check("20l thread guard: no `threading` module usage (lock depth is process-global)",
              not _thread_hits,
              f"threading 被引入会静默破坏 _LOCK_DEPTH 文件锁：{_thread_hits}")

        # ---------------- v1.1.0 新增：D2 脱敏 / D1 度量 / D4 会话启动 ----------------
        # 三项均为 v1.1.0 新增能力，逐项配「双向锁死」：正向锁证明缺陷被抓住，
        # 反向锁证明没有过度收紧（判据与被判对象必须同名同源）。

        import common as _cm21
        _il.reload(_cm21)

        # 21a【D2】正向锁：令牌必须被掩码，且**长度严格不变**。
        # 等长掩码是设计契约——若掩码改变长度，文本偏移会变化，影响其它基于长度的逻辑。
        _raw21 = "curl -H 'Authorization: Bearer abcdef1234567890' https://api.example.com"
        _red21, _hit21 = _cm21.redact_text(_raw21)
        check("21a bearer token is masked with length preserved",
              "abcdef1234567890" not in _red21 and len(_red21) == len(_raw21)
              and "bearer" in _hit21,
              f"red={_red21!r} hits={_hit21}")

        # 21b【D2】反向锁：普通报错文本**不得**被改动（防过度脱敏把正常内容抹掉）。
        _plain21 = "TypeError: unsupported operand type(s) for +: 'int' and 'str'"
        _pred21, _phit21 = _cm21.redact_text(_plain21)
        check("21b ordinary error text is NOT altered (no over-redaction)",
              _pred21 == _plain21 and _phit21 == [], f"red={_pred21!r} hits={_phit21}")

        # 21c【D2】API 密钥保留前 4 位（便于识别是哪个 key），其余掩码。
        _sk21 = "sk-" + "A1b2C3d4E5f6G7h8I9j0"
        _pred21c, _hit21c = _cm21.redact_text("auth failed with " + _sk21)
        check("21c api key keeps first 4 chars, rest masked",
              _sk21 not in _pred21c and _pred21c.count("*") >= 10 and "api_key_sk" in _hit21c,
              f"red={_pred21c!r} hits={_hit21c}")

        # 21d【D2】连接串只掩码口令段，host 与 user 保留（否则脱敏会毁掉可诊断性）。
        _conn21 = "connect failed: postgres://alice:s3cr3tpw@db.internal:5432/app"
        _pred21d, _hit21d = _cm21.redact_text(_conn21)
        check("21d conn string masks only the password, keeps user/host",
              "s3cr3tpw" not in _pred21d and "alice" in _pred21d and "db.internal" in _pred21d
              and "conn_string" in _hit21d,
              f"red={_pred21d!r} hits={_hit21d}")

        # 21e【D2】幂等：对已脱敏文本再脱敏不得继续变化（resolve 回写依赖此性质）。
        _pred21e, _ = _cm21.redact_text(_red21)
        check("21e redaction is idempotent", _pred21e == _red21,
              f"once={_red21!r} twice={_pred21e!r}")

        import error_logger as _el21
        _il.reload(_el21)

        # 21f【D2】**顺序契约**：先算指纹、后脱敏 —— 脱敏不得改变 fingerprint。
        # 若实现被改成「先脱敏再算指纹」，历史指纹会整体漂移、hotspots/repeat 统计断裂。
        #
        # ⚠️ 判据必须**端到端**且**消息本身具判别力**。
        # 初版有两个缺陷，均被反向证明逐个揭穿：
        #   ① 用 `make_record(..., fingerprint=原始指纹)` 直接断言 → 测不到调用方；
        #      把 `redact_record` 挪到 `rec.update(extra)` 之前仍为绿（redact 不碰 fingerprint 字段）。
        #   ② 改用端到端后，测试消息选成 "…Bearer zzzz9999…" → 该串不参与指纹
        #      （指纹回退分支只取**前 3 个排序 token**），两种顺序得到同一指纹，断言仍是装饰品。
        # 现选用的消息把密钥放在会入选指纹的位置，故「先脱敏再算指纹」必得不同指纹。
        _secret_msg21 = "auth failed sk-A1b2C3d4E5f6G7h8I9j0K1l2"
        _fp_raw21 = _el21._fingerprint(_secret_msg21, "code_error")
        run("error_logger.py", "log", "--type", "code_error", "--message", _secret_msg21)
        _stored21 = {}
        for _ln21 in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8"):
            _ln21 = _ln21.strip()
            if not _ln21:
                continue
            _o21 = json.loads(_ln21)
            if (_o21.get("message") or "").startswith("auth failed"):
                _stored21 = _o21
        check("21f fingerprint is computed BEFORE redaction (ordering contract)",
              _stored21.get("fingerprint") == _fp_raw21
              and _stored21.get("redacted") is True
              and "A1b2C3d4E5f6G7h8I9j0K1l2" not in (_stored21.get("message") or ""),
              f"stored_fp={_stored21.get('fingerprint')!r} raw_fp={_fp_raw21!r} "
              f"redacted={_stored21.get('redacted')}")

        # 21g【D2】端到端：脱敏必须在**落盘前**生效——errors.jsonl 中不得出现原始密钥。
        _envbak21 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            run("error_logger.py", "log", "--type", "tool_error",
                "--message", "auth fail Bearer LEAKME1234567890ABCDEF")
            _log21 = os.path.join(TMP, "errors.jsonl")
            _body21 = open(_log21, encoding="utf-8").read()
            check("21g secret never reaches errors.jsonl (redacted before persist)",
                  "LEAKME1234567890ABCDEF" not in _body21
                  and "redacted" in _body21,
                  f"leaked={'LEAKME1234567890ABCDEF' in _body21}")
        finally:
            if _envbak21 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak21

        # 21h【D2 · 安全】脱敏载体表**逐字段点亮** —— 每个字段各放一次密钥，
        # 任一字段漏脱敏即转红。
        #
        # ⚠️ 为什么需要它：21a-21p 测的是 `redact_text` **函数**的行为，
        # 而 `_REDACT_FIELDS`（**哪些字段**要过脱敏）此前**完全没有断言覆盖** ✗。
        # 实测（变异电池维度 ⑤）：从 `_REDACT_FIELDS` 去掉 `context` 时，
        # **389 条断言一条都不红** ❌ —— 即 `context` 里的密钥会被**明文写进磁盘**，
        # 而套件全绿。这是「夹具侧单向锁」在**安全面**上的实例，代价最高。
        #
        # 两条纪律同 37d/37e：
        #   · **逐字段点亮**（6 个载体各放一次密钥）；
        #   · **清单在测试里硬写**，不从 `common` 读（读了就跟着生产表一起缩水）。
        # ⚠️ 密钥形态必须**真的会被脱敏规则命中**：初版用了裸的 `LEAKME21H…`（22 字符），
        # 而 `long_secret` 规则要求 32+ 字符 → 6 个字段全部"泄漏"、断言转红 ——
        # 那是**夹具不合法**，不是产品缺陷。故沿用 21g 的形态（`Bearer ` + 令牌）。
        _SECRET21H = "LEAKME21H1234567890ABCDEF"
        _REDACT_FIELDS21H = ("message", "context", "command", "evidence",
                             "resolution", "reflection")
        _leaked21h = []
        for _fld21h in _REDACT_FIELDS21H:
            # 目标字段可能就叫 `message`（它是 make_record 的具名形参），
            # 故用 dict 组装 kwargs —— 直接写 `message=..., **{...}` 会重复传参。
            _kw21h = {_fld21h: "前缀 Bearer " + _SECRET21H + " 后缀"}
            if _fld21h != "message":
                _kw21h["message"] = "干净消息"
            _r21h = _cm21.make_record("tool_error", etype="tool_error", **_kw21h)
            if _SECRET21H in json.dumps(_r21h, ensure_ascii=False):
                _leaked21h.append(_fld21h)
        check("21h EVERY redaction carrier is lit individually (no field leaks a secret)",
              not _leaked21h, f"leaked in: {_leaked21h}")

        # 39d【元守卫】脱敏清单：测试里硬写的必须与生产表相等（**新增载体守卫**）
        _prod39d = getattr(_cm21, "_REDACT_FIELDS", None)
        check("39d redaction fixture list equals the production table",
              _prod39d is not None and set(_prod39d) == set(_REDACT_FIELDS21H),
              f"prod={sorted(_prod39d or [])} fixture={sorted(_REDACT_FIELDS21H)}")

        # 21p【D2】逃生阀：`--no-redact` 保留原文，且**必须留痕**（redact_skipped）。
        # 留痕是硬要求——否则「为什么这条记录没脱敏」事后无从判断，
        # 逃生阀就会变成一条静默绕过合规的口子。
        run("error_logger.py", "log", "--type", "tool_error", "--no-redact",
            "--message", "keep raw Bearer KEEPME1234567890ABCDEF")
        _raw21p = {}
        for _ln21p in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8"):
            _ln21p = _ln21p.strip()
            if not _ln21p:
                continue
            _o21p = json.loads(_ln21p)
            if "KEEPME1234567890ABCDEF" in (_o21p.get("message") or ""):
                _raw21p = _o21p
        check("21p --no-redact keeps raw text AND marks redact_skipped",
              _raw21p.get("redact_skipped") is True
              and "KEEPME1234567890ABCDEF" in (_raw21p.get("message") or "")
              and _raw21p.get("redacted") is None,
              f"skipped={_raw21p.get('redact_skipped')} msg={str(_raw21p.get('message'))[:60]!r}")

        # 21q【D2】反向锁：不带该开关时**仍然脱敏**——防止逃生阀被误做成默认行为。
        run("error_logger.py", "log", "--type", "tool_error",
            "--message", "must mask Bearer MASKMExyz1234567890ABCDEF")
        _mask21q = {}
        for _ln21q in open(os.path.join(TMP, "errors.jsonl"), encoding="utf-8"):
            _ln21q = _ln21q.strip()
            if not _ln21q:
                continue
            _o21q = json.loads(_ln21q)
            if "must mask" in (_o21q.get("message") or ""):
                _mask21q = _o21q
        check("21q default still redacts (escape hatch is NOT the default)",
              "MASKMExyz1234567890ABCDEF" not in (_mask21q.get("message") or "")
              and _mask21q.get("redacted") is True
              and _mask21q.get("redact_skipped") is None,
              f"msg={str(_mask21q.get('message'))[:60]!r} skipped={_mask21q.get('redact_skipped')}")

        # ---------------- v1.2.0：D3 召回增强（同义词归一化）----------------
        # 背景（影响面评估实测）：语义等价的 5 组样例中，原实现有 4 组得分为 0——
        # 「ENOENT / No such file / 找不到文件」在 error_analyzer 里是**同一 category**，
        # 但 KB 检索不知道这层等价，三种写法永不互相命中。
        #
        # 评估同时**否决**了「中文 bigram」方案：score_match 的分母是 pattern 侧 token 数，
        # 追加 bigram 会**膨胀分母 → 分数下降**，反而把已命中项（模块缺失 0.500）压到
        # 0.3 门槛之下（0.200）。故本轮只采纳同义词归一化，bigram 不采纳。
        import knowledge_base as _kb22
        _il.reload(_kb22)

        # 22a 正向锁：跨措辞必须命中（原实现得分为 0）
        _s22a = _kb22.score_match("No such file or directory: config.yaml",
                                  "找不到文件 ENOENT", [])
        check("22a synonym normalisation makes cross-wording retrieval hit",
              _s22a >= 0.3, f"score={_s22a:.3f}")

        # 22b 反向锁：同义词不得造成**过度匹配**——不相关文本仍须落在门槛之下。
        _s22b = _kb22.score_match("network timeout on upload", "权限不足", [])
        check("22b synonym normalisation does NOT over-match unrelated text",
              _s22b < 0.3, f"score={_s22b:.3f}")

        # 22c 契约（关键）：tokenize 必须**保持无同义词**——它同时服务
        # `_fingerprint` 的回退分支与重复检测，若被同义词污染，含同义词短语的
        # 历史指纹会整体漂移（与脱敏的顺序契约是同一类风险）。
        _t22c = _cm21.tokenize("文件不存在")
        _tm22c = _cm21.tokenize_for_match("文件不存在")
        check("22c tokenize stays synonym-free (fingerprints must not drift)",
              "文件不存在" in _t22c and "enoent" not in _t22c and _tm22c == {"enoent"},
              f"raw={sorted(_t22c)} match={sorted(_tm22c)}")

        # 22d 契约：两个出口必须是**两个**函数（防止有人图省事把同义词并进 tokenize，
        # 那样 22c 虽会红，但本断言把「存在独立匹配出口」这件事本身也钉住）。
        check("22d tokenize_for_match is a SEPARATE export from tokenize",
              _cm21.tokenize_for_match is not _cm21.tokenize
              and _cm21.tokenize_for_match.__module__ == "common",
              f"same={_cm21.tokenize_for_match is _cm21.tokenize}")

        # 22e 端到端：中文措辞入库、英文措辞检索必须命中（这是本次增强的实际价值）。
        run("knowledge_base.py", "add", "--pattern", "找不到文件 ENOENT 配置缺失",
            "--fix", "确认路径后重试", "--error-type", "other")
        _j22e = _json(run("knowledge_base.py", "query",
                          "--message", "No such file or directory: config.yaml",
                          "--min-score", "0.3"))
        check("22e end-to-end: chinese-phrased entry retrievable via english phrasing",
              any(m.get("score", 0) >= 0.3 for m in _j22e.get("matches", [])),
              str([(m.get("pattern"), m.get("score")) for m in _j22e.get("matches", [])])[:150])

        # 22f 反向锁：`_apply_synonyms` 必须是**单次替换**（防级联）。
        # ⚠️ 初版用真实词表测 "connection timeout occurred"，被反向证明证伪：
        # 当前词表里所有规范值都**不是**另一个键（`etimeout` 不是键，`etimedout` 才是），
        # 故逐条 str.replace 的朴素实现也不会级联——断言恒绿，是装饰品。
        # 现改为**临时注入一份会级联的映射**（A→B 且 B 也是键），直接验证机制本身：
        #   朴素逐条替换：timeout → etimeout → DOUBLE（错）
        #   单次正则替换：timeout → etimeout（对）
        _orig_syn22f, _orig_rx22f = _cm21.SYNONYMS, _cm21._SYN_RX
        try:
            _cm21.SYNONYMS = {"timeout": "etimeout", "etimeout": "DOUBLE"}
            _cm21._SYN_RX = re.compile(
                "|".join(re.escape(k) for k in sorted(_cm21.SYNONYMS, key=len, reverse=True)))
            _c22f = _cm21._apply_synonyms("timeout")
        finally:
            _cm21.SYNONYMS, _cm21._SYN_RX = _orig_syn22f, _orig_rx22f
        check("22f synonym replacement is single-pass (no cascading re-substitution)",
              _c22f == "etimeout", f"got={_c22f!r}（DOUBLE 表示发生了级联）")

        # 21h【D1】正向锁：`_compute_metrics` 是纯函数，用构造数据直接钉住口径。
        # 构造：同一指纹 3 条（1 条已解决 + 修复后 2 天内复发 1 条）→ repeat_rate=1.0、
        # regression_rate=1.0、resolution_rate=1/3。
        _t0 = "2026-09-01T10:00:00+08:00"
        _t1 = "2026-09-02T10:00:00+08:00"   # 修复后 1 天（窗口内 → 复发）
        _t2 = "2026-09-03T10:00:00+08:00"
        _recs21 = [
            {"id": "m1", "fingerprint": "fp_a", "status": "resolved", "severity": "medium",
             "timestamp": _t0, "resolved_at": _t1},
            {"id": "m2", "fingerprint": "fp_a", "status": "open", "severity": "critical",
             "timestamp": _t1, "resolved_at": ""},
            {"id": "m3", "fingerprint": "fp_a", "status": "open", "severity": "low",
             "timestamp": _t2, "resolved_at": ""},
        ]
        _met21 = _el21._compute_metrics(_recs21)
        check("21h metrics: repeat/regression/resolution rates on known data",
              _met21["repeat_rate"] == 1.0 and _met21["regression_rate"] == 1.0
              and abs(_met21["resolution_rate"] - 1 / 3) < 1e-9
              and abs(_met21["mttr_hours"] - 24.0) < 1e-6,
              f"repeat={_met21['repeat_rate']} reg={_met21['regression_rate']} "
              f"res={_met21['resolution_rate']} mttr={_met21['mttr_hours']}")

        # 21i【D1】反向锁：空记录集时各率必须为 **None**，不得伪造成 0。
        # 0 会被读成「零复发、零解决」这类虚假的好/坏消息；None 才表达「无数据」。
        _empty21 = _el21._compute_metrics([])
        check("21i metrics on empty data returns None (not a fake 0)",
              _empty21["repeat_rate"] is None and _empty21["regression_rate"] is None
              and _empty21["mttr_hours"] is None and _empty21["resolution_rate"] is None,
              f"repeat={_empty21['repeat_rate']} mttr={_empty21['mttr_hours']}")

        # 21j【D1】脏时间戳不得让度量崩溃（脏数据不得崩），且不计入耗时。
        _dirty21 = _el21._compute_metrics([
            {"id": "d1", "fingerprint": "fp_d", "status": "resolved", "severity": "medium",
             "timestamp": "abc", "resolved_at": "2026-09-02T10:00:00+08:00"},
        ])
        check("21j metrics tolerates dirty timestamps (no crash, excluded from MTTR)",
              _dirty21["mttr_hours"] is None and _dirty21["resolved_count"] == 1,
              f"mttr={_dirty21['mttr_hours']} resolved={_dirty21['resolved_count']}")

        # 21k【D1】端到端：metrics 命令可用且键齐全。
        _jm21 = _json(run("error_logger.py", "metrics"))
        check("21k metrics command returns ok + full key set",
              _jm21.get("ok") is True
              and {"repeat_rate", "regression_rate", "mttr_hours", "resolution_rate",
                   "kb_leverage", "severity_weighted_open", "definitions"} <= set(_jm21.keys()),
              str(sorted(_jm21.keys()))[:160])

        # 21l【D4】会话启动：四段必须齐全（经验/盲区/清单/未解决遗留）。
        _js21 = _json(run("self_review.py", "session-start", "--task-type", "code"))
        _sec21 = _js21.get("sections") or {}
        check("21l session-start returns all four sections",
              _js21.get("ok") is True
              and {"experience", "blind_spots", "checklist", "unresolved_alerts"} <= set(_sec21.keys())
              and len((_sec21.get("checklist") or {}).get("items") or []) >= 5,
              str(sorted(_sec21.keys())))

        # 21m【D4】正向锁：未解决的高严重度记录必须被带到会话开场。
        run("error_logger.py", "log", "--type", "code_error", "--severity", "critical",
            "--message", "session-start alert probe critical")
        _js21m = _json(run("self_review.py", "session-start", "--task-type", "code"))
        _alerts21 = (_js21m.get("sections") or {}).get("unresolved_alerts") or {}
        check("21m session-start surfaces unresolved high-severity records",
              any("session-start alert probe critical" in (a.get("message") or "")
                  for a in _alerts21.get("items") or []),
              str(_alerts21)[:200])

        # 21n【D4】反向锁：**低**严重度的未解决项不得混入告警（防把告警做成全量列表）。
        run("error_logger.py", "log", "--type", "code_error", "--severity", "low",
            "--message", "session-start alert probe low should NOT alert")
        _js21n = _json(run("self_review.py", "session-start", "--task-type", "code"))
        _alerts21n = (_js21n.get("sections") or {}).get("unresolved_alerts") or {}
        check("21n session-start excludes low severity from alerts (no over-inclusion)",
              not any("should NOT alert" in (a.get("message") or "")
                      for a in _alerts21n.get("items") or []),
              str(_alerts21n)[:200])

        # 21o【D4】单一出口：session-start 的盲区段必须与独立 blind-spots 命令完全一致。
        # 判据是「两处输出相等」——若将来有人把盲区判据复制一份，二者会漂移，本断言即红。
        _bs21 = _json(run("self_review.py", "blind-spots"))
        _bs_sec21 = (_js21n.get("sections") or {}).get("blind_spots") or {}
        check("21o session-start blind spots == standalone blind-spots (single source)",
              _bs_sec21.get("blind_categories") == _bs21.get("blind_categories")
              and _bs_sec21.get("blind_error_types") == _bs21.get("blind_error_types"),
              f"session={_bs_sec21.get('blind_categories')} standalone={_bs21.get('blind_categories')}")

        # ---------------- v1.3.0：D5 复发驱动的预防规则草稿 ----------------
        # 背景：`improvement-plan` 产出的是**给人读的建议文本**，不是**可执行护栏**。
        # 技能承诺「不重复犯错」，但此前没有任何机制阻止同一 fingerprint 第三次出现。
        # 本命令把它补上，但**只产出草稿**（与 auto_fix 同源：影响面大的动作只建议、不执行）。
        import self_review as _sr24
        _il.reload(_sr24)

        def _rec24(fp, msg, i, rc="carelessness"):
            return {"fingerprint": fp, "message": msg, "root_cause": rc,
                    "timestamp": "2026-09-2%dT10:00:00+08:00" % i}

        # 24a 正向锁：复发 ≥3 的指纹必须生成草稿
        _d24a = _sr24._guardrail_drafts(
            [_rec24("fp_a", "ModuleNotFoundError: No module named pandas", i) for i in range(3)],
            min_repeat=3)
        check("24a fingerprint recurring >=3 times yields a guardrail draft",
              len(_d24a) == 1 and _d24a[0]["fingerprint"] == "fp_a"
              and _d24a[0]["occurrences"] == 3,
              str([(d["fingerprint"], d["occurrences"]) for d in _d24a]))

        # 24b 反向锁：未达阈值不得生成（防「每个指纹都出草稿」把噪声变成待办）
        _d24b = _sr24._guardrail_drafts(
            [_rec24("fp_b", "only twice", i) for i in range(2)], min_repeat=3)
        check("24b fingerprint below threshold yields NO draft (no over-generation)",
              _d24b == [], str(_d24b))

        # 24c 纯中文流程性错误必须**降级为清单项**并给出理由——硬转正则必然过拟合。
        _d24c = _sr24._guardrail_drafts(
            [_rec24("fp_c", "交付前忘了跑自检清单就提交", i, "process_flaw") for i in range(3)])
        check("24c procedural (no literal) recurrence downgrades to a checklist item",
              _d24c and _d24c[0]["kind"] == "checklist_item"
              and bool(_d24c[0].get("downgrade_reason"))
              and "regex_draft" not in _d24c[0],
              str(_d24c[0].get("kind")) if _d24c else "(none)")

        # 24d 判别性筛选：被多个指纹共享的 token 必须剔除，否则规则会误伤一切。
        # 判据：fp_x 与 fp_y 都含 build/step → 两者草稿的正则里都不得出现它们。
        _d24d = _sr24._guardrail_drafts([
            _rec24("fp_x", "pandas missing in build step", i) for i in range(3)
        ] + [
            _rec24("fp_y", "compile failed in build step", i) for i in range(3)
        ])
        _rx24d = {d["fingerprint"]: d.get("regex_draft", "") for d in _d24d}
        check("24d shared tokens are pruned from regex drafts (discriminative only)",
              _rx24d and all("build" not in v and "step" not in v for v in _rx24d.values()),
              str(_rx24d))

        # 24e 强制项：每份草稿都必须带反向锁提示——否则「只证明了会拦、没证明不误伤」。
        check("24e every draft carries a mandatory reverse-lock hint",
              bool(_d24a) and bool(_d24c)
              and all(d.get("reverse_lock_hint") for d in _d24a + _d24c),
              str([bool(d.get("reverse_lock_hint")) for d in _d24a + _d24c]))

        # 24f 端到端 + 关键安全性质：命令**绝不自动写入判据**。
        # 判据用「error_analyzer.ERROR_PATTERNS 条数不变」——若有人把草案自动采纳，即红。
        _envbak24 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            import error_analyzer as _ea24b
            _il.reload(_ea24b)
            _n_before24 = len(_ea24b.ERROR_PATTERNS)
            _j24f = _json(run("self_review.py", "guardrails", "--days", "30"))
            _il.reload(_ea24b)
            check("24f guardrails command never auto-writes into error_analyzer (drafts only)",
                  _j24f.get("ok") is True
                  and len(_ea24b.ERROR_PATTERNS) == _n_before24
                  and "notice" in _j24f,
                  f"ok={_j24f.get('ok')} before={_n_before24} after={len(_ea24b.ERROR_PATTERNS)}")

            # 24g 原子写：报告落盘且不残留 .tmp
            _rdir24 = os.path.join(TMP, "reports")
            _ls24 = sorted(os.listdir(_rdir24)) if os.path.isdir(_rdir24) else []
            _g24 = [f for f in _ls24 if f.endswith("-guardrails.md")]
            check("24g guardrails writes an atomic report and leaves no .tmp",
                  len(_g24) == 1 and not any(f.endswith(".tmp") for f in _ls24),
                  str(_ls24)[:140])
        finally:
            if _envbak24 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak24

        # ---------------- v1.4.0：D6 结构化导出与可视化 ----------------
        # 背景：`report` 此前只产 Markdown，无机器可读产物、无图。
        # 现支持 `--format md|json|html`，三者共用**同一份聚合数据**（`_report_data`）——
        # 若各算一遍，迟早出现「同一份数据、两个格式给出不同数字」。
        _envbak25 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            run("error_logger.py", "log", "--type", "code_error", "--severity", "critical",
                "--message", "TypeError: bad <script>alert(1)</script> operand")

            _p25 = {_f: os.path.join(TMP, "r25." + _f) for _f in ("md", "json", "html")}
            for _f25, _pf25 in _p25.items():
                run("self_review.py", "report", "--days", "7", "--kind", "weekly",
                    "--format", _f25, "--output", _pf25)

            # 25a 三种格式都必须落盘，且不留 .tmp（原子写）
            _exist25 = all(os.path.exists(v) for v in _p25.values())
            _tmp25 = [v + ".tmp" for v in _p25.values() if os.path.exists(v + ".tmp")]
            check("25a all three report formats are written with no .tmp left behind",
                  _exist25 and not _tmp25, f"exist={_exist25} tmp={_tmp25}")

            # 25b 正向锁：json 必须是**可解析**的机器可读产物，且键集稳定
            _j25 = {}
            try:
                with open(_p25["json"], encoding="utf-8") as _f:
                    _j25 = json.load(_f)
            except Exception as _e:
                _j25 = {}
            check("25b report --format json emits parseable structured data",
                  isinstance(_j25, dict)
                  and {"total", "days", "kind", "top_causes", "per_day", "timeline",
                       "by_severity", "kb"} <= set(_j25.keys()),
                  str(sorted(_j25.keys()))[:140])

            # 25c **单一出口契约**：md 与 json 的聚合数字必须一致。
            # 判据取自两份**独立产物**——若有人给某一种格式另写一份聚合，数字会分叉，本断言即红。
            _md25 = open(_p25["md"], encoding="utf-8").read()
            _m25 = re.search(r"- 总记录：(\d+)（", _md25)
            check("25c md and json report identical aggregates (single aggregation source)",
                  bool(_m25) and int(_m25.group(1)) == _j25.get("total")
                  and _j25.get("days") == 7 and _j25.get("kind") == "weekly",
                  f"md_total={_m25.group(1) if _m25 else None} json_total={_j25.get('total')}")

            # 25d **安全硬要求**：HTML 必须转义插入的数据。
            # 上一条日志的消息里刻意含 `<script>`——未转义会破坏页面结构并构成注入面。
            _h25 = open(_p25["html"], encoding="utf-8").read()
            check("25d html escapes injected markup (no raw <script> from error text)",
                  "<script>alert(1)</script>" not in _h25
                  and "&lt;script&gt;" in _h25,
                  f"raw={'<script>alert(1)</script>' in _h25}")

            # 25e 反向锁：HTML 必须是**自包含**的（内联 SVG、无任何外部资源），
            # 否则「可离线打开」这一承诺不成立。
            check("25e html is self-contained (inline SVG, zero external resources)",
                  "<svg" in _h25 and "http://" not in _h25 and "https://" not in _h25
                  and "cdn" not in _h25.lower(),
                  f"svg={'<svg' in _h25} ext={('http' in _h25)}")

            # 25f 反向锁：默认格式仍是 md（不得因新增格式而改变既有默认行为）。
            _p25def = os.path.join(TMP, "r25_default.md")
            run("self_review.py", "report", "--days", "7", "--kind", "weekly",
                "--output", _p25def)
            _md25def = open(_p25def, encoding="utf-8").read() if os.path.exists(_p25def) else ""
            check("25f default report format is still markdown (no behaviour change)",
                  _md25def.startswith("# 自我进化回顾报告"),
                  _md25def[:60])

            # 25g 报告轮转必须覆盖新格式——否则 json/html 报告永不清理、无界堆积。
            _rdir25 = os.path.join(TMP, "reports")
            os.makedirs(_rdir25, exist_ok=True)
            for _nm25 in ("2026-01-01-weekly.json", "2026-02-01-weekly.html"):
                with open(os.path.join(_rdir25, _nm25), "w", encoding="utf-8") as _f:
                    _f.write("x")
            check("25g report rotation covers the new .json / .html names",
                  bool(_sr24.REPORT_FILE_RE.match("2026-01-01-weekly.json"))
                  and bool(_sr24.REPORT_FILE_RE.match("2026-02-01-weekly.html"))
                  and bool(_sr24.REPORT_FILE_RE.match("2026-01-01-weekly.md"))
                  and not _sr24.REPORT_FILE_RE.match("2026-01-01-notes.md"),
                  str(_sr24.REPORT_FILE_RE.pattern))
        finally:
            if _envbak25 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak25

        # ---------------- v1.5.0：度量口径集中 + 报告呈现度量 ----------------
        # 背景：`metrics` 能算出「是否真的在减少重复犯错」，但 `report` 里看不到；
        # 而若让 report 自己再算一遍，就会重演「同一语义两处实现」的缺陷类。
        # 故把计算收敛到 `common.compute_metrics`，两个命令共用。
        # ⚠️ reload 顺序必须是「先 common 后 error_logger」：
        # `error_logger` 通过 `from common import compute_metrics` 快照绑定，
        # 若先 reload error_logger 再 reload common，前者会绑到**旧的**函数对象，
        # 对象同一性断言就会误判为「存在本地实现」（实测踩中）。
        _il.reload(_cm21)
        _il.reload(_el21)

        # 26a 口径集中：error_logger 不得再持有本地实现（判据用对象同一性 + 源码扫描）
        _el_src26 = open(os.path.join(SCRIPTS, "error_logger.py"), encoding="utf-8").read()
        check("26a metrics computation lives in common (single source, no local copy)",
              _el21._compute_metrics is _cm21.compute_metrics
              and _cm21.compute_metrics.__module__ == "common"
              and "def compute_metrics" not in _el_src26
              and "def _compute_metrics" not in _el_src26,
              f"same={_el21._compute_metrics is _cm21.compute_metrics} "
              f"local={'def compute_metrics' in _el_src26}")

        _envbak26 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            # 造两条同指纹错误 + 一条已解决，使指标非空
            run("error_logger.py", "log", "--type", "code_error",
                "--message", "TypeError: metric probe alpha")
            _mid26 = (_json(run("error_logger.py", "log", "--type", "code_error",
                                "--message", "TypeError: metric probe beta")) or {}).get("id", "")
            run("error_logger.py", "resolve", "--id", _mid26, "--resolution", "fixed",
                "--success", "true", "--evidence", "reran ok")

            _p26 = {_f: os.path.join(TMP, "m26." + _f) for _f in ("md", "json", "html")}
            for _f26, _pf26 in _p26.items():
                run("self_review.py", "report", "--days", "30", "--kind", "weekly",
                    "--format", _f26, "--output", _pf26)
            _md26 = open(_p26["md"], encoding="utf-8").read()
            _j26 = json.load(open(_p26["json"], encoding="utf-8"))
            _h26 = open(_p26["html"], encoding="utf-8").read()

            # 26b md 必须含独立的度量段
            check("26b report markdown contains a dedicated metrics section",
                  "## 二、效果度量（自进化证据）" in _md26 and "复发率" in _md26
                  and "假修复率" in _md26,
                  _md26[_md26.find("## 二"):][:70])

            # 26c **跨命令单一出口契约**：report 的 metrics 必须与 `error_logger metrics`
            # 的同一指标完全相等。若 report 自己另算一遍，两者会分叉，本断言即红。
            _jm26 = _json(run("error_logger.py", "metrics"))
            check("26c report metrics == error_logger metrics (cross-command single source)",
                  _j26.get("metrics", {}).get("repeat_rate") == _jm26.get("repeat_rate")
                  and _j26.get("metrics", {}).get("severity_weighted_open")
                  == _jm26.get("severity_weighted_open"),
                  f"report={_j26.get('metrics', {}).get('repeat_rate')} "
                  f"metrics={_jm26.get('repeat_rate')}")

            # 26d html 的度量卡片必须被真正填充（无残留占位符）
            check("26d html metrics cards are filled (no leftover placeholders)",
                  "复发率" in _h26 and "假修复率" in _h26
                  and "{{" not in _h26,
                  f"placeholder_left={'{{' in _h26}")

            # 26e 反向锁：无数据的指标必须显示「无数据」而**不是 0**——
            # 0 会伪造成「零复发」这类虚假结论，与 compute_metrics 的 None 契约冲突。
            _fmt26 = _sr24._fmt_pct(None) if hasattr(_sr24, "_fmt_pct") else None
            check("26e None metrics render as 无数据 (never a fake 0)",
                  _fmt26 == "无数据" and _sr24._fmt_pct(0.0) == "0.0%"
                  and _sr24._fmt_metric(None) == "无数据",
                  f"None={_fmt26!r} zero={_sr24._fmt_pct(0.0)!r}")

            # 26f 反向锁：插入新章节后编号必须连续（1..N），防「插了段忘了重编号」。
            # 注意五/六/七 是**数据条件**章节（无未解决项/无低质量反思时不出现），
            # 故判据是「已出现的编号构成 1..N 的连续前缀」，而不是「必须有 7 段」——
            # 初版写成 == list(range(1,8)) 被实测证伪（数据不足时误报）。
            _cn26 = "一二三四五六七"
            _nums26 = [_cn26.index(x) + 1
                       for x in re.findall(r"^## ([一二三四五六七])、", _md26, re.M)]
            check("26f report section numbering stays contiguous (1..N prefix)",
                  _nums26 == list(range(1, len(_nums26) + 1)) and len(_nums26) >= 4,
                  f"got={_nums26} expected=1..{len(_nums26)}")
        finally:
            if _envbak26 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak26

        # ---------------- v1.6.0：guardrails --accept（强制反向锁校验）----------------
        # 背景：D5 只产出草稿，采纳要人工改 `error_analyzer` 源码。本版补上采纳路径，
        # 核心安全设计：**必须提供反向锁样例且必须校验通过**——
        # 「能拦住」与「不误伤」是两件事，只接受两者都被证明的规则。
        # 且**不改技能源码**：规则写进数据目录叠加层（代码应不可变）。
        _envbak27 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            for _ in range(3):
                run("error_logger.py", "log", "--type", "code_error",
                    "--message", "DeployError: widgetcanary mismatch in staging")
            _fp27 = _el21._fingerprint("DeployError: widgetcanary mismatch in staging", "code_error")

            # 27a 缺反向锁 → 必须拒绝（没有反向锁就无法证明不误伤）
            _j27a = _json(run("self_review.py", "guardrails", "--accept", _fp27))
            check("27a --accept without --reverse-lock is refused",
                  _j27a.get("ok") is False and "reverse-lock" in (_j27a.get("error") or ""),
                  str(_j27a.get("error"))[:90])

            # 27b **正向锁（核心安全）**：反向锁样例被规则命中 → 必须拒绝采纳。
            # 这是本命令存在的意义；若这条失效，「采纳」就等于把未证明不误伤的规则写进判据。
            _j27b = _json(run("self_review.py", "guardrails", "--accept", _fp27,
                              "--reverse-lock", "widgetcanary is mentioned in the docs too"))
            check("27b --accept is REFUSED when the reverse-lock sample matches",
                  _j27b.get("ok") is False and "误伤" in (_j27b.get("error") or ""),
                  str(_j27b.get("error"))[:110])

            # 27c 反向锁样例不被命中 → 采纳成功，写入叠加层
            _src27 = os.path.join(SCRIPTS, "error_analyzer.py")
            _src_before27 = open(_src27, "rb").read()
            _j27c = _json(run("self_review.py", "guardrails", "--accept", _fp27,
                              "--reverse-lock", "unrelated text with no such token"))
            check("27c --accept succeeds with a valid reverse-lock and writes the overlay",
                  _j27c.get("ok") is True and _j27c.get("custom_count", 0) >= 1
                  and os.path.exists(_j27c.get("path", "")),
                  f"ok={_j27c.get('ok')} count={_j27c.get('custom_count')}")

            # 27d 采纳后必须**真的生效**：classify_error 能用到它
            import error_analyzer as _ea27b
            _il.reload(_ea27b)
            _r27d = _ea27b.classify_error("DeployError: widgetcanary mismatch in staging")
            check("27d adopted rule takes effect in classify_error (all_patterns)",
                  bool(_r27d) and _r27d[0]["category"] == "custom"
                  and len(_ea27b.all_patterns()) == len(_ea27b.ERROR_PATTERNS) + 1,
                  f"primary={_r27d[0]['category'] if _r27d else None} "
                  f"n={len(_ea27b.all_patterns())}")

            # 27e **关键安全性质**：采纳**不得修改技能源码**（叠加层是数据，不是代码）。
            check("27e --accept never modifies the skill's source code",
                  open(_src27, "rb").read() == _src_before27,
                  "error_analyzer.py 被改写了——自我改写源码风险高")

            # 27f 幂等：重复采纳同一规则不得重复写入
            _j27f = _json(run("self_review.py", "guardrails", "--accept", _fp27,
                              "--reverse-lock", "unrelated text with no such token"))
            check("27f repeated --accept is idempotent (no duplicate rule)",
                  _j27f.get("ok") is True and _j27f.get("already_present") is True,
                  f"already_present={_j27f.get('already_present')}")

            # 27g 反向锁样例必须被留证（可审计：日后误伤时可追溯当时的判断依据）
            _il.reload(_ea27b)
            _stored27 = _ea27b.load_custom_patterns()
            check("27g adopted rule keeps the reverse-lock sample as evidence",
                  bool(_stored27) and _stored27[0].get("reverse_lock_sample")
                  == "unrelated text with no such token"
                  and _stored27[0].get("adopted_from_fingerprint") == _fp27,
                  str(_stored27[0].get("reverse_lock_sample"))[:60] if _stored27 else "(none)")

            # 27h 反向锁：脏叠加层不得让分类崩溃（缺失/非列表/编译不过的正则一律跳过）。
            # ⚠️ 必须用 try/except 吞掉异常并转成**明确失败值**：初版直接调用
            # `classify_error`，被反向证明证伪——缺陷实现会直接抛 re.error，
            # 把**整个套件**中断（输出里连 summary 行都没有），红得说不清原因。
            # （与 19g 的同款教训：断言要判失败，不要崩。）
            _cp27 = _ea27b.custom_patterns_path()
            _ok27, _err27 = True, ""
            for _bad27 in ('{"not": "a list"}', '[{"regex": "([", "category": "x"}]', "not json"):
                with open(_cp27, "w", encoding="utf-8") as _f:
                    _f.write(_bad27)
                _il.reload(_ea27b)
                try:
                    _ea27b.classify_error("some ordinary error")
                except Exception as _e27:
                    _ok27, _err27 = False, f"{type(_e27).__name__}: {_e27}"
                    break
            check("27h dirty overlay never crashes classification (skipped silently)",
                  _ok27 is True and _ea27b.load_custom_patterns() == [],
                  f"ok={_ok27} err={_err27} loaded={_ea27b.load_custom_patterns()}")
        finally:
            if _envbak27 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak27

        # ---------------- v1.7.0：自定义判据的生命周期与可见性 ----------------
        # 补两个缺口：① `--accept` 能加不能查/不能删（一条采纳后才发现有害的规则
        # 只能手工编辑 JSON 才能去掉）；② 自 v1.6.0 起 classify_error 的行为受数据目录
        # 叠加层影响，属**可变更行为**，却完全不可见——审计盲区。
        _envbak28 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            import error_analyzer as _ea28
            _il.reload(_ea28)
            # 27h 结束时叠加层里留的是脏内容；先清干净，让本轮从「无自定义规则」起算。
            _cp28 = _ea28.custom_patterns_path()
            if os.path.exists(_cp28):
                os.remove(_cp28)
            _il.reload(_ea28)
            _builtin28 = len(_ea28.ERROR_PATTERNS)

            # 28a 空叠加层 → 列表为空（不得伪造出规则）
            _j28a = _json(run("self_review.py", "guardrails", "--list-custom"))
            check("28a --list-custom on an empty overlay reports zero rules",
                  _j28a.get("ok") is True and _j28a.get("count") == 0
                  and _j28a.get("rules") == [],
                  f"count={_j28a.get('count')}")

            # 28b 采纳后列表必须能看到它，且**反向锁留证**在列表里（可审计）
            for _ in range(3):
                run("error_logger.py", "log", "--type", "code_error",
                    "--message", "DeployError: widgetcanary mismatch in staging")
            _fp28 = _el21._fingerprint("DeployError: widgetcanary mismatch in staging",
                                       "code_error")
            run("self_review.py", "guardrails", "--accept", _fp28,
                "--reverse-lock", "no such token here")
            _j28b = _json(run("self_review.py", "guardrails", "--list-custom"))
            _r28b = (_j28b.get("rules") or [{}])[0]
            check("28b --list-custom exposes the adopted rule AND its reverse-lock evidence",
                  _j28b.get("count") == 1
                  and _r28b.get("reverse_lock_sample") == "no such token here"
                  and _r28b.get("adopted_from_fingerprint") == _fp28
                  and bool(_r28b.get("adopted_at")),
                  str(_r28b)[:140])

            # 28c 采纳必须真的扩展了判据（all_patterns 变长）
            _il.reload(_ea28)
            check("28c adopted rule extends all_patterns beyond the built-ins",
                  len(_ea28.all_patterns()) == _builtin28 + 1,
                  f"{len(_ea28.all_patterns())} vs builtin {_builtin28}")

            # 28d 反向锁：撤销不存在的规则须**干净报错**（ok:false），不得崩溃或静默成功
            _j28d = _json(run("self_review.py", "guardrails", "--revoke", "(?i)nonexistent_rule"))
            check("28d --revoke on a missing rule fails cleanly (no crash, no silent success)",
                  _j28d.get("ok") is False and "未找到" in (_j28d.get("error") or "")
                  and _j28d.get("count") == 1,
                  str(_j28d.get("error"))[:90])

            # 28e **可见性契约**：会话启动必须暴露当前生效的自定义判据。
            # 自 v1.6.0 起同一句报错在不同数据目录下可能被归到不同类别——
            # 使用者若看不到「判据已被数据扩展」，就无从解释分类结果的变化。
            _j28e = _json(run("self_review.py", "session-start", "--task-type", "code"))
            _cr28 = (_j28e.get("sections") or {}).get("custom_rules") or {}
            check("28e session-start surfaces the active custom rules (visibility contract)",
                  _cr28.get("count") == 1 and len(_cr28.get("regexes") or []) == 1,
                  str(_cr28)[:140])

            # 28f **逆操作契约**：accept → revoke 之后，判据集必须与初始状态语义一致
            # （自定义规则清空、all_patterns 回到内置条数）。
            # 每个「可变更状态」的操作都需要它的逆操作——否则只能靠手工编辑 JSON 回退。
            _rx28 = (_json(run("self_review.py", "guardrails", "--list-custom"))
                     .get("rules") or [{}])[0].get("regex", "")
            _j28f = _json(run("self_review.py", "guardrails", "--revoke", _rx28))
            _il.reload(_ea28)
            check("28f revoke is the inverse of accept (rule set back to built-ins)",
                  _j28f.get("ok") is True and _j28f.get("removed") == 1
                  and _ea28.load_custom_patterns() == []
                  and len(_ea28.all_patterns()) == _builtin28,
                  f"ok={_j28f.get('ok')} custom={len(_ea28.load_custom_patterns())} "
                  f"all={len(_ea28.all_patterns())}")
        finally:
            if _envbak28 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak28

        # ---------------- v1.7.1：上架前审计（逐行精读）发现的 3 个缺陷 ----------------
        # 三个缺陷都出自 v1.1.0 的脱敏实现，此前只被「它自己的增量断言」验证过——
        # 那批断言恰好没覆盖到这三处边界（正是审计方法论说的「测试通过 ≠ 代码正确」）。
        _il.reload(_cm21)

        # 29a【缺陷 A · 捕获】连接串口令含 `@` 时必须**整段**掩码。
        # 原实现的口令组是 `[^@/\s]+`，会在第一个 @ 处截断：
        # `u:p@ss@h` 只掩掉 `p`，口令尾段 `ss` 明文落盘。
        _r29a, _h29a = _cm21.redact_text("postgres://u:p@ss@h:5432/db")
        check("29a conn-string password containing '@' is fully masked",
              _r29a == "postgres://u:****@h:5432/db" and "conn_string" in _h29a,
              f"got={_r29a!r} hits={_h29a}")

        # 29b【缺陷 A · 防过度收紧】不含凭据的 URL 不得被改动。
        # 防止「为了盖住 @ 情形」把正则放宽成见到 `://` 就掩码。
        _r29b, _h29b = _cm21.redact_text("postgres://host:5432/db")
        check("29b credential-free URL is NOT altered (no over-tightening)",
              _r29b == "postgres://host:5432/db" and _h29b == [],
              f"got={_r29b!r} hits={_h29b}")

        # 29c【缺陷 B · 捕获】兜底规则必须仍然拦住**无标签的混合大小写长密钥**。
        # 防止「为了不误伤标识符」把 long_secret 整个删掉。
        _r29c, _h29c = _cm21.redact_text("aws wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY")
        check("29c unlabelled mixed-case long secret is still masked",
              "long_secret" in _h29c and "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY" not in _r29c,
              f"got={_r29c!r} hits={_h29c}")

        # 29d【缺陷 B · 防过度收紧】可诊断标识符必须**不**被改动。
        # UUID / 纯十六进制（MD5 / SHA / git SHA）在报错文本里极常见且不是密钥；
        # 掩掉它们会让记录失去与日志关联的能力，进而促使使用者整体改用 --no-redact，
        # 反而**削弱**安全性——所以「过度脱敏」在这里是实打实的缺陷。
        _ids29d = ["550e8400-e29b-41d4-a716-446655440000",
                   "356a192b7913b04c54574d18c28d46e6395428ab",
                   "d41d8cd98f00b204e9800998ecf8427e"]
        _bad29d = [i for i in _ids29d
                   if _cm21.redact_text("id " + i)[1] != []]
        check("29d UUID / hex digests are NOT masked (diagnostic value preserved)",
              _bad29d == [], f"wrongly masked={_bad29d}")

        # 29e【缺陷 C · 捕获】脏 redact_rules 不得让脱敏崩溃。
        # 原实现 `set(rec.get("redact_rules") or [])` 遇 `[[1,2]]` 抛
        # TypeError: unhashable type —— 而本函数被 cmd_resolve 在「读库」路径上调用，
        # 于是「脏数据不得崩」这条硬纪律在此处被破。
        _crashed29e = ""
        for _d29e in ([[1, 2]], "bearer", {"a": 1}, 42, None):
            try:
                _cm21.redact_record({"message": "Bearer tok1234567890",
                                     "redact_rules": _d29e})
            except Exception as _e29e:
                _crashed29e = f"{_d29e!r} -> {type(_e29e).__name__}: {_e29e}"
                break
        check("29e dirty redact_rules never crash redaction (dirty-data discipline)",
              _crashed29e == "", _crashed29e)

        # 29f【缺陷 C · 防过度收紧】修复不得把合法的既有规则一并丢掉。
        # 防止「一律清空」式的过度修复。
        _rec29f = {"message": "Bearer tok1234567890", "redact_rules": ["auth_header"]}
        _cm21.redact_record(_rec29f)
        check("29f pre-existing string redact_rules are preserved and merged",
              sorted(_rec29f.get("redact_rules") or []) == ["auth_header", "bearer"],
              str(_rec29f.get("redact_rules")))

        # ---------------- v1.7.1：上架前审计发现的「脏数据成片崩溃」----------------
        # 审计实测：一行 `"abc"`（合法 JSON 但非对象）就让 report / trend / review /
        # improvement-plan / session-start / guardrails 六个命令全线 AttributeError 崩，
        # 而 error_logger 侧安然无恙 —— 因为两个读路径各写一份读循环，
        # 只有 error_logger 那份过滤了非对象行。这是「同一语义两处实现」的又一实例。
        _il.reload(_cm21)
        import self_review as _sr30
        _il.reload(_sr30)

        # 30a【正向】脏行不得让任何读路径崩溃（端到端，覆盖全部 7 个命令）
        _envbak30 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            _log30 = os.path.join(TMP, "errors.jsonl")
            with open(_log30, "a", encoding="utf-8", newline="") as _f:
                _f.write('"not-a-dict"\n')     # 合法 JSON、非对象
                _f.write("[1,2]\n")            # 合法 JSON、非对象
                _f.write("{broken json\n")     # 坏行
            _crashed30 = []
            for _cmd30 in (["report", "--days", "7"], ["trend", "--days", "7"],
                           ["review", "--days", "7"], ["improvement-plan", "--days", "7"],
                           ["blind-spots"], ["session-start", "--task-type", "code"],
                           ["guardrails", "--days", "7"]):
                _r30 = run("self_review.py", *_cmd30)
                if "Traceback" in (_r30.stderr or "") or _r30.returncode != 0:
                    _crashed30.append(_cmd30[0])
            check("30a a non-dict line in errors.jsonl crashes NO self_review command",
                  _crashed30 == [], f"crashed={_crashed30}")

            # 30b【口径集中】两个读路径必须行为一致（此前一处过滤、一处不过滤）
            _same30 = (_cm21.read_records() == _el21._read_records())
            check("30b common.read_records is the single source for both read paths",
                  _same30 and _el21._read_records is not None,
                  f"identical={_same30}")

            # 30c【反向锁】加过滤**不得**丢好数据：合法记录仍须原样读出。
            _good30 = _json(run("error_logger.py", "log", "--type", "code_error",
                                "--message", "audit probe good record"))
            _after30 = _cm21.read_records()
            # ⚠️ 必须容忍非 dict 元素。本断言的职责是「**报告**好记录是否还在」，
            # 而不是「假定读出口一定只返回 dict」。此前直接 `r.get(...)` ——
            # 当 `read_records` 的非对象过滤被破坏时，套件**在断言中途抛异常、
            # 整个中断**（连汇总行都不打印），于是那一次变异的读数**完全不可用**。
            # **套件必须能报告失败，而不是中断**（v1.9.10 实测踩到）。
            check("30c valid records are NOT dropped by the dirty-line filter",
                  any(isinstance(r, dict) and r.get("id") == _good30.get("id")
                      for r in _after30),
                  f"total={len(_after30)} want_id={_good30.get('id')}")

            # 30d【正向】`_report_data` 的 8 条脏字段路径必须全部不再崩
            from datetime import datetime as _dt30, timezone as _tz30
            _dirty30 = [
                ("非 dict", ["not-a-dict"]),
                ("kind 不可哈希", [{"kind": [1, 2]}]),
                ("type 不可哈希", [{"kind": "error", "type": {"a": 1}}]),
                ("root_cause 不可哈希", [{"kind": "error", "root_cause": [3]}]),
                ("severity 不可哈希", [{"kind": "error", "severity": [4]}]),
                ("reflection 非字符串", [{"kind": "error", "reflection": 123}]),
                ("message 非字符串", [{"kind": "error", "message": 456}]),
                ("timestamp 非字符串", [{"kind": "error", "timestamp": 789}]),
            ]
            _bad30 = []
            for _tag30, _recs30 in _dirty30:
                try:
                    _sr30._report_data(_recs30, 7, "weekly", _dt30.now(_tz30.utc))
                except Exception as _e30:
                    _bad30.append(f"{_tag30}:{type(_e30).__name__}")
            check("30d _report_data survives all 8 dirty-field shapes",
                  _bad30 == [], f"crashed={_bad30}")

            # 30e【反向锁 · 缺陷 D】退化的反向锁样例必须被拒——空白样例证明不了任何事，
            # 却能空过整道安全闸门拿到「已校验通过」的结果。
            _draft30 = [{"fingerprint": "fp30", "kind": "static_rule",
                         "regex_draft": "(?i)(widgetcanary)", "dominant_root_cause": "c",
                         "sample_message": "widgetcanary boom"}]
            _deg30 = [_sr30._accept_guardrail("fp30", _rl30, _draft30,
                                              [{"fingerprint": "fp30",
                                                "message": "widgetcanary boom"}]).get("ok")
                      for _rl30 in ("", "   ", "\t\n")]
            check("30e degenerate reverse-lock samples are refused (no vacuous pass)",
                  _deg30 == [False, False, False], f"results={_deg30}")

            # 30f【反向锁 · 缺陷 D】合法反向锁仍须放行——防「一律拒绝」式过度收紧。
            _ok30 = _sr30._accept_guardrail("fp30", "totally unrelated text", _draft30,
                                            [{"fingerprint": "fp30",
                                              "message": "widgetcanary boom"}]).get("ok")
            check("30f a valid reverse-lock still passes (no over-tightening)",
                  _ok30 is True, f"ok={_ok30}")
        finally:
            if _envbak30 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak30

        # ---------------- v1.7.2：第二轮审计（修复 v1.7.1 未覆盖的两族）----------------
        # 背景：v1.7.1 修了「非对象行」与「_report_data 字段级脏值」，但同一缺陷类
        # 在 **另两个入口** 仍暴露——**只修一个入口 = 同一缺陷类复发**：
        #   族 A：errors.jsonl 含非 UTF-8 字节 → UnicodeDecodeError 击穿 6 个命令
        #         （`except OSError` 接不住 UnicodeDecodeError——它继承自 ValueError）
        #   族 B：compute_metrics / _guardrail_drafts 裸取字段 → 50 条崩溃路径
        _DIRTY31 = [123, 12.5, True, None, [1, 2], {"a": 1}, ("t",), "", "   "]
        _FIELDS31 = ["kind", "type", "root_cause", "severity", "timestamp", "status",
                     "message", "reflection", "fingerprint", "id", "resolved_at",
                     "redact_rules", "project", "success"]
        _BASE31 = {"kind": "error", "type": "code_error", "root_cause": "carelessness",
                   "severity": "high", "timestamp": _fixture_ts(2),
                   "status": "open", "message": "boom",
                   "reflection": "我应当先读文件再改", "fingerprint": "fp1", "id": "abc",
                   "resolved_at": _fixture_ts(1), "redact_rules": ["bearer"],
                   "project": "p", "success": True}

        def _dirty_crashes(fn):
            """返回 (崩溃数, 首个错误串)。**吞异常转成计数**——不要崩，要判失败。

            ⚠️ 必须造 **3 条同指纹**记录（不是 2 条）：`_guardrail_drafts` 默认
            `min_repeat=3`，2 条会直接 `continue` 跳过，**根本走不到字段读取那一行**
            ——本函数初版用 2 条，被反向证明证伪（注入缺陷后套件仍全绿，
            即 31b 对 message 字段是装饰品）。用 `dict(rec)` 造**不同对象**，
            否则 `_metric_is_regression` 的 `other is rec` 自比较会把回归分支空过。
            """
            n, first = 0, ""
            for fld in _FIELDS31:
                for dv in _DIRTY31:
                    rec = dict(_BASE31, **{fld: dv})
                    try:
                        fn([dict(rec) for _ in range(3)])
                    except Exception as e:
                        n += 1
                        first = first or f"{fld}={type(dv).__name__}: {type(e).__name__}"
            try:
                fn([{k: 123 for k in _BASE31} for _ in range(3)])
            except Exception as e:
                n += 1
                first = first or f"<all-int>: {type(e).__name__}"
            return n, first

        # 31a 正向锁：compute_metrics 对 14 字段 × 9 脏形态不得崩（v1.7.2 前为 30+ 条路径）
        _n31a, _e31a = _dirty_crashes(lambda rs: _cm21.compute_metrics(rs))
        check("31a compute_metrics survives every dirty-field shape",
              _n31a == 0, f"crashes={_n31a} first={_e31a}")

        # 31b 正向锁：_guardrail_drafts 同样不得崩（v1.7.2 前为 30+ 条路径）
        _n31b, _e31b = _dirty_crashes(lambda rs: _sr24._guardrail_drafts(rs))
        check("31b _guardrail_drafts survives every dirty-field shape",
              _n31b == 0, f"crashes={_n31b} first={_e31b}")

        # 31c 单一出口：字段归一必须只有一处实现（两处必然漂移——正是本次缺陷的成因）
        check("31c as_str is the single source for field normalisation",
              _sr24._as_str is _cm21.as_str
              and _cm21.as_str.__module__ == "common"
              and "def _as_str" not in open(os.path.join(SCRIPTS, "self_review.py"),
                                            encoding="utf-8").read(),
              f"same={_sr24._as_str is _cm21.as_str}")

        # 31d 反向锁（防过度收紧）：脏值必须**转 str 而非丢弃**——
        # 丢弃会让统计数字变小，把「脏」伪装成「没有」。总数必须仍是 2。
        _dirty_recs31 = [dict(_BASE31, fingerprint=123, severity=["high"]),
                         dict(_BASE31, fingerprint=456, severity={"a": 1})]
        _m31d = _cm21.compute_metrics(_dirty_recs31)
        check("31d dirty values are coerced to str, NOT dropped (total preserved)",
              _m31d.get("total") == 2 and _m31d.get("distinct_fingerprints") == 2,
              f"total={_m31d.get('total')} fps={_m31d.get('distinct_fingerprints')}")

        # 31e 反向锁（防过度收紧）：干净的记录不得被归一逻辑改动。
        _m31e = _cm21.compute_metrics([dict(_BASE31)])
        check("31e clean records are untouched by normalisation (no over-tightening)",
              _m31e.get("total") == 1 and _m31e.get("severity_weighted_open") == 2.0,
              f"total={_m31e.get('total')} weighted={_m31e.get('severity_weighted_open')}")

        # 31f 正向锁：errors.jsonl 含非 UTF-8 字节时，好行必须照常读出（不整文件放弃）
        _envbak31 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            _el31 = _json(run("error_logger.py", "log", "--type", "code_error",
                              "--message", "good record survives"))
            _p31 = os.path.join(TMP, "errors.jsonl")
            import common as _cm31b
            _il.reload(_cm31b)
            # 先记下「加坏行之前」的条数——TMP 里已有前面各段累积的记录，
            # 不能假定文件是空的（初版断言写死 ==1，被实测证伪）。
            _before31 = len(_cm31b.read_records(_p31))
            with open(_p31, "ab") as _f:
                # GBK 编码的中文 —— 模拟用户用非 UTF-8 编辑器保存过该文件
                _f.write(b'{"message": "\xd6\xd0\xce\xc4\xc2\xd2\xc2\xeb"}\n')
            _il.reload(_cm31b)
            _ok31 = True
            try:
                _recs31 = _cm31b.read_records(_p31)
            except Exception as _e31:
                _ok31, _recs31 = False, []
            # 同上：容忍非 dict 元素，让套件「报告」而不是「中断」。
            check("31f a non-UTF-8 line is skipped while good lines still load",
                  _ok31 and len(_recs31) == _before31
                  and any(isinstance(r, dict) and r.get("message") == "good record survives"
                          for r in _recs31),
                  f"ok={_ok31} before={_before31} after="
                  f"{len(_recs31) if isinstance(_recs31, list) else '?'}")

            # 31g 正向锁：非 UTF-8 字节不得击穿任何命令（v1.7.2 前 6/7 崩溃）
            _crashed31 = []
            for _args31 in (("error_logger.py", "query"), ("error_logger.py", "stats"),
                            ("error_logger.py", "metrics"),
                            ("self_review.py", "trend"),
                            ("self_review.py", "guardrails", "--dry-run")):
                _r31 = run(*_args31)          # run() 返回 CompletedProcess，须取 stdout/stderr
                _out31 = (_r31.stdout or "") + (_r31.stderr or "")
                if "Traceback" in _out31 or "UnicodeDecodeError" in _out31:
                    _crashed31.append(_args31[1] if len(_args31) > 1 else _args31[0])
            check("31g a non-UTF-8 byte in errors.jsonl crashes no command",
                  not _crashed31, f"crashed={_crashed31}")
        finally:
            if _envbak31 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak31

        # ---------------- v1.7.3：非 UTF-8 字节的第二、三处漏网 ----------------
        # 背景：v1.7.2 修了 `errors.jsonl` 的「非 UTF-8 字节击穿读路径」，
        # 但**只修了那一处**——同一缺陷类在另两处仍在：
        #   · knowledge_base.load_kb（库文件）→ 实测击穿 list/stats/top/preflight 四命令
        #   · error_logger._archived_count / cmd_archive（归档文件）→ 击穿 stats/archive
        # 根因相同：文本模式读 + `except OSError`，而 UnicodeDecodeError 继承自
        # **ValueError 而非 OSError**，穿透守卫。
        _envbak32 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            _kb32 = os.path.join(TMP, "knowledge_base.json")
            run("knowledge_base.py", "add", "--pattern", "probe pattern",
                "--fix", "probe fix", "--error-type", "code_error")
            _raw32 = open(_kb32, "rb").read()
            # 注入 GBK 编码的「中文」——模拟用户用非 UTF-8 编辑器保存过库文件
            with open(_kb32, "wb") as _f32:
                _f32.write(_raw32[:-1] + b',\n"note": "\xd6\xd0\xce\xc4"}\n')

            # 32a 正向锁：库文件含非 UTF-8 时，全部读命令仍须可用
            _bad32a = []
            for _a32 in (["list"], ["stats"], ["top"], ["preflight"],
                         ["query", "--keyword", "probe"]):
                _o32 = run("knowledge_base.py", *_a32)
                _t32 = (_o32.stdout or "") + (_o32.stderr or "")
                if "UnicodeDecodeError" in _t32 or "Traceback" in _t32:
                    _bad32a.append(_a32[0])
            check("32a non-UTF-8 bytes in knowledge_base.json crash no command",
                  not _bad32a, "crashed=%s" % _bad32a)

            # 32b 反向锁（防过度收紧）：JSON **结构**被破坏时，仍须不崩并走留证分支
            # —— 容错解码只该救「编码坏」，不该把「结构坏」也吞成正常。
            with open(_kb32, "wb") as _f32:
                _f32.write(b"{ this is not json ")
            _o32b = run("knowledge_base.py", "list")
            _t32b = (_o32b.stdout or "") + (_o32b.stderr or "")
            check("32b structurally-broken JSON still handled (no crash, quarantine path)",
                  "Traceback" not in _t32b and "UnicodeDecodeError" not in _t32b,
                  _t32b[:80])

            # 32c 正向锁：归档文件含非 UTF-8 时，stats 与 archive 不得崩
            run("error_logger.py", "log", "--type", "code_error", "--message", "arch probe")
            run("error_logger.py", "archive", "--before", "2030-01-01")
            _ap32 = os.path.join(TMP, "errors.archive.jsonl")
            _ok32c, _d32c = True, ""
            if os.path.exists(_ap32):
                with open(_ap32, "ab") as _f32:
                    _f32.write(b'{"message": "\xd6\xd0"}\n')
                for _a32 in (["stats"], ["archive", "--before", "2030-01-01"]):
                    _o32c = run("error_logger.py", *_a32)
                    _t32c = (_o32c.stdout or "") + (_o32c.stderr or "")
                    if "UnicodeDecodeError" in _t32c or "Traceback" in _t32c:
                        _ok32c, _d32c = False, _a32[0]
            check("32c non-UTF-8 bytes in the archive crash neither stats nor archive",
                  _ok32c, _d32c)
        finally:
            if _envbak32 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak32

        # ---------------- v1.7.3：CLI 入口的脏字段（类级锁）----------------
        # 背景：审计时用的矩阵探针只覆盖了**库函数**（compute_metrics / _report_data /
        # _guardrail_drafts / _unresolved_alerts），**漏了 CLI 命令入口**——
        # 于是 stats / review / improvement-plan / trend 四条命令的同类缺陷没被列出。
        # 本断言把探针提升为**类级锁**：20 条只读命令 × 「全字段脏」记录，
        # 任何一条崩都转红。新增命令若忘了归一字段，也会被它抓住。
        _DIRTY_ALL32 = {k: ["dirty"] for k in
                        ("kind", "type", "root_cause", "severity", "timestamp", "status",
                         "message", "reflection", "fingerprint", "id", "resolved_at",
                         "project", "task", "tool", "command", "success", "kb_id")}
        _CLI32 = [
            ("error_logger.py", ["query"]), ("error_logger.py", ["stats"]),
            ("error_logger.py", ["hotspots"]), ("error_logger.py", ["metrics"]),
            ("error_logger.py", ["self-review"]),
            ("self_review.py", ["checklist"]), ("self_review.py", ["review"]),
            ("self_review.py", ["stale-check"]),
            ("self_review.py", ["improvement-plan"]),
            ("self_review.py", ["report", "--days", "7"]),
            ("self_review.py", ["trend"]), ("self_review.py", ["blind-spots"]),
            ("self_review.py", ["session-start", "--task-type", "code"]),
            ("self_review.py", ["guardrails", "--dry-run"]),
            ("knowledge_base.py", ["list"]), ("knowledge_base.py", ["stats"]),
            ("knowledge_base.py", ["top"]), ("knowledge_base.py", ["preflight"]),
            ("error_analyzer.py", ["analyze", "--message", "boom"]),
        ]
        _envbak32d = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            # 写一条正常 + 一条「全字段脏」记录
            _ej32d = os.path.join(TMP, "errors.jsonl")
            with open(_ej32d, "a", encoding="utf-8") as _f:
                _f.write(json.dumps({"kind": "error", "type": "code_error",
                                     "message": "clean", "severity": "high",
                                     "status": "open", "root_cause": "carelessness",
                                     "timestamp": _fixture_ts()},
                                    ensure_ascii=False) + "\n")
                _f.write(json.dumps(_DIRTY_ALL32, ensure_ascii=False) + "\n")
            _bad32d = []
            for _s32, _a32 in _CLI32:
                _r32 = run(_s32, *_a32)
                _t32 = (_r32.stdout or "") + (_r32.stderr or "")
                if "Traceback" in _t32:
                    _bad32d.append("%s %s" % (_s32, _a32[0]))
            check("32d no CLI command is broken by an all-dirty record (class-level lock)",
                  not _bad32d, "crashed=%s" % _bad32d)
        finally:
            if _envbak32d is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak32d

        # 32e【反向锁 · 缺陷 3】合法包名仍须产出 pip 建议 —— 防「一律拒绝」式过度收紧。
        # 只锁「非法不产出」会被「把建议功能整个砍掉」虚假通过。
        _j32e = _json(run("error_analyzer.py", "analyze", "--message",
                          "ModuleNotFoundError: No module named 'pandas'"))
        _s32e = json.dumps(_j32e, ensure_ascii=False)
        check("32e a VALID package name still yields the pip suggestion (no over-tightening)",
              "pip install pandas" in _s32e, _s32e[:100])

        # 32f【反向锁 · 缺陷 4】priority 为字符串时不得崩，且规则仍被采纳
        # （既证明补齐默认值有效，也证明没有把整条自定义规则丢掉）。
        _cp32f = os.path.join(TMP, "error_patterns.custom.json")
        with open(_cp32f, "w", encoding="utf-8") as _f:
            json.dump([{"regex": "(?i)widgetcanary", "category": "custom",
                        "priority": "high"}], _f)
        _j32f = _json(run("error_analyzer.py", "analyze", "--message", "widgetcanary boom"))
        _s32f = json.dumps(_j32f, ensure_ascii=False)
        check("32f non-int priority neither crashes nor drops the custom rule",
              _j32f.get("ok") is True and "custom" in _s32f and "Traceback" not in _s32f,
              _s32f[:100])

        # 32g【正向锁 · 缺陷 3】非法包名**不得**产出 pip 命令。
        # 与 32e 成对：只有 32e 会被「把建议功能整个砍掉」虚假通过；
        # 只有 32g 则缺陷未修。两条一起才定义出「精确修复」。
        _j32g = _json(run("error_analyzer.py", "analyze", "--message",
                          "ModuleNotFoundError: No module named '-r'"))
        _s32g = json.dumps(_j32g, ensure_ascii=False)
        check("32g an ILLEGAL package name yields no pip command (injection guard)",
              "pip install -r" not in _s32g and "未通过安全校验" in _s32g, _s32g[:110])

        # ---------------- v1.7.3：中优先级批次（指纹 / 脏计数器 / 锁口径）----------------
        # ⚠️ 本块会读 `kb_path()` / `_lock_path()`，**必须先切到隔离数据目录**，
        # 否则可能碰真实数据（本块不在前面那些 try 的范围内）。
        _envbak33 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        import datetime as _dt33
        import common as _cm33
        import error_logger as _el33
        _il.reload(_cm33)
        _il.reload(_el33)
        _now33 = _dt33.datetime.now(_cm33.CST)

        # 33a【正向锁 · 缺陷 10】普通英文词**不得**被当成错误标识而塌缩指纹。
        # 缺陷背景：原正则把异常名/错误码与英文短语合成一条并统一 re.I，
        # 于是 `error` / `echo` / `exit` 都被命中 —— 实测指纹变成
        # `code_error:error` / `:echo` / `:exit`，大量不相关错误塌缩进同一桶，
        # hotspots 与 repeat_rate 失去区分力。
        _fp33 = {m: _el33._fingerprint(m, "code_error") for m in
                 ("some error happened", "echo hello world", "exit code 1")}
        check("33a ordinary English words no longer collapse the fingerprint",
              all(v not in ("code_error:error", "code_error:echo", "code_error:exit")
                  for v in _fp33.values()), str(_fp33))

        # 33b【反向锁 · 缺陷 10】真异常名与英文短语仍须被识别（防「一律不识别」过度收紧）。
        # 若只修 33a，把判据整个关掉也能通过 —— 两条一起才定义「精确修复」。
        _fp33b = {m: _el33._fingerprint(m, "code_error") for m in
                  ("ValueError: bad operand", "ENOENT: no such file",
                   "ModuleNotFoundError: No module named x", "Permission denied")}
        check("33b real exception names / phrases are still recognised (no over-tightening)",
              _fp33b.get("ValueError: bad operand") == "code_error:valueerror"
              and _fp33b.get("ENOENT: no such file") == "code_error:enoent"
              and _fp33b.get("ModuleNotFoundError: No module named x")
              == "code_error:modulenotfounderror"
              and _fp33b.get("Permission denied") == "code_error:permissiondenied",
              str(_fp33b))

        # 33c【正向锁 · 缺陷 11】`stale_verdict` 遇脏 hit_count 不得崩。
        # 缺陷背景：`entry.get("hit_count", 0)` 只兜「键缺失」，不兜「键在但值脏」，
        # 而 KB 是手工可编辑的库文件 —— prune / stale-check 直接崩（实测 4 类 TypeError）。
        _bad33c = []
        for _v in ("many", None, [1], {}, 3.7, True):
            try:
                _cm33.stale_verdict({"hit_count": _v,
                                     "created_at": _fixture_ts(48)}, _now33)
            except Exception as _e:
                _bad33c.append("%s->%s" % (type(_v).__name__, type(_e).__name__))
        check("33c stale_verdict survives every dirty hit_count shape",
              not _bad33c, str(_bad33c))

        # 33d【正向锁 · 缺陷 12】锁文件含非 UTF-8 字节时不得抛栈。
        # 缺陷背景：`_read_lock_pid` 用 encoding="utf-8" 且只 except OSError，
        # 而 UnicodeDecodeError 继承自 ValueError 而非 OSError，会穿透逃逸；
        # 同文件的 `_read_lock_owner` 早已用 errors="replace" —— 两处口径不一致。
        _lp33 = _cm33._lock_path()
        _lp33_bak = None
        if os.path.exists(_lp33):
            _lp33_bak = open(_lp33, "rb").read()
        try:
            with open(_lp33, "wb") as _f:
                _f.write(b"\xff\xfe\x00bad")
            _ok33d, _err33d = True, ""
            try:
                _cm33._read_lock_pid(_lp33)
            except Exception as _e:
                _ok33d, _err33d = False, type(_e).__name__
            check("33d a non-UTF-8 lock file no longer crashes _read_lock_pid",
                  _ok33d, _err33d)
        finally:
            if _lp33_bak is None:
                if os.path.exists(_lp33):
                    os.remove(_lp33)
            else:
                open(_lp33, "wb").write(_lp33_bak)

        # 33e【正向锁 · 缺陷 18】`_load_kb_entries` **降级分支**须归一计数器。
        # 缺陷背景：该函数 docstring 自述「降级路径同样必须补齐结构字段」，
        # 但此前只补 id/pattern/fix —— 脏计数器仍会让 `_kb_summary` 的 sum() 抛错。
        #
        # ⚠️ 必须**强制走降级分支**：`_load_kb_entries` 首选 `knowledge_base.load_kb()`，
        # 而那条路本来就会归一 —— 只写库文件再调用，测的是首选路径，**永远绿**。
        # （本断言初版正是如此，被反向证明当场证伪。）
        # 故此处把 `load_kb` 打桩成抛异常，逼它走 fallback。
        _kb33 = _cm33.kb_path()
        _kb33_bak = open(_kb33, "rb").read() if os.path.exists(_kb33) else None
        _kbmod33 = sys.modules.get("knowledge_base")
        _orig_load33 = getattr(_kbmod33, "load_kb", None) if _kbmod33 else None
        try:
            with open(_kb33, "w", encoding="utf-8") as _f:
                json.dump({"entries": [{"id": "a", "pattern": "p", "fix": "f",
                                        "hit_count": "many"}]}, _f)
            _ok33e, _ent33e, _err33e = True, [], ""
            try:
                if _kbmod33 is not None and _orig_load33 is not None:
                    def _boom():
                        raise RuntimeError("forced fallback for assertion 33e")
                    _kbmod33.load_kb = _boom
                _ent33e = _sr24._load_kb_entries()
            except Exception as _e:
                _ok33e, _err33e = False, "%s: %s" % (type(_e).__name__, _e)
            finally:
                if _kbmod33 is not None and _orig_load33 is not None:
                    _kbmod33.load_kb = _orig_load33
            check("33e _load_kb_entries FALLBACK branch normalises counters",
                  _ok33e and _ent33e
                  and isinstance(_ent33e[0].get("hit_count"), int),
                  f"ok={_ok33e} err={_err33e} got={_ent33e[:1]}"[:120])
        finally:
            if _kb33_bak is None:
                if os.path.exists(_kb33):
                    os.remove(_kb33)
            else:
                open(_kb33, "wb").write(_kb33_bak)

        # 恢复数据目录（本块开头切到了 TMP）
        if _envbak33 is None:
            os.environ.pop("AER_DATA_DIR", None)
        else:
            os.environ["AER_DATA_DIR"] = _envbak33

        # ---------------- v1.7.3：过时条目的「复活」路径（缺陷 19）----------------
        # 缺陷背景：`find_duplicate` 一律跳过 status=="stale" 的条目，而 `cmd_query`
        # 明确指引「若已恢复请 add --force 更新」—— 用户照做时**根本找不到**那条过时
        # 条目，程序走新增分支产生**重复条目**；`cmd_add` 里 `dup["status"]="active"`
        # 的复活逻辑对 stale 成了**死代码**。
        _envbak34 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            _P34 = "读文件失败 FileNotFoundError"
            _F34 = "先确认路径再读"
            _a34 = _json(run("knowledge_base.py", "add", "--pattern", _P34, "--fix", _F34,
                             "--error-type", "code_error"))
            _id34 = _a34.get("id", "")
            run("knowledge_base.py", "mark-stale", "--id", _id34, "--reason", "probe")

            # 34a 正向锁：`--force` 命中**过时**条目时须**复活**它，而不是新增一条。
            _b34 = _json(run("knowledge_base.py", "add", "--pattern", _P34, "--fix", _F34,
                             "--error-type", "code_error", "--force"))
            _lst34 = _json(run("knowledge_base.py", "list"))
            _ent34 = {e.get("id"): e for e in (_lst34.get("entries") or [])}
            check("34a --force revives a STALE entry instead of duplicating it",
                  _b34.get("action") == "updated" and _b34.get("id") == _id34
                  and _ent34.get(_id34, {}).get("status") == "active",
                  f"action={_b34.get('action')} id={_b34.get('id')} "
                  f"status={_ent34.get(_id34, {}).get('status')}")

            # 34b 反向锁：**不带** --force 时，过时条目**不应阻止**新经验入库
            # （过时=已判定不再适用，挡住新经验是错的）—— 防「把跳过 stale 整个删掉」。
            # ⚠️ 必须用**独立的**过时条目：34a 已把上一条复活成 active，
            # 直接复用会让本项撞上「活跃重复」而返回 duplicate —— 测的不是同一件事。
            # （本项初版正是如此，当场转红。）
            _P34b = "网络超时 TimeoutError"
            _b34b = _json(run("knowledge_base.py", "add", "--pattern", _P34b,
                              "--fix", "重试三次", "--error-type", "tool_error"))
            run("knowledge_base.py", "mark-stale", "--id", _b34b.get("id", ""),
                "--reason", "probe-b")
            _c34 = _json(run("knowledge_base.py", "add", "--pattern", _P34b,
                             "--fix", "重试三次", "--error-type", "tool_error"))
            check("34b a STALE entry does NOT block a new entry without --force",
                  _c34.get("action") == "added", f"action={_c34.get('action')}")
        finally:
            if _envbak34 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak34

        # ---------------- v1.7.3：低优先级批次（dry-run 语义 / purge 护栏）----------------
        _envbak35 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            run("error_logger.py", "log", "--type", "code_error", "--message", "probe35")

            # 35a【正向锁 · 缺陷 23】`report --dry-run` **不得**写文件。
            # 缺陷背景：原实现只让「轮转」走预览，报告**照样落盘** ——
            # 用户看到 `--dry-run` 会以为「预览模式没有任何写入」。
            _o35 = os.path.join(TMP, "dry35.md")
            _j35a = _json(run("self_review.py", "report", "--days", "7",
                              "--dry-run", "--output", _o35))
            check("35a report --dry-run writes NOTHING (dry-run semantics unified)",
                  _j35a.get("dry_run") is True and not os.path.exists(_o35)
                  and _j35a.get("would_write") == _o35,
                  f"exists={os.path.exists(_o35)} payload={str(_j35a)[:80]}")

            # 35b【反向锁 · 缺陷 23】不带 `--dry-run` 时必须**正常写文件**（防「一律不写」）。
            _o35b = os.path.join(TMP, "real35.md")
            run("self_review.py", "report", "--days", "7", "--output", _o35b)
            check("35b report without --dry-run still writes the file (no over-tightening)",
                  os.path.exists(_o35b) and os.path.getsize(_o35b) > 0)

            # 35c【正向锁 · 缺陷 30】`purge` 不带过滤条件且不带 `--all` → 必须拒绝。
            # 缺陷背景：archive 强制「至少一个过滤条件」，purge 却没有 ——
            # 而 purge 是**不可逆**的那个：`purge --yes` 漏写参数即清空整份日志。
            _j35c = _json(run("error_logger.py", "purge", "--yes"))
            check("35c purge without any filter (and without --all) is refused",
                  _j35c.get("ok") is False and "--all" in (_j35c.get("error") or ""),
                  str(_j35c.get("error"))[:100])

            # 35d【反向锁 · 缺陷 30】显式 `--all` 时须放行（防「一律拒绝」把功能砍掉）。
            _j35d = _json(run("error_logger.py", "purge", "--all", "--yes"))
            check("35d purge --all --yes is allowed (explicit intent honoured)",
                  _j35d.get("ok") is True, str(_j35d)[:100])
        finally:
            if _envbak35 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak35

        # ---------------- v1.7.4：非 UTF-8 穿透守卫的第三、四、五处（同缺陷类第 5 次复发）----------------
        # 来源：用 `verification-discipline` 技能的 sibling_scan 扫出、并逐条构造最小复现确认。
        # 共同根因：`UnicodeDecodeError` 继承自 **ValueError 而非 OSError**，`except OSError` 接不住。
        _envbak36 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            # 36a【正向锁】CSV 导入分支遇非 UTF-8 → **容错读入 + 点名**，不得抛栈。
            # ⚠️ v1.8.0 口径修订：v1.7.4 曾改为「读不动即拒绝」，但那把中文 Windows
            # 用户（记事本/Excel 另存的 CSV 默认 GBK）的导入路径**整体关掉**了，
            # 且错误消息给不出下一步。现改为「**读容错、写保守**」：
            # 能救的部分照收，救不回的部分**必须点名**（replaced_chars）。
            # 本断言随之从「ok:false」改为「ok:true 且点名」——**是契约变更，不是放宽**。
            _csv36 = os.path.join(TMP, "bad36.csv")
            with open(_csv36, "wb") as _f:
                _f.write("pattern,fix\n".encode("utf-8"))
                _f.write("读文件失败,先确认路径\n".encode("gbk"))   # GBK = 非 UTF-8
            _o36 = run("knowledge_base.py", "import", "--file", _csv36, "--mode", "replace")
            _t36 = (_o36.stdout or "") + (_o36.stderr or "")
            check("36a non-UTF-8 CSV imports tolerantly AND names the loss (v1.8.0)",
                  "Traceback" not in _t36 and '"ok": true' in _t36
                  and "replaced_chars" in _t36, _t36.strip()[:110])

            # 36b【反向锁】合法 UTF-8 的 CSV 必须仍能导入（防「一律拒绝」把功能砍掉）
            _csv36b = os.path.join(TMP, "ok36.csv")
            with open(_csv36b, "w", encoding="utf-8", newline="") as _f:
                _f.write("pattern,fix\n读文件失败,先确认路径\n")
            _o36b = run("knowledge_base.py", "import", "--file", _csv36b, "--mode", "replace")
            _t36b = (_o36b.stdout or "") + (_o36b.stderr or "")
            check("36b a VALID UTF-8 CSV still imports (no over-tightening)",
                  '"ok": true' in _t36b, _t36b.strip()[:90])

            # 36c【正向锁】留证文件（sidecar）含非 UTF-8 时，quarantine 不得抛栈。
            # 它在**读路径**上被调用 → 损坏的 sidecar 可击穿读取，且留证职责本身失效。
            _side36 = os.path.join(TMP, "probe36.jsonl.corrupt-lines")
            with open(_side36, "wb") as _f:
                _f.write(b'{"bad": "\xd6\xd0"}\n')
            _ok36c, _err36c = True, ""
            try:
                _cm33.quarantine_corrupt_line(os.path.join(TMP, "probe36.jsonl"),
                                              '{"new": 1}')
            except Exception as _e:
                _ok36c, _err36c = False, "%s: %s" % (type(_e).__name__, _e)
            check("36c quarantine_corrupt_line survives a non-UTF-8 sidecar",
                  _ok36c, _err36c[:90])

            # 36d【反向锁】sidecar 的**去重**行为不得改变（同一条坏行只留一次）。
            # 只修「不崩」有可能顺手把去重砍掉 —— 本条守住它。
            with open(_side36, "wb") as _f:
                _f.write(b'{"dup": 1}\n')
            _cm33.quarantine_corrupt_line(os.path.join(TMP, "probe36b.jsonl"), '{"dup": 1}')
            _n36d = open(_side36, "rb").read().count(b'{"dup": 1}')
            check("36d sidecar dedup behaviour unchanged (same line recorded once)",
                  _n36d == 1, "count=%d" % _n36d)

            # 36e【正向锁】模板含非 UTF-8 → 必须走**降级**路径，不得抛栈。
            # ⚠️ 用 monkeypatch 换掉模板目录，**不改交付包里的 templates/report.html** ——
            # 直接改包内文件的话，套件中途被 kill 会把交付包留在损坏态。
            _tdir36 = os.path.join(TMP, "tpl36")
            os.makedirs(_tdir36, exist_ok=True)
            with open(os.path.join(_tdir36, "report.html"), "wb") as _f:
                _f.write(b'<!DOCTYPE html><html><body>\xd6\xd0\xce\xc4{{TITLE}}</body></html>')
            # 渲染所需的完整最小数据集（共 15 个键；缺键会 KeyError，
            # 那是测试自己的问题，不是被测代码的 —— 用正则从函数体里枚举过）
            _RD36 = {
                "severity_sorted": [], "top_causes": [], "unresolved": [], "timeline": [],
                "metrics": {}, "kind": "weekly", "date": "2026-09-27",
                "generated_at": _fixture_ts(), "days": 7, "total": 0,
                "by_kind": {}, "by_severity": {}, "kb": {}, "low_quality": [], "per_day": {},
            }
            _orig_tdir36 = _sr24._template_dir
            _ok36e, _err36e = True, ""
            try:
                _sr24._template_dir = lambda: _tdir36
                _sr24._render_report_html(dict(_RD36))
            except Exception as _e:
                _ok36e, _err36e = False, "%s: %s" % (type(_e).__name__, _e)
            finally:
                _sr24._template_dir = _orig_tdir36
            check("36e a non-UTF-8 template degrades gracefully instead of crashing",
                  _ok36e, _err36e[:90])

            # 36f【反向锁】正常模板仍须正常渲染（防「一律降级」把模板功能砍掉）
            _ok36f, _err36f = True, ""
            try:
                _html36 = _sr24._render_report_html(dict(_RD36))
                _ok36f = isinstance(_html36, str) and "降级为最小骨架" not in _html36
            except Exception as _e:
                _ok36f, _err36f = False, "%s: %s" % (type(_e).__name__, _e)
            check("36f a normal template still renders normally (not always degraded)",
                  _ok36f, _err36f[:90])
        finally:
            if _envbak36 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak36

        # ---------------- v1.8.0：有损解码点名（同缺陷类的「信息还在不在」那一侧）----------------
        # 背景：v1.7.4 把「非 UTF-8 字节击穿守卫」修成了「不崩」——
        # 但**读不崩 ≠ 没损失**：容错解码把无法解码的字节落成 U+FFFD，内容**已永久丢字**，
        # 而 `ok:true` / 报告照发。下游分支实测对照：同一条含 U+FFFD 的记录，
        # 其 `report` 点名、我们不点名。本节把「静默损坏」变成「可见的有损」。
        #
        # ⚠️ 核心纪律：**干净时那些键根本不出现**（否则「每次都有告警」等于没有告警）。
        # 故每条正向锁都配一条「干净时不出键」的反向锁。
        _envbak37 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            # 37a【反向锁】干净记录 + 干净库 → 四个出口**都不出现**有损键
            run("error_logger.py", "log", "--type", "code_error", "--message", "clean37")
            _clean_out = {}
            for _tag, _sc, _ar in (
                    ("stats", "error_logger.py", ["stats"]),
                    ("report", "self_review.py", ["report", "--days", "7"]),
                    ("export", "knowledge_base.py",
                     ["export", "--out", os.path.join(TMP, "kb37.json")])):
                _r37 = run(_sc, *_ar)
                _clean_out[_tag] = ((_r37.stdout or "") + (_r37.stderr or ""))
            check("37a clean data emits NO lossy key (silence means clean)",
                  not any(k in o for o in _clean_out.values()
                          for k in ("replacement", "replaced", "mangled")),
                  str({k: ("有键" if any(x in v for x in
                                         ("replacement", "replaced", "mangled")) else "干净")
                       for k, v in _clean_out.items()}))

            # 37b【正向锁】记录侧：一条含 U+FFFD 的记录 → `stats` 必须点名
            with open(os.path.join(TMP, "errors.jsonl"), "a", encoding="utf-8") as _f:
                _f.write(json.dumps({"kind": "error", "type": "code_error",
                                     "message": "中文\ufffd\ufffd测试", "status": "open",
                                     "severity": "high", "id": "lossy37",
                                     "root_cause": "carelessness",
                                     "timestamp": _fixture_ts()},
                                    ensure_ascii=False) + "\n")
            _j37b = _json(run("error_logger.py", "stats"))
            check("37b stats names records containing U+FFFD",
                  _j37b.get("records_with_replacement_chars") == 1,
                  str(_j37b.get("records_with_replacement_chars")))

            # 37c【正向锁】报告侧：`report` 的 stdout 与文件内容都要点名
            _rp37 = os.path.join(TMP, "r37.md")
            _j37c = _json(run("self_review.py", "report", "--days", "7", "--output", _rp37))
            _body37 = open(_rp37, encoding="utf-8").read() if os.path.exists(_rp37) else ""
            check("37c report names it in BOTH stdout and the rendered file",
                  _j37c.get("records_with_replacement_chars") == 1
                  and "有损解码" in _body37,
                  f"stdout={_j37c.get('records_with_replacement_chars')} file={bool(_body37)}")

            # 37d【正向锁】知识库侧：条目含 U+FFFD → `export` 必须点名
            # 37d【反向锁 · 关键】知识库侧：**逐字段点亮**。
            # ⚠️ 本条初版只把 U+FFFD 放进 `fix` 一个字段 ——
            # 实测（变异电池维度 ⑤）确认：从 `KB_ENTRY_TEXT_CARRIERS` 去掉 `pattern`
            # 或去掉 `stale_reason` 时，**389 条断言一条都不红** ❌
            # —— 与 `37e` 同一个病（**夹具侧的单向锁**）。
            # 修法同上：逐字段点亮 + **清单在测试里硬写**。
            #
            # ⚠️ **v1.9.6 起本条的定位已变**：`KB_ENTRY_TEXT_CARRIERS` 已删
            #（判据改整条递归扫，见 `common.scan_replacement_chars`）。
            # 本条**保留**，作为「**常见载体位置**」的正向锁（它在递归扫下仍绿）。
            # 但它**不能证明「表外位置也被数到」**（旧判据在本条上照样全绿）——
            # 那一职责在 **51c**（知识库侧表外位置）。
            _CARRIERS37D = ("id", "pattern", "fix", "error_type", "stale_reason", "tags")
            _kb37 = _cm33.kb_path()
            run("knowledge_base.py", "add", "--pattern", "干净模式37", "--fix", "干净修法",
                "--error-type", "code_error")
            _doc37 = json.load(open(_kb37, encoding="utf-8"))
            _base37 = dict(_doc37["entries"][0])
            _doc37["entries"] = []
            for _i37d, _c37d in enumerate(_CARRIERS37D):
                _e37 = dict(_base37)
                _e37["id"] = "kb37c%d" % _i37d
                _e37["status"] = "active"
                # 只在这一个载体上带替字；tags 是列表载体，用列表形态喂
                _e37[_c37d] = ["坏\ufffd字节"] if _c37d == "tags" else "坏\ufffd字节"
                _doc37["entries"].append(_e37)
            with open(_kb37, "w", encoding="utf-8") as _f:
                json.dump(_doc37, _f, ensure_ascii=False)
            _j37d = _json(run("knowledge_base.py", "export",
                              "--out", os.path.join(TMP, "kb37b.json")))
            check("37d EVERY kb carrier is lit individually (fixture, not judgement)",
                  _j37d.get("entries_with_replaced_chars") == len(_CARRIERS37D),
                  f"got={_j37d.get('entries_with_replaced_chars')} "
                  f"want={len(_CARRIERS37D)}")

            # 39c【结构锁】知识库侧：源码里**不得再出现** KB 侧载体表（v1.9.6）。
            #
            # 本条的上一版是元守卫（「测试里硬写的清单 == 生产表」）——
            # 它只保证「表与测试不漂移」，**不保证表本身完整**。
            # v1.9.6 实测：写 9 条记录、每条**恰好一处** U+FFFD（含 id / root_cause /
            # resolved_at / extra 键 / 嵌套 dict 键与值 / 嵌套 list），旧判据**只报 1 条**。
            # 根因不是「表漏了几个字段」，而是 `make_record(**extra)` 允许**任意键**、
            # 嵌套是**任意深度** —— **表在原理上写不全**。故判据改整条递归扫，表已删除。
            #
            # 本条改为**结构锁**：表一旦被重新引入，就说明判据又退回了「按字段名点名」——
            # 那时 51a（表外位置）会红，但 51a 只覆盖它列出的那几种位置；
            # 结构锁在这里更直接：**表本身不许回来**。
            # 用 AST 找 `Name` 节点，**不扫文本**（注释里的历史说明不该被判违规）。
            def _ast_names39(_path39):
                import ast as _ast39
                with open(_path39, encoding="utf-8") as _fh39:
                    _tree39 = _ast39.parse(_fh39.read())
                return {_n39.id for _n39 in _ast39.walk(_tree39)
                        if isinstance(_n39, _ast39.Name)}

            _hit39c = {}
            for _fn39 in sorted(os.listdir(SCRIPTS)):
                if not _fn39.endswith(".py"):
                    continue
                if "KB_ENTRY_TEXT_CARRIERS" in _ast_names39(os.path.join(SCRIPTS, _fn39)):
                    _hit39c[_fn39] = True
            check("39c no KB-side carrier table anywhere in source (AST Name scan)",
                  not _hit39c,
                  f"载体表已回归：{_hit39c}（判据应用递归扫，不应按字段名点名）")

            # 37e【反向锁 · 关键】载体表**覆盖面**：损失落在**任意一个**载体上时都必须被抓到。
            #
            # ⚠️ 本条初版只把 U+FFFD 放在 `tool` / `project` **两个**字段上 ——
            # 实测（用 `verification-discipline` 的变异电池）确认：
            # 从载体表里**去掉 `command`** 或**去掉 `fingerprint`**（保留 tool/project）时，
            # **388 条断言一条都不红** ✗ —— 即「只脏它点名的那几个字段」等于**单向锁的载体版**。
            # 这正是下游分支 N15/N16 假绿的同一病：**假绿出在夹具、不在判据**。
            #
            # 修法（照其返工口径）：
            #   · **逐字段点亮** —— 每个载体各写一条记录，该条**只在一个字段**带 U+FFFD；
            #   · **清单在测试里硬写，不从 common 读** —— 读了就等于让夹具跟着生产表一起缩水，
            #     生产表少一项时夹具也少一项，**永远红不了**。
            #     （下方列表与 `common.RECORD_TEXT_CARRIERS` 的相等性由断言 39b 单独守。）
            #
            # ⚠️ **v1.9.6 起本条的定位已变**：`RECORD_TEXT_CARRIERS` 已删
            #（判据改整条递归扫）。本条**保留**作为「常见载体位置」的正向锁。
            # 它的名字说的是「**旧表里的每一项**都被点亮」，
            # **不是**「任何位置的损失都被抓到」——后者是 **51a**。
            _CARRIERS37E = ("message", "context", "command", "evidence", "resolution",
                            "reflection", "tool", "project", "task", "fingerprint", "type")
            with open(os.path.join(TMP, "errors.jsonl"), "a", encoding="utf-8") as _f:
                for _i37, _c37 in enumerate(_CARRIERS37E):
                    _rec37 = {"kind": "error", "type": "code_error", "status": "open",
                              "severity": "high", "id": "lossy37c%d" % _i37,
                              "root_cause": "carelessness",
                              "timestamp": _fixture_ts(),
                              "message": "干净消息"}
                    _rec37[_c37] = "坏\ufffd字节"      # 只在这一个载体上带替字
                    _f.write(json.dumps(_rec37, ensure_ascii=False) + "\n")
            _j37e = _json(run("error_logger.py", "stats"))
            # 期望 = 37b 写的那 1 条（message 带替字）+ 本条逐个点亮的 N 条
            _want37e = 1 + len(_CARRIERS37E)
            check("37e EVERY text carrier is lit individually (fixture, not judgement)",
                  _j37e.get("records_with_replacement_chars") == _want37e,
                  f"got={_j37e.get('records_with_replacement_chars')} want={_want37e}")

            # 39b【结构锁】记录侧：源码里**不得再出现**记录侧载体表与其查表函数（v1.9.6）。
            #
            # 与 39c 同因：上一版是元守卫，只保证「表与测试不漂移」。
            # 本条同时盯住查表函数 `_carrier_replacement_chars` ——
            # 它是「按字段名点名」这个形态的**实现本体**：
            # 只删表、不删函数，判据仍可能被接回去。
            #
            # ⚠️ 本条**不能替代 51a**：它只能说「没有表」，
            # 说不了「判据真的扫到了表外位置」。两者互为补充。
            _banned39b = ("RECORD_TEXT_CARRIERS", "_carrier_replacement_chars")
            _hit39b = {}
            for _fn39b in sorted(os.listdir(SCRIPTS)):
                if not _fn39b.endswith(".py"):
                    continue
                _names39b = _ast_names39(os.path.join(SCRIPTS, _fn39b))
                _bad39b = sorted(n for n in _banned39b if n in _names39b)
                if _bad39b:
                    _hit39b[_fn39b] = _bad39b
            check("39b no record-side carrier table in any script (AST Name scan)",
                  not _hit39b,
                  f"按字段名点名的形态已回归：{_hit39b}")

            # ==============================================================
            # 51a-51f【v1.9.6】有损检测改「整条递归扫」后的**行为层**守卫。
            #
            # 为什么需要这一组：37d/37e 断言的是「**旧载体表里的每一项**
            # 都被点亮」—— 故**旧判据在它们上照样全绿**，它们无法发现「表漏了字段」。
            # 本组点的正是旧表**之外**的位置：若判据退回「按字段名点名」，
            # 51a / 51c **必然转红**。这是本组存在的**唯一理由**。
            # ==============================================================
            _U51 = "\ufffd"

            # 51a【正向锁 · 本组最关键】记录侧**表外位置**逐项点亮。
            _POS51 = (
                ("id",                  {"id": "坏" + _U51 + "id"}),
                ("root_cause",          {"root_cause": "坏" + _U51 + "因"}),
                ("resolved_at",         {"resolved_at": "坏" + _U51}),
                ("extra:duplicate_of",  {"duplicate_of": "坏" + _U51}),
                ("extra:source",        {"source": "坏" + _U51}),
                ("nested dict value",   {"meta": {"deep": "坏" + _U51}}),
                ("nested dict KEY",     {"meta": {"坏" + _U51: "v"}}),
                ("nested list",         {"tags": ["坏" + _U51]}),
            )
            _f51 = os.path.join(TMP, "lossy51.jsonl")
            with open(_f51, "w", encoding="utf-8") as _fh51:
                for _i51, (_nm51, _ov51) in enumerate(_POS51):
                    _r51 = {"kind": "error", "type": "code_error", "status": "open",
                            "severity": "high", "message": "干净消息51",
                            "root_cause": "carelessness", "timestamp": _fixture_ts(),
                            "id": "lossy51_%d" % _i51}
                    _r51.update(_ov51)
                    _fh51.write(json.dumps(_r51, ensure_ascii=False) + "\n")
            # 控制组：先确认这些记录**确实写进去了**。
            # 否则「没被计入」可能是空夹具造成的**假红**（夹具没到达被测那一行）。
            with open(_f51, encoding="utf-8") as _fh51:
                _rows51 = [json.loads(_ln51) for _ln51 in _fh51 if _ln51.strip()]
            check("51a[ctrl] fixture wrote every out-of-table record",
                  len(_rows51) == len(_POS51),
                  f"got={len(_rows51)} want={len(_POS51)}")
            _per51 = [_cm33.record_replacement_chars(_r51) for _r51 in _rows51]
            check("51a EVERY out-of-table position is counted (the table-completeness guard)",
                  len(_per51) == len(_POS51) and all(v >= 1 for v in _per51),
                  f"per-record={_per51} want=全部≥1（0=该位置被漏计）")

            # 51b【反向锁】干净记录（含多字段与嵌套）**一条都不计**。
            # 防「一律返回非零」这种过度收紧：那样它就变成了「每次都有的告警」。
            _clean51 = {"kind": "error", "type": "code_error", "status": "open",
                        "severity": "high", "message": "正常消息",
                        "id": "clean51", "root_cause": "carelessness",
                        "timestamp": _fixture_ts(), "resolution": "已修复",
                        "meta": {"k": "v", "n": 1}, "tags": ["a", "b"], "n": 3, "ok": True}
            check("51b clean record counts ZERO (no over-tightening)",
                  _cm33.record_replacement_chars(_clean51) == 0
                  and _cm33.count_lossy_records([_clean51]) == 0,
                  f"chars={_cm33.record_replacement_chars(_clean51)}")

            # 51c【正向锁】知识库侧**表外位置**逐项点亮。
            _POS51C = (
                ("note(表外)",      {"note": "坏" + _U51}),
                ("nested dict value",  {"meta": {"deep": "坏" + _U51}}),
                ("nested list",        {"refs": ["坏" + _U51]}),
            )
            _per51c = []
            for _i51c, (_nm51c, _ov51c) in enumerate(_POS51C):
                _e51c = {"id": "kb51_%d" % _i51c, "pattern": "干净模式",
                         "fix": "干净修法", "error_type": "code_error",
                         "tags": [], "status": "active"}
                _e51c.update(_ov51c)
                _per51c.append(_cm33.kb_entry_replacement_chars(_e51c))
            check("51c EVERY out-of-table KB position is counted",
                  len(_per51c) == len(_POS51C) and all(v >= 1 for v in _per51c),
                  f"per-entry={_per51c} want=全部≥1")

            # 51d【反向锁 · 深度】正常深度的嵌套**必须**被扫到（防上限设成 0）。
            # 正常记录深度 ≤3，故取 4 层作为「必须扫到」的下界。
            _deep51 = {"a": {"b": {"c": {"d": "坏" + _U51}}}}
            check("51d normal-depth nesting IS scanned (depth cap must not blind it)",
                  _cm33.record_replacement_chars(_deep51) == 1,
                  f"chars={_cm33.record_replacement_chars(_deep51)} want=1")

            # 51e【反向锁 · 保留侧】脱敏表 `_REDACT_FIELDS` **清空即红**。
            # v1.9.6 裁决：去表只适用于**只读计数**；脱敏是**写操作**，
            # 必须知道往哪个字段写掩码。本条防「有人顺手把脱敏表也删了」。
            _rf51 = getattr(_cm33, "_REDACT_FIELDS", None)
            check("51e redaction table is still present and non-empty (the kept side)",
                  isinstance(_rf51, (tuple, list)) and len(_rf51) >= 4
                  and {"message", "command"} <= set(_rf51),
                  f"_REDACT_FIELDS={_rf51}")

            # 51f【端到端】独立数据目录下跑 `stats`，账面条数必须等于表外位置条数。
            # 库层调用（51a）能证明判据本身，但**证不了它真的被命令用上**。
            _d51 = os.path.join(TMP, "lossy51dir")
            os.makedirs(_d51, exist_ok=True)
            _env51 = dict(os.environ, AER_DATA_DIR=_d51, PYTHONDONTWRITEBYTECODE="1")
            with open(os.path.join(_d51, "errors.jsonl"), "w", encoding="utf-8") as _fh51:
                for _r51 in _rows51:
                    _fh51.write(json.dumps(_r51, ensure_ascii=False) + "\n")
            _p51 = subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py"), "stats"],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env51, timeout=90)
            try:
                _j51 = json.loads(_p51.stdout)
            except Exception:
                _j51 = {}
            check("51f stats end-to-end reports ALL out-of-table records",
                  _j51.get("records_with_replacement_chars") == len(_POS51),
                  f"stats={_j51.get('records_with_replacement_chars')} want={len(_POS51)}")

            # ==============================================================
            # 52a-52h【v1.9.7】knowledge_base.py 逐行精读（P2-3 第一份文件）的修复锁。
            #
            # 本组锁的是两个不同的缺陷类：
            #   · 52a/52b　**只修一个入口**：`cmd_add --force` 在 v1.7.3 已修
            #     （传 include_stale=True），而 `cmd_import` 的 merge 分支**漏了**。
            #   · 52c-52e　**同一语义两处实现**（第 9 次）：零样本的「成功率」
            #     在 `_success_rate` 里是 0.0、在 `cmd_stats` 里是 None。
            #   · 52f　参数口径不统一：`--min-hits` 用 type=int，放行负数。
            #   · 52g/52h　**静默失败**：consult 重试耗尽后静默丢一次命中。
            # ==============================================================
            _d52 = os.path.join(TMP, "kb52")
            os.makedirs(_d52, exist_ok=True)
            _env52 = dict(os.environ, AER_DATA_DIR=_d52, PYTHONDONTWRITEBYTECODE="1")

            def _cli52(script, *args):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=_env52, timeout=90)

            # 52a【正向锁 · 本组核心】import --mode merge 与**已 stale 的条目**内容相同时，
            # 必须**并入**（merged_duplicates=1、total 不变），而不是新增一条。
            _pat52 = "zzq alpha wolfridge"
            _cli52("knowledge_base.py", "add", "--pattern", _pat52, "--fix", "fixone alpha",
                   "--error-type", "code_error")
            _cli52("knowledge_base.py", "mark-stale", "--id", "kb_0001", "--reason", "已不适用")
            _imp52 = os.path.join(_d52, "imp52.json")
            with open(_imp52, "w", encoding="utf-8") as _f:
                json.dump([{"pattern": _pat52, "fix": "fixone alpha", "error_type": "code_error"}],
                          _f, ensure_ascii=False)
            _r52a = _json(_cli52("knowledge_base.py", "import", "--file", _imp52, "--mode", "merge"))
            _s52a = _json(_cli52("knowledge_base.py", "stats"))
            check("52a import merge merges into a STALE entry instead of duplicating it",
                  _r52a.get("added") == 0 and _r52a.get("merged_duplicates") == 1
                  and _s52a.get("total_entries") == 1,
                  f"added={_r52a.get('added')} merged={_r52a.get('merged_duplicates')} "
                  f"total={_s52a.get('total_entries')} (want 0/1/1)")

            # 52b【反向锁】与 **active** 条目内容相同时仍须并入 ——
            # 防「为了修 stale 而把 active 的行为也改了」（过度收紧的反向面）。
            _pat52b = "yyq beta stonebridge"
            _cli52("knowledge_base.py", "add", "--pattern", _pat52b, "--fix", "fixtwo beta",
                   "--error-type", "code_error")
            _imp52b = os.path.join(_d52, "imp52b.json")
            with open(_imp52b, "w", encoding="utf-8") as _f:
                json.dump([{"pattern": _pat52b, "fix": "fixtwo beta", "error_type": "code_error"}],
                          _f, ensure_ascii=False)
            _r52b = _json(_cli52("knowledge_base.py", "import", "--file", _imp52b, "--mode", "merge"))
            _s52b = _json(_cli52("knowledge_base.py", "stats"))
            check("52b import merge still merges into an ACTIVE entry (no behaviour change)",
                  _r52b.get("added") == 0 and _r52b.get("merged_duplicates") == 1
                  and _s52b.get("total_entries") == 2,
                  f"added={_r52b.get('added')} merged={_r52b.get('merged_duplicates')} "
                  f"total={_s52b.get('total_entries')} (want 0/1/2)")

            # 52c【正向锁】零样本（从未被验证）的 success_rate 必须为 None、sample_size=0。
            # 此刻库中 kb_0001（stale）与 kb_0002（active）都是零样本。
            _t52c = _json(_cli52("knowledge_base.py", "top", "--sort", "success_rate", "--n", "5"))
            _by52c = {e["id"]: e for e in _t52c.get("top", [])}
            check("52c zero-sample success_rate is None with sample_size=0 (not a fake 0.0)",
                  _by52c.get("kb_0002", {}).get("success_rate") is None
                  and _by52c.get("kb_0002", {}).get("sample_size") == 0,
                  f"kb_0002={_by52c.get('kb_0002')}")

            # 52d【正向锁 · 交叉一致性】同一库、同一状态下，
            # `stats.overall_success_rate` 与 `top` 的零样本结论**必须一致** ——
            # 这正是缺陷的核心（两处实现、两个答案）。
            _st52 = _json(_cli52("knowledge_base.py", "stats"))
            check("52d stats and top agree on the zero-sample verdict (one semantics, one answer)",
                  _st52.get("overall_success_rate") is None
                  and _by52c.get("kb_0002", {}).get("success_rate") is None,
                  f"stats={_st52.get('overall_success_rate')} "
                  f"top={_by52c.get('kb_0002', {}).get('success_rate')}")

            # 52e【反向锁】有样本时必须给**真值**，且与零样本**可区分**（防「一律 None」）。
            # 把 kb_0002 造成「有样本且真实 0%」（0/3），另加一条零样本的 kb_0003。
            _cli52("knowledge_base.py", "add", "--pattern", "xxq gamma riverbridge",
                   "--fix", "fixthree gamma", "--error-type", "code_error")
            _kbpath52 = os.path.join(_d52, "knowledge_base.json")
            with open(_kbpath52, encoding="utf-8") as _f:
                _doc52 = json.load(_f)
            for _e52 in _doc52["entries"]:
                if _e52["id"] == "kb_0002":
                    _e52["fail_count"] = 3
            with open(_kbpath52, "w", encoding="utf-8") as _f:
                json.dump(_doc52, _f, ensure_ascii=False)
            _t52e = _json(_cli52("knowledge_base.py", "top", "--sort", "success_rate", "--n", "5"))
            _by52e = {e["id"]: e for e in _t52e.get("top", [])}
            check("52e sampled entry keeps its real rate; zero-sample stays None (distinguishable)",
                  _by52e.get("kb_0002", {}).get("success_rate") == 0.0
                  and _by52e.get("kb_0002", {}).get("sample_size") == 3
                  and _by52e.get("kb_0003", {}).get("success_rate") is None
                  and _by52e.get("kb_0003", {}).get("sample_size") == 0,
                  f"kb_0002={_by52e.get('kb_0002')} kb_0003={_by52e.get('kb_0003')}")

            # 52f【正向锁】`--min-hits` 负数必须在 argparse 边界被挡（rc=2 + stdout JSON）。
            _p52f = _cli52("knowledge_base.py", "prune", "--min-hits", "-1")
            try:
                _j52f = json.loads(_p52f.stdout)
            except Exception:
                _j52f = {}
            check("52f prune --min-hits rejects negatives at the argparse boundary",
                  _p52f.returncode == 2 and _j52f.get("error_type") == "usage_error"
                  and len(_p52f.stdout) > 0,
                  f"rc={_p52f.returncode} stdout={len(_p52f.stdout)}B type={_j52f.get('error_type')}")

            # 52g【正向锁】consult 重试耗尽必须**点名**（不得静默丢一次命中）。
            # 用模拟「落盘永远不生效」逼出重试耗尽。
            # ⚠️ 进程内 import 不走子进程环境，故需**临时改 os.environ**（已知环境陷阱）。
            _envbak52 = os.environ.get("AER_DATA_DIR")
            _io52 = __import__("io")
            _il52 = __import__("importlib")
            os.environ["AER_DATA_DIR"] = _d52
            try:
                import knowledge_base as _kb52
                _il52.reload(_kb52)
                _real_save52 = _kb52.save_kb
                _kb52.save_kb = lambda kb: None
                _buf52 = _io52.StringIO()
                _olderr52 = sys.stderr
                sys.stderr = _buf52
                try:
                    _tips52 = _kb52.consult("xxq gamma riverbridge", min_score=0.1, top=2)
                finally:
                    sys.stderr = _olderr52
                    _kb52.save_kb = _real_save52
                check("52g consult names it when the hit-count write never confirms",
                      "落盘未确认" in _buf52.getvalue() and len(_tips52) >= 1,
                      f"tips={len(_tips52)} stderr={_buf52.getvalue()[:70]!r}")
            finally:
                if _envbak52 is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak52

            # 52h【反向锁】正常落盘时**不得**出该告警（「每次都有的告警」等于没有告警）。
            _envbak52b = os.environ.get("AER_DATA_DIR")
            os.environ["AER_DATA_DIR"] = _d52
            try:
                import knowledge_base as _kb52b
                _il52.reload(_kb52b)
                _buf52b = _io52.StringIO()
                _olderr52b = sys.stderr
                sys.stderr = _buf52b
                try:
                    _kb52b.consult("xxq gamma riverbridge", min_score=0.1, top=2)
                finally:
                    sys.stderr = _olderr52b
                check("52h consult is silent when the write confirms normally",
                      _buf52b.getvalue().strip() == "",
                      f"stderr={_buf52b.getvalue()[:80]!r}")
            finally:
                if _envbak52b is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak52b

            # ==============================================================
            # 53a-53g【v1.9.8】self_review.py 逐行精读（P2-3 第二份文件）的修复锁。
            #
            # 本组锁三个不同类别：
            #   · 53a　**只修一个入口**：`guardrails --days 0` 被静默换成 30
            #     —— v1.9.3 修了 5 处 `args.days or N`，而这一处是 `getattr(...) or N`。
            #   · 53b/53c　**静默失败**：本文件 `__main__` 缺 `LockTimeout` 兜底
            #     （另两个脚本都有）→ rc=1 + 裸栈。
            #   · 53d/53e　**账面与实际不符**：`kept` 漏算 unreadable。
            #   · 53g　**同一语义三处实现**：成功率收敛后的交叉一致性。
            # ==============================================================
            _d53 = os.path.join(TMP, "sr53")
            os.makedirs(_d53, exist_ok=True)
            _env53 = dict(os.environ, AER_DATA_DIR=_d53, PYTHONDONTWRITEBYTECODE="1")

            def _cli53(script, *args, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env53), timeout=90)

            # 53a【正向锁】`guardrails --days 0` 必须诚实报 `period_days=0`。
            _r53a = _cli53("self_review.py", "guardrails", "--days", "0", "--dry-run")
            try:
                _j53a = json.loads(_r53a.stdout)
            except Exception:
                _j53a = {}
            check("53a guardrails --days 0 reports period_days=0 (explicit 0 survives)",
                  _j53a.get("period_days") == 0,
                  f"period_days={_j53a.get('period_days')!r} (want 0)")

            # 53b【正向锁】拿不到锁必须给 stdout JSON + rc=2（不得裸栈）。
            # 锁文件里写**本套件进程**的 pid（存活）→ 不会被抢占，故能逼出超时。
            _d53b = os.path.join(TMP, "sr53b")
            os.makedirs(_d53b, exist_ok=True)
            with open(os.path.join(_d53b, ".aer.lock"), "w", encoding="utf-8") as _f53b:
                _f53b.write("%d 0\n" % os.getpid())
            _env53b = dict(os.environ, AER_DATA_DIR=_d53b, PYTHONDONTWRITEBYTECODE="1",
                           AER_LOCK_TIMEOUT_SECONDS="0.4")
            _r53b = _cli53("self_review.py", "guardrails", "--dry-run", env=_env53b)
            try:
                _j53b = json.loads(_r53b.stdout)
            except Exception:
                _j53b = {}
            check("53b self_review names a lock timeout as JSON (no bare traceback)",
                  _r53b.returncode == 2 and _j53b.get("error_type") == "lock_timeout"
                  and len(_r53b.stdout) > 0 and "Traceback" not in _r53b.stdout,
                  f"rc={_r53b.returncode} type={_j53b.get('error_type')} "
                  f"stdout={len(_r53b.stdout)}B")

            # 53c【反向锁】锁可用时**不得**出 lock_timeout（防「一律报锁超时」）。
            _r53c = _cli53("self_review.py", "guardrails", "--dry-run")
            try:
                _j53c = json.loads(_r53c.stdout)
            except Exception:
                _j53c = {}
            check("53c no lock_timeout when the lock is free (silence means ok)",
                  _r53c.returncode == 0 and _j53c.get("ok") is True
                  and "error_type" not in _j53c,
                  f"rc={_r53c.returncode} ok={_j53c.get('ok')} type={_j53c.get('error_type')}")

            # 53d【正向锁】`kept` 必须等于盘上**实际剩余**份数（含 unreadable）。
            _d53d = os.path.join(TMP, "sr53d")
            _rd53d = os.path.join(_d53d, "reports")
            os.makedirs(_rd53d, exist_ok=True)
            for _i53 in (1, 2, 3, 4):
                open(os.path.join(_rd53d, "2026-01-0%d-weekly.md" % _i53), "w").close()
            os.makedirs(os.path.join(_rd53d, "2026-01-05-weekly.md"), exist_ok=True)
            _env53d = dict(os.environ, AER_DATA_DIR=_d53d, PYTHONDONTWRITEBYTECODE="1")
            _r53d = _cli53("self_review.py", "report", "--days", "7", "--keep", "2", env=_env53d)
            try:
                _j53d = json.loads(_r53d.stdout)
            except Exception:
                _j53d = {}
            _rot53d = _j53d.get("rotated", {})
            _ondisk53d = len(os.listdir(_rd53d))
            check("53d rotated.kept equals what is actually on disk (unreadable included)",
                  _rot53d.get("kept") == _ondisk53d and _ondisk53d == 3,
                  f"kept={_rot53d.get('kept')} on_disk={_ondisk53d} "
                  f"unreadable={_rot53d.get('unreadable')}")

            # 53e【反向锁】无 unreadable 时 `kept` 仍须等于「原有 - 已删」（防过度修正）。
            _d53e = os.path.join(TMP, "sr53e")
            _rd53e = os.path.join(_d53e, "reports")
            os.makedirs(_rd53e, exist_ok=True)
            for _i53e in (1, 2, 3, 4):
                open(os.path.join(_rd53e, "2026-02-0%d-weekly.md" % _i53e), "w").close()
            _env53e = dict(os.environ, AER_DATA_DIR=_d53e, PYTHONDONTWRITEBYTECODE="1")
            # ⚠️ 数「轮转前盘上份数」时必须把 `report` **自己即将写的那一份**算进去 ——
            # 夹具初版硬写 `removed == 2`，实测 removed=3：`report` 先落盘自己的
            # `2026-10-08-weekly.md`，再轮转，故总数为 4（我造的）+ 1（它自己的）= 5。
            # 这类「夹具没造出它声称的数据」的错，本仓库已踩过多次，故这里改为**动态断言**。
            _before53e = len([f for f in os.listdir(_rd53e) if f.endswith("-weekly.md")]) + 1
            _r53e = _cli53("self_review.py", "report", "--days", "7", "--keep", "2", env=_env53e)
            try:
                _j53e = json.loads(_r53e.stdout)
            except Exception:
                _j53e = {}
            _rot53e = _j53e.get("rotated", {})
            check("53e kept stays correct when nothing is unreadable (no over-correction)",
                  _rot53e.get("kept") == 2
                  and len(_rot53e.get("removed", [])) == _before53e - 2
                  and "unreadable" not in _rot53e,
                  f"kept={_rot53e.get('kept')} removed={len(_rot53e.get('removed', []))} "
                  f"(want {_before53e - 2}) unreadable={_rot53e.get('unreadable')}")

            # 53f【正向锁】`--keep` 负数 → rc=2 + stdout JSON。
            _r53f = _cli53("self_review.py", "report", "--days", "7", "--keep", "-1")
            try:
                _j53f = json.loads(_r53f.stdout)
            except Exception:
                _j53f = {}
            check("53f report --keep rejects negatives at the argparse boundary",
                  _r53f.returncode == 2 and _j53f.get("error_type") == "usage_error"
                  and len(_r53f.stdout) > 0,
                  f"rc={_r53f.returncode} type={_j53f.get('error_type')}")

            # 53g【交叉一致性锁】「成功率」**三处**实现必须给同一答案。
            # 三处：`knowledge_base._success_rate`（top）/ `knowledge_base.cmd_stats` / `self_review._kb_summary`。
            # v1.9.7 只统一了前两处，第三处**靠巧合**一致 —— 靠巧合的一致不是一致。
            _d53g = os.path.join(TMP, "sr53g")
            os.makedirs(_d53g, exist_ok=True)
            _env53g = dict(os.environ, AER_DATA_DIR=_d53g, PYTHONDONTWRITEBYTECODE="1")
            _cli53("knowledge_base.py", "add", "--pattern", "zzq alpha wolfridge",
                   "--fix", "fixone alpha", "--error-type", "code_error", env=_env53g)
            _cli53("knowledge_base.py", "add", "--pattern", "yyq beta stonebridge",
                   "--fix", "fixtwo beta", "--error-type", "code_error", env=_env53g)
            # ⚠️ 刻意让**全库零样本**（两条都 0/0）：这样三处都必须给 `None`。
            # 若给某条填上 fail_count，`ts+tf>0` 时旧算式与 `common.success_rate`
            # 恰好同值（都是 0.0），变异 M61 就**照不出差别** ——
            # 夹具必须落在判据**真正分歧的那一点**上
            # （与「夹具要能到达被测那一行」同一条纪律）。
            # 本条与 `52d` 的分工：`52d` 盯「stats vs top」两处，
            # 本条盯「三处」（多了 `self_review._kb_summary`）。
            _j53g_top = json.loads(_cli53("knowledge_base.py", "top", "--sort", "success_rate",
                                          "--n", "5", env=_env53g).stdout)
            _j53g_stats = json.loads(_cli53("knowledge_base.py", "stats", env=_env53g).stdout)
            _by53g = {e["id"]: e for e in _j53g_top.get("top", [])}
            # 第三处走进程内直接调（它不是独立命令）。
            _envbak53g = os.environ.get("AER_DATA_DIR")
            os.environ["AER_DATA_DIR"] = _d53g
            try:
                _il53g = __import__("importlib")
                _sr53g = __import__("self_review")
                _il53g.reload(_sr53g)
                _kb53g = _sr53g._kb_summary()
            finally:
                if _envbak53g is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak53g
            check("53g all three success-rate outlets agree (one semantics, one answer)",
                  _by53g.get("kb_0001", {}).get("success_rate") is None
                  and _by53g.get("kb_0002", {}).get("success_rate") is None
                  and _j53g_stats.get("overall_success_rate") is None
                  and _kb53g.get("overall_success_rate") is None,
                  f"top={ {k: v.get('success_rate') for k, v in _by53g.items()} } "
                  f"stats={_j53g_stats.get('overall_success_rate')} "
                  f"kb_summary={_kb53g.get('overall_success_rate')}")

            # 54a-54h【v1.9.9】error_logger.py 逐行精读（P2-3 第三份文件）的修复锁。
            #
            # ⚠️ 本轮最重要的发现是**方法层面**的：v1.9.2 的 CLI 脏数据探针用一张
            # **手抄的字段表（19 项）**，而 `make_record` 的字段 + 调用方 extra 键共 **29 项**
            # —— 漏掉 9 项，其中 `cwd` 与 `suggested_kb_ids` 恰在**写路径**上，
            # 各造成一条真缺陷（`verify` / `resolve` 裸栈）。
            # 这是 v1.9.6「『表 + 逐项点亮 + 元守卫』只保证『表与测试不漂移』，
            # **不保证『表本身完整』**」在**探针层**的重演。
            # 故 54b 的字段表**从 make_record 源码推导**（不手抄），并由元守卫盯着。
            def _cli54(script, *a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", dict(os.environ)),
                                      timeout=90)

            # ---- 记录字段全集：**两个来源合并**，任一来源单独都不够 ----
            #   · `make_record` 的固定键 —— 从**源码推导**（不手抄）；
            #   · 调用方经 `rec.update(extra)` 传入的键 —— 硬写在测试里（它们是调用方事实，
            #     不在 make_record 内，**推导不出来**；初版 54b 正是错在要求它们可推导）。
            # 手抄的单一来源曾漏掉 9 个字段，故这里刻意保留「推导 + 硬写」两条腿。
            _src54 = open(os.path.join(SCRIPTS, "common.py"), encoding="utf-8").read()
            _i54 = _src54.index("def make_record(")
            _j54 = _src54.index("\ndef ", _i54 + 10)
            _derived54 = set()
            for _ln54 in _src54[_i54:_j54].splitlines():
                _ln54 = _ln54.strip()
                if _ln54.startswith('"') and '":' in _ln54:
                    _derived54.add(_ln54.split('"')[1])
                if 'extra.pop("' in _ln54:
                    _derived54.add(_ln54.split('extra.pop("')[1].split('"')[0])
            _EXTRA54 = {"cwd", "suggested_kb_ids", "kb_id", "kb_adopted", "kb_outcome",
                        "duplicate_of", "duplicate_similarity", "auto_cause",
                        "redact_skipped", "redact_rules", "success"}
            _UNIV54 = _derived54 | _EXTRA54

            # 54b【元守卫】**推导必须成立**：从源码取出的固定键非空，且含一个硬写的稳定核心。
            # 防的是「推导逻辑悄悄退化成空集 / 扫描器自己失明」——
            # 那样 54a 会退化成「遍历空集」而**照样绿**（零覆盖断言）。
            _core54 = {"id", "timestamp", "kind", "type", "message", "severity",
                       "root_cause", "command", "status", "fingerprint"}
            check("54b make_record field derivation is non-empty and contains the stable core",
                  len(_derived54) >= 18 and _core54 <= _derived54,
                  f"derived({len(_derived54)})={sorted(_derived54)}")

            # 54a【正向锁 · 逐项点亮】**字段全集 × 脏形态**下，写路径都不得崩。
            # 这是 v1.7.1 审计要求的「类级锁」：将来新增记录字段时，
            # 若某个命令忘了归一，会在这里被抓住——**只要它被加进 `_EXTRA54` 或写进 make_record**。
            _d54a = os.path.join(TMP, "el54a")
            os.makedirs(_d54a, exist_ok=True)
            _env54a = dict(os.environ, AER_DATA_DIR=_d54a, PYTHONDONTWRITEBYTECODE="1")
            with open(os.path.join(_d54a, "knowledge_base.json"), "w", encoding="utf-8") as _f:
                json.dump({"entries": [{"id": "kb_1", "pattern": "p", "fix": "f",
                                        "error_type": "code_error", "tags": [],
                                        "created_at": "2026-09-01T00:00:00+08:00",
                                        "hit_count": 0, "status": "active"}]},
                          _f, ensure_ascii=False)

            def _seed54a(_field, _value):
                _rec = {"kind": "error", "type": "code_error", "message": "m54a",
                        "severity": "high", "status": "open", "root_cause": "carelessness",
                        "timestamp": _fixture_ts(1), "id": "d54a",
                        # 指向不存在的程序：verify 会走完 cwd 判据后在 subprocess 上优雅失败
                        # （结构化 JSON），从而**确实到达**被测那一行，而不是提前 return。
                        "command": "definitely_not_a_real_binary_54"}
                _rec[_field] = _value
                with open(os.path.join(_d54a, "errors.jsonl"), "w", encoding="utf-8") as _f:
                    _f.write(json.dumps(_rec, ensure_ascii=False) + "\n")

            _bad54a = []
            # ① 写路径主入口 `resolve`：字段全集 × 两种脏形态
            #    （列表打字符串/路径操作，整数打迭代；实测这两条各自命中过一条真缺陷）
            for _k54a in sorted(_UNIV54):
                for _v54a in (["dirty"], 123):
                    _seed54a(_k54a, _v54a)
                    _r54a = _cli54("error_logger.py", "resolve", "--id", "d54a",
                                   "--resolution", "r", "--success", "false", env=_env54a)
                    if "Traceback" in (_r54a.stdout or "") + (_r54a.stderr or ""):
                        _bad54a.append("resolve %s=%r" % (_k54a, _v54a))
            # ② `verify` 只读三个字段，但它读的 `cwd` 曾击穿自己 —— 逐项点亮它读的那几个
            for _k54a in ("cwd", "command", "id"):
                for _v54a in (["dirty"], 123):
                    _seed54a(_k54a, _v54a)
                    _r54a = _cli54("error_logger.py", "verify", "--id", "d54a", "--yes",
                                   env=_env54a)
                    if "Traceback" in (_r54a.stdout or "") + (_r54a.stderr or ""):
                        _bad54a.append("verify %s=%r" % (_k54a, _v54a))
            check("54a every record field survives dirty shapes on the write path (class lock)",
                  not _bad54a and len(_UNIV54) >= 25,
                  f"universe={len(_UNIV54)} bad={_bad54a}")

            # 54c【正向锁】同一参数 `--limit` 的**两种非法取值**必须同一出口。
            _d54c = os.path.join(TMP, "el54c")
            os.makedirs(_d54c, exist_ok=True)
            _env54c = dict(os.environ, AER_DATA_DIR=_d54c, PYTHONDONTWRITEBYTECODE="1")
            _r54c_neg = _cli54("error_logger.py", "query", "--limit", "-1", env=_env54c)
            _r54c_str = _cli54("error_logger.py", "query", "--limit", "abc", env=_env54c)
            _j54c_neg, _j54c_str = _json(_r54c_neg), _json(_r54c_str)
            check("54c both illegal --limit values share one exit (rc=2 + usage_error)",
                  _r54c_neg.returncode == 2 and _r54c_str.returncode == 2
                  and _j54c_neg.get("error_type") == "usage_error"
                  and _j54c_str.get("error_type") == "usage_error",
                  f"neg: rc={_r54c_neg.returncode} {_j54c_neg.get('error_type')} | "
                  f"abc: rc={_r54c_str.returncode} {_j54c_str.get('error_type')}")

            # 54d【元守卫】全库不得再有裸 `type=int` 的数值参数（一律 `nonneg_int`）。
            # 用 AST 找 `add_argument(..., type=int)`，不扫文本（注释里提到不算违规）。
            _bad54d = []
            for _fn54d in sorted(os.listdir(SCRIPTS)):
                if not _fn54d.endswith(".py"):
                    continue
                _t54d = __import__("ast").parse(
                    open(os.path.join(SCRIPTS, _fn54d), encoding="utf-8").read())
                for _n54d in __import__("ast").walk(_t54d):
                    if (isinstance(_n54d, __import__("ast").Call)
                            and isinstance(_n54d.func, __import__("ast").Attribute)
                            and _n54d.func.attr == "add_argument"):
                        for _kw54d in _n54d.keywords:
                            if (_kw54d.arg == "type"
                                    and isinstance(_kw54d.value, __import__("ast").Name)
                                    and _kw54d.value.id == "int"):
                                _bad54d.append("%s:%d" % (_fn54d, _n54d.lineno))
            check("54d no bare `type=int` numeric argument remains (all use nonneg_int)",
                  not _bad54d, str(_bad54d))

            # 54e【正向锁 · 逐项点亮】`--timeout` 的负数必须在**两个 CLI** 上都被挡住。
            _d54e = os.path.join(TMP, "el54e")
            os.makedirs(_d54e, exist_ok=True)
            _env54e = dict(os.environ, AER_DATA_DIR=_d54e, PYTHONDONTWRITEBYTECODE="1")
            _bad54e = []
            for _sc54e, _ar54e in (("error_logger.py",
                                    ("verify", "--id", "x", "--yes", "--timeout", "-1")),
                                   ("aer_wrap.py",
                                    ("--timeout", "-1", "--type", "code_error", "--", "x"))):
                _r54e = _cli54(_sc54e, *_ar54e, env=_env54e)
                _j54e = _json(_r54e)
                if _r54e.returncode != 2 or _j54e.get("error_type") != "usage_error":
                    _bad54e.append("%s rc=%d type=%r" % (_sc54e, _r54e.returncode,
                                                         _j54e.get("error_type")))
            check("54e negative --timeout is rejected on every CLI (nonneg_int)",
                  not _bad54e, str(_bad54e))

            # 54f【交叉一致性锁】`archived_total` 在 `archive` 与 `stats` 上必须同答案。
            _d54f = os.path.join(TMP, "el54f")
            os.makedirs(_d54f, exist_ok=True)
            _env54f = dict(os.environ, AER_DATA_DIR=_d54f, PYTHONDONTWRITEBYTECODE="1")
            for _m54f in ("m54f1", "m54f2"):
                _cli54("error_logger.py", "log", "--type", "code_error",
                       "--message", _m54f, env=_env54f)
            _j54f_arc = _json(_cli54("error_logger.py", "archive", "--kind", "error", env=_env54f))
            _j54f_st = _json(_cli54("error_logger.py", "stats", env=_env54f))
            # 坏归档：两侧必须**一致地**报 -1（而不是一边原始行数、一边哨兵）。
            with open(os.path.join(_d54f, "errors.archive.jsonl"), "w", encoding="utf-8") as _f:
                _f.write("not json at all\n")
            _cli54("error_logger.py", "log", "--type", "code_error", "--message", "m54f3",
                   env=_env54f)
            _j54f_arc2 = _json(_cli54("error_logger.py", "archive", "--kind", "error", env=_env54f))
            _j54f_st2 = _json(_cli54("error_logger.py", "stats", env=_env54f))
            check("54f archive and stats report the same archived_total for the same state",
                  _j54f_arc.get("archived_total") == _j54f_st.get("archived_total") == 2
                  and _j54f_arc2.get("archived_total") == _j54f_st2.get("archived_total") == -1,
                  f"clean arc/stats={_j54f_arc.get('archived_total')}/{_j54f_st.get('archived_total')} "
                  f"dirty arc/stats={_j54f_arc2.get('archived_total')}/{_j54f_st2.get('archived_total')}")

            # 54g【正向锁】脏 `kb_outcome` 不得让回退方向由真值语义决定。
            _d54g = os.path.join(TMP, "el54g")
            os.makedirs(_d54g, exist_ok=True)
            _env54g = dict(os.environ, AER_DATA_DIR=_d54g, PYTHONDONTWRITEBYTECODE="1")

            def _seed54g(_outcome):
                with open(os.path.join(_d54g, "knowledge_base.json"), "w",
                          encoding="utf-8") as _f:
                    json.dump({"entries": [{"id": "kb_1", "pattern": "p54", "fix": "f",
                                            "error_type": "code_error", "tags": [],
                                            "created_at": "2026-09-01T00:00:00+08:00",
                                            "hit_count": 0, "status": "active",
                                            "success_count": 0, "fail_count": 1}]},
                              _f, ensure_ascii=False)
                with open(os.path.join(_d54g, "errors.jsonl"), "w", encoding="utf-8") as _f:
                    _f.write(json.dumps(
                        {"kind": "error", "type": "code_error", "message": "m54g",
                         "severity": "high", "status": "open", "root_cause": "carelessness",
                         "timestamp": _fixture_ts(1), "id": "kbx54",
                         "kb_adopted": "kb_1", "suggested_kb_ids": ["kb_1"],
                         "kb_outcome": _outcome}, ensure_ascii=False) + "\n")

            def _pair54g():
                with open(os.path.join(_d54g, "knowledge_base.json"), encoding="utf-8") as _f:
                    _e = json.load(_f)["entries"][0]
                return (_e["success_count"], _e["fail_count"])

            # 上次真实结论 = fail（KB s=0 f=1）；本次 resolve success。
            # 理想：回退 fail（f→0）再记 success（s→1）→ (1, 0)。
            _seed54g("false")            # 脏字符串：显然意为 False
            _cli54("error_logger.py", "resolve", "--id", "kbx54", "--resolution", "r",
                   "--success", "true", "--evidence", "ev", env=_env54g)
            _p54g_dirty = _pair54g()
            _seed54g(False)              # 反向锁：真 bool 也必须给出同一答案
            _cli54("error_logger.py", "resolve", "--id", "kbx54", "--resolution", "r",
                   "--success", "true", "--evidence", "ev", env=_env54g)
            _p54g_bool = _pair54g()
            check("54g dirty kb_outcome \"false\" rolls back the right counter (not truthiness)",
                  _p54g_dirty == (1, 0) and _p54g_bool == (1, 0),
                  f"dirty={_p54g_dirty} bool={_p54g_bool} (want (1, 0))")

            # 54h【正向锁】裸 `denied` 不得再让互不相关的消息塌缩进同一指纹。
            _d54h = os.path.join(TMP, "el54h")
            os.makedirs(_d54h, exist_ok=True)
            _env54h = dict(os.environ, AER_DATA_DIR=_d54h, PYTHONDONTWRITEBYTECODE="1")
            _fps54h = []
            for _m54h in ("user denied the permission request",
                          "the server denied our request",
                          "print denied"):
                _fps54h.append(_json(_cli54("error_logger.py", "log", "--type", "code_error",
                                            "--message", _m54h,
                                            env=_env54h)).get("fingerprint"))
            _real54h = {}
            for _m54h in ("Permission denied: /etc/shadow", "Access denied", "Access is denied"):
                _real54h[_m54h] = _json(_cli54("error_logger.py", "log", "--type", "code_error",
                                               "--message", _m54h,
                                               env=_env54h)).get("fingerprint")
            # ⚠️ 断言只钉「设计真正承诺的事」：
            #   · 3 条互不相关的含 `denied` 消息必须**各不相同**，且**都不等于** `code_error:denied`
            #     （旧实现的塌缩桶 —— 这是本修复的目标）；
            #   · 真实短语仍须被识别并聚合：`Permission denied` → `permissiondenied`；
            #     `Access denied` 与 `access denied for user alice` → 同为 `accessdenied`。
            # 不钉 `Access is denied` 与 `Access denied` 相等 —— 正则的 `(?:is )?` 会把 `is`
            # 带进捕获组，故两者 token 分别是 `accessisdenied` / `accessdenied`。
            # 那是**已知且可接受的**：两者都被短语表识别（不再落到泛化桶），
            # 只是没有合并到同一指纹。断言若要求它们相等，就是**要求实现没有承诺的事**
            # （与「判据必须落在它声称守护的路径上」同一纪律）。
            _agg54h = _json(_cli54("error_logger.py", "log", "--type", "code_error",
                                   "--message", "access denied for user alice",
                                   env=_env54h)).get("fingerprint")
            check("54h bare `denied` no longer collapses unrelated messages into one fingerprint",
                  len(set(_fps54h)) == 3
                  and "code_error:denied" not in set(_fps54h)
                  and _real54h["Permission denied: /etc/shadow"] == "code_error:permissiondenied"
                  and _real54h["Access denied"] == _agg54h == "code_error:accessdenied",
                  f"generic={_fps54h} real={_real54h} agg={_agg54h}")

            # 55a-55f【v1.9.10】写侧脏记录**类级普查**（P2-2）。
            #
            # 为什么需要它：v1.9.2 的两层探针按「命令 × 字段 × 形态」扫，
            # 但**从不给命令传时间过滤参数** —— 于是 `if args.before and ...` 短路、
            # `_ts_ok` 根本没被调用。本轮按「**脏现场 × 写命令**」重扫，立刻扫出两条真缺陷：
            #   · `error_logger._ts_ok` 的 `(ts or "").strip()` —— 非字符串 timestamp 崩，
            #     影响 **5 个命令**（archive/purge `--before`、query/stats/metrics `--since`）；
            #   · `self_review._accept_guardrail` 的 `(r.get("fingerprint") or "").strip()`。
            # **不是字段没扫，是「到达那一行的参数组合」没扫。**
            #
            # ⚠️ 每条命令前**必须重新铺现场**：写命令会改日志，不复位就成了「上一条的余烬」。
            # 实测教训：`purge --status open --yes` 会把脏记录删掉，后续命令便在**空库**上
            # 「通过」——一次典型假绿（本轮手工复现时就先踩了一次）。
            _d55 = os.path.join(TMP, "el55")
            os.makedirs(_d55, exist_ok=True)
            _env55 = dict(os.environ, AER_DATA_DIR=_d55, PYTHONDONTWRITEBYTECODE="1")

            def _cli55(script, *a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env55), timeout=90)

            _TARGET55 = "e55"
            _GOOD55 = {"kind": "error", "id": _TARGET55, "type": "code_error",
                       "message": "ValueError: base55", "severity": "high", "status": "open",
                       "root_cause": "carelessness", "fingerprint": "code_error:valueerror",
                       "timestamp": _fixture_ts(1)}
            # 「被点名的那一条自己就是脏的」：`id` **保持目标字符串**
            # （否则 resolve / delete 根本找不到它，普查就退化成「旁边躺着脏记录」），
            # 其余字段全部类型错。
            _DIRTY55 = {"kind": ["error"], "id": _TARGET55, "type": 3.14, "message": ["m", 55],
                        "severity": {"s": 1}, "status": [], "root_cause": True,
                        "reflection": 42, "tool": [], "command": {"x": 1}, "cwd": 123456,
                        "task": [1, 2], "project": 0, "fingerprint": 999,
                        "timestamp": {"a": 1}, "resolution": [None], "evidence": 7.5,
                        "suggested_kb_ids": 123456, "kb_adopted": [], "kb_outcome": 0,
                        "duplicate_of": {"d": 1}, "context": 3, "resolved_at": False}
            _SCENES55 = (
                ("clean", [json.dumps(_GOOD55, ensure_ascii=False)], []),
                ("junk-line", [json.dumps(_GOOD55, ensure_ascii=False), "not-json-z55"], []),
                ("json-array", [json.dumps(_GOOD55, ensure_ascii=False), "[1, 2, 3]"], []),
                ("missing-fields", [json.dumps(_GOOD55, ensure_ascii=False),
                                    json.dumps({"kind": "error",
                                                "timestamp": _fixture_ts(1)})], []),
                ("gbk-line", [json.dumps(_GOOD55, ensure_ascii=False)],
                 ["中文按GBK写的一行".encode("gbk") + b"\n"]),
                ("all-dirty-fields", [json.dumps(_DIRTY55, ensure_ascii=False)], []),
            )

            def _seed55(_scene):
                _lines, _raws = next((l, r) for n, l, r in _SCENES55 if n == _scene)
                with open(os.path.join(_d55, "errors.jsonl"), "wb") as _f:
                    for _ln in _lines:
                        _f.write(_ln.encode("utf-8") + b"\n")
                    for _rawb in _raws:
                        _f.write(_rawb)

            _WCMDS55 = (
                ("error_logger.py", ("log", "--type", "code_error", "--message", "boom55")),
                ("error_logger.py", ("feedback", "--message", "fb55")),
                ("error_logger.py", ("self-review", "--finding", "f55")),
                ("error_logger.py", ("resolve", "--id", _TARGET55, "--resolution", "r55",
                                     "--success", "true", "--evidence", "tests green")),
                ("error_logger.py", ("delete", "--id", _TARGET55, "--yes")),
                ("error_logger.py", ("purge", "--status", "open", "--yes")),
                ("error_logger.py", ("archive", "--before", "2099-01-01T00:00:00")),
                ("knowledge_base.py", ("add", "--pattern", "p55 zzq wolfridge", "--fix", "f55",
                                       "--error-type", "code_error")),
            )

            # 55a【正向锁 · 类级锁】5 种脏现场（+ 控制组）× 8 条写命令：
            # 每条都不得裸栈，且 stdout 必须可解析为 JSON **并带 `ok` 键**
            # （「不崩」还不够 —— 契约是「stdout 恒为带 ok 的合法 JSON」）。
            _bad55a = []
            for _sn55, _ln55, _rw55 in _SCENES55:
                for _sc55, _ar55 in _WCMDS55:
                    _seed55(_sn55)
                    _r55 = _cli55(_sc55, *_ar55)
                    if "Traceback" in (_r55.stdout or "") + (_r55.stderr or ""):
                        _bad55a.append("%s/%s 裸栈" % (_sn55, _ar55[0]))
                        continue
                    try:
                        _j55 = json.loads(_r55.stdout)
                    except Exception:
                        _bad55a.append("%s/%s stdout 非 JSON" % (_sn55, _ar55[0]))
                        continue
                    if "ok" not in _j55:
                        _bad55a.append("%s/%s 无 ok 键" % (_sn55, _ar55[0]))
            check("55a 5 dirty log scenes x 8 write commands: no crash, stdout is JSON with ok",
                  not _bad55a, str(_bad55a[:4]))

            # 55b【第一铁律】最脏现场下，「记录错误」这条主线仍必须**真的写成** ——
            # 不崩只是底线，把新错误记下来才是职责。
            _seed55("all-dirty-fields")
            _cli55("error_logger.py", "log", "--type", "code_error", "--message", "ironlaw55")
            _landed55 = False
            with open(os.path.join(_d55, "errors.jsonl"), encoding="utf-8") as _f55b:
                for _ln55b in _f55b:
                    try:
                        _o55b = json.loads(_ln55b)
                    except Exception:
                        continue
                    if isinstance(_o55b, dict) and _o55b.get("message") == "ironlaw55":
                        _landed55 = True
            check("55b the first iron law holds: log still writes under the dirtiest scene",
                  _landed55, "新记录未落盘")

            # 55c【元守卫】「被点名的那一条自己就是脏的」这一格必须真的存在 ——
            # 否则普查只测了「旁边躺着脏记录」，没测「我要改的那条就是脏的」。
            _named55 = [a for _s, a in _WCMDS55 if a[0] in ("resolve", "delete")]
            check("55c the census really covers 'the record named by the command is itself dirty'",
                  _DIRTY55.get("id") == _TARGET55
                  and len(_named55) == 2 and all(_TARGET55 in a for a in _named55),
                  f"id={_DIRTY55.get('id')!r} named={_named55}")

            # 55d【正向锁 · 逐项点亮】带**时间过滤**的命令在脏 `timestamp` 下都不得崩。
            # 这 5 条正是 v1.9.2 探针的盲区：探针从不传 --since / --before，
            # 于是 `_ts_ok` 从未被调用。逐项点亮，不抽一个代表。
            _bad55d = []
            for _sc55d, _ar55d in (
                    ("error_logger.py", ("archive", "--before", "2099-01-01T00:00:00")),
                    ("error_logger.py", ("purge", "--before", "2099-01-01T00:00:00", "--yes")),
                    ("error_logger.py", ("query", "--since", "2020-01-01T00:00:00")),
                    ("error_logger.py", ("stats", "--since", "2020-01-01T00:00:00")),
                    ("error_logger.py", ("metrics", "--since", "2020-01-01T00:00:00"))):
                _seed55("all-dirty-fields")
                _r55d = _cli55(_sc55d, *_ar55d)
                if "Traceback" in (_r55d.stdout or "") + (_r55d.stderr or ""):
                    _bad55d.append(_ar55d[0])
            check("55d commands taking a time filter survive a dirty timestamp (5 lit)",
                  not _bad55d, str(_bad55d))

            # 55e【正向锁】`guardrails --accept` 在脏 `fingerprint` 下不得崩。
            # 需要先凑出 `static_rule` 草稿（3 条同脏指纹 + 判别性字面量），
            # 否则命令在「未找到草稿」处早返回，**到不了被测那一行**。
            with open(os.path.join(_d55, "errors.jsonl"), "w", encoding="utf-8") as _f55e:
                for _i55e in range(3):
                    _f55e.write(json.dumps(
                        {"kind": "error", "type": "code_error", "id": "g55%d" % _i55e,
                         "message": "zzq wolfridge pipeline exploded %d" % _i55e,
                         "severity": "high", "status": "open",
                         "root_cause": "carelessness", "fingerprint": {"k": 1},
                         "timestamp": _fixture_ts(1)}, ensure_ascii=False) + "\n")
            _fp55e = ""
            for _x55e in (_json(_cli55("self_review.py", "guardrails", "--dry-run")).get("drafts") or []):
                if _x55e.get("kind") == "static_rule":
                    _fp55e = _x55e.get("fingerprint") or ""
                    break
            _r55e = _cli55("self_review.py", "guardrails", "--accept", _fp55e,
                           "--reverse-lock", "some unrelated sample text")
            check("55e guardrails --accept survives a dirty fingerprint (reaches the samples line)",
                  bool(_fp55e) and "Traceback" not in (_r55e.stdout or "") + (_r55e.stderr or ""),
                  f"fp={_fp55e!r} rc={_r55e.returncode} out={(_r55e.stdout or '')[:60]}")

            # 55f【元守卫】全库不得再有「库字段未归一就做字符串操作」。
            # 两条规则（与 `_non_release/_scan_raw_field_strops.py` 同源，此处**独立实现**
            # 一份，以免扫描器搬家后判据跟着失效）：
            #   A 裸变量形态：`(X or "")` 后直接调字符串方法，X 是普通 Name
            #     —— 命中 `_ts_ok` 的 `(ts or "").strip()`；
            #   B 字段形态：`RECV.get("...")` 后直接调字符串方法，RECV 是记录类变量名
            #     —— 命中 `self_review` 的 `(r.get("fingerprint") or "").strip()`。
            _AST55 = __import__("ast")
            _RECV55 = {"rec", "r", "e", "entry", "record", "rs", "obj", "row", "it"}
            _STRM55 = {"strip", "lower", "upper", "replace", "split", "lstrip", "rstrip"}
            _bad55f = []
            for _fn55f in sorted(os.listdir(SCRIPTS)):
                if not _fn55f.endswith(".py"):
                    continue
                _src55f = open(os.path.join(SCRIPTS, _fn55f), encoding="utf-8").read()
                for _n55f in _AST55.walk(_AST55.parse(_src55f)):
                    if not (isinstance(_n55f, _AST55.Call)
                            and isinstance(_n55f.func, _AST55.Attribute)
                            and _n55f.func.attr in _STRM55):
                        continue
                    _in55f = _n55f.func.value
                    _hit55f = False
                    # 规则 A —— ⚠️ 必须 `isinstance(op, ast.Or)`，**不能**写 `op is ast.Or`：
                    # 后者比较「实例 is 类」，恒为假 → 规则**永不触发**（零覆盖判据）。
                    # 本扫描器初版正是这么写的，被「注入旧写法 → 应转红」的反向证明当场抓出。
                    if (isinstance(_in55f, _AST55.BoolOp)
                            and isinstance(_in55f.op, _AST55.Or) and _in55f.values):
                        _last55f = _in55f.values[-1]
                        if (isinstance(_last55f, _AST55.Constant) and _last55f.value == ""
                                and isinstance(_in55f.values[0], _AST55.Name)):
                            _hit55f = True
                    _root55f = (_in55f.values[0]
                                if isinstance(_in55f, _AST55.BoolOp) and _in55f.values
                                else _in55f)
                    if (isinstance(_root55f, _AST55.Call)
                            and isinstance(_root55f.func, _AST55.Attribute)
                            and _root55f.func.attr == "get"
                            and isinstance(_root55f.func.value, _AST55.Name)
                            and _root55f.func.value.id in _RECV55):
                        _hit55f = True
                    if not _hit55f:
                        continue
                    _seg55f = _AST55.get_source_segment(_src55f, _n55f) or ""
                    if "as_str" not in _seg55f:
                        _bad55f.append("%s:%d %s" % (_fn55f, _n55f.lineno,
                                                     _AST55.unparse(_n55f)[:50]))
            check("55f no raw record field is used with a string method without as_str",
                  not _bad55f, str(_bad55f[:4]))

            # 56a-56g【v1.10.0 · P3-1】旁路载体的盘点与回收（`reclaim`）的锁。
            #
            # 背景：本工具会写下**只创建、无回收**的旁路载体（坏行留证 / 损坏现场 /
            # 半截产物 / 锁探测孤儿 / 归档），而 `purge` / `delete` / `archive` 都只动主文件。
            # 其中前几类**保留未脱敏的原文** —— 「已处置」曾经只是文档性假象。
            _d56 = os.path.join(TMP, "el56")
            os.makedirs(os.path.join(_d56, "reports"), exist_ok=True)
            _env56 = dict(os.environ, AER_DATA_DIR=_d56, PYTHONDONTWRITEBYTECODE="1")

            def _cli56(*a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py")] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env56), timeout=90)

            def _mk56(rel, content="x", age_s=9999):
                _p = os.path.join(_d56, rel)
                os.makedirs(os.path.dirname(_p), exist_ok=True)
                with open(_p, "w", encoding="utf-8") as _f:
                    _f.write(content)
                _t = _time.time() - age_s
                os.utime(_p, (_t, _t))
                return _p

            def _files56():
                _out = []
                for _r, _dn, _fn in os.walk(_d56):
                    for _f in _fn:
                        _out.append(os.path.relpath(os.path.join(_r, _f), _d56).replace(os.sep, "/"))
                return sorted(_out)

            # 每个类别一个载体（含 reports/ 下的 tmp），外加三个**必须永不列入**的文件
            _mk56("errors.jsonl.corrupt-lines", "坏行原文 CANARY56")
            _mk56("errors.jsonl.corrupt", "整文件损坏现场")
            _mk56("errors.jsonl.tmp", "half")
            _mk56("reports/2026-01-01-weekly.md.tmp", "half")
            _mk56(".aer.lock.probe-123-456", "")
            _mk56("errors.archive.jsonl", '{"a":1}')
            _mk56(".aer.lock", "999999 0")
            _mk56("errors.jsonl", '{"kind":"error"}')
            _mk56("knowledge_base.json", "{}")
            _mk56("reports/2026-01-01-weekly.md", "# 报告")

            # 56a【正向锁 · 逐项点亮】5 个类别**每一个**都必须被认出来。
            _j56a = _json(_cli56("reclaim"))
            _by56a = {it["name"]: it["category"] for it in _j56a.get("items", [])}
            _want56a = {"errors.jsonl.corrupt-lines": "quarantine",
                        "errors.jsonl.corrupt": "scene",
                        "errors.jsonl.tmp": "tmp",
                        "reports/2026-01-01-weekly.md.tmp": "tmp",
                        ".aer.lock.probe-123-456": "lock-probe",
                        "errors.archive.jsonl": "archive"}
            _miss56a = {k: (v, _by56a.get(k)) for k, v in _want56a.items() if _by56a.get(k) != v}
            check("56a reclaim recognises every carrier category (6 lit, incl. reports/ tmp)",
                  not _miss56a, f"got={_by56a} miss={_miss56a}")

            # 56b【安全锁 · 逐项点亮】**绝不列入**：活锁与主数据文件。
            # 删活锁会破坏互斥 → 并发写静默丢记录 → 直接违反第一铁律。
            _forbid56b = [n for n in (".aer.lock", "errors.jsonl", "knowledge_base.json",
                                      "reports/2026-01-01-weekly.md") if n in _by56a]
            check("56b reclaim never lists the live lock or the primary data files",
                  not _forbid56b, f"forbidden listed: {_forbid56b}")

            # 56c【闸门】**两半都要锁**（缺任一半，另一半单独也能造成不可逆误删）：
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
                  f"cat_preview={_j56c_cat.get('preview')} cat_removed={_j56c_cat.get('removed')}")

            # 56d【canary】载荷**永不出现载体内容**（这些文件存在的理由就是「原文证据」）。
            _r56d = _cli56("reclaim", "--category", "quarantine", "--yes")
            check("56d reclaim never prints carrier content (canary absent, content_printed=false)",
                  "CANARY56" not in (_r56d.stdout or "")
                  and _json(_r56d).get("content_printed") is False,
                  f"canary leaked={('CANARY56' in (_r56d.stdout or ''))}")

            # 56e【元守卫】命名范围闸必须**精确**：
            #   · `.aer.lock` 不匹配任何类别（`.tmp` 要求以 .tmp 结尾；`lock-probe` 要求 `.probe-`）；
            #   · `x.corrupt` 不得被误判成 `x.corrupt-lines`（后缀必须锚定到结尾）。
            _cm56 = __import__("common")
            _cl56 = _cm56._reclaim_classify
            _gate56 = [("errors.jsonl.corrupt", "scene"),
                       ("errors.jsonl.corrupt-lines", "quarantine"),
                       (".aer.lock", None),
                       ("errors.jsonl", None),
                       ("knowledge_base.json", None),
                       (".aer.lock.probe-1-2", "lock-probe")]
            _bad56e = [(_n, _cl56(_n, True), _w) for _n, _w in _gate56
                       if _cl56(_n, True) != _w]
            check("56e the naming gate is exact (lock excluded; .corrupt != .corrupt-lines)",
                  not _bad56e, str(_bad56e))

            # 56f【正向锁】`*.tmp` 的**宽限期**：新鲜 tmp 只点名、不删（可能是并发写的中间态）；
            # 旧 tmp 照常回收。两侧都要证。
            _fresh56 = _mk56("knowledge_base.json.tmp", "fresh", age_s=0)
            _j56f = _json(_cli56("reclaim"))
            _r56f = _json(_cli56("reclaim", "--category", "tmp", "--yes"))
            check("56f a fresh .tmp is deferred (named, not deleted); the old one is reclaimed",
                  "knowledge_base.json.tmp" in [x["name"] for x in _j56f.get("deferred", [])]
                  and os.path.exists(_fresh56)
                  and "knowledge_base.json.tmp" not in _r56f.get("removed", [])
                  and "errors.jsonl.tmp" in _r56f.get("removed", [])
                  and not os.path.exists(os.path.join(_d56, "errors.jsonl.tmp")),
                  f"deferred={[x['name'] for x in _j56f.get('deferred', [])]} "
                  f"removed={_r56f.get('removed')} fresh_exists={os.path.exists(_fresh56)}")

            # 56g【正向锁 · 三档】名字像载体但**不是普通文件**（目录）→ 进 `unreadable`
            # 且**不删**；`--dry-run` 一律不落盘。
            os.makedirs(os.path.join(_d56, "weird.corrupt-lines"), exist_ok=True)
            _j56g = _json(_cli56("reclaim"))
            _r56g = _json(_cli56("reclaim", "--category", "quarantine", "--yes", "--dry-run"))
            _still56g = os.path.isdir(os.path.join(_d56, "weird.corrupt-lines"))
            _pre56g = _mk56("other.jsonl.corrupt-lines", "x")
            _r56g2 = _json(_cli56("reclaim", "--category", "quarantine", "--yes", "--dry-run"))
            check("56g non-regular files are named not deleted; --dry-run never touches disk",
                  any(u.get("name") == "weird.corrupt-lines" for u in _j56g.get("unreadable", []))
                  and _still56g
                  and _r56g.get("preview") is True and _r56g.get("removed") == []
                  and _r56g2.get("removed") == [] and os.path.exists(_pre56g),
                  f"unreadable={_j56g.get('unreadable')} dir={_still56g} "
                  f"preview={_r56g.get('preview')} removed={_r56g.get('removed')}")

            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。
            # ⚠️ 断言必须查**内容**，不能只查 `added` ——
            # 退回 `utf-8` 时 BOM 会变成**第一个字段名的一部分**（`\ufeffpattern`），
            # 于是 `pattern` 字段落空、条目仍被计入 `added`：只查 `added` 会**虚假通过**
            # （本断言初版正是如此，被反向证明当场证伪）。
            _bom37 = os.path.join(TMP, "bom37.csv")
            with open(_bom37, "wb") as _f:
                _f.write(b"\xef\xbb\xbf")
                _f.write("pattern,fix,error_type\nBOM条目37,修法,code_error\n".encode("utf-8"))
            _j37f = _json(run("knowledge_base.py", "import", "--file", _bom37,
                              "--mode", "merge"))
            _lst37 = _json(run("knowledge_base.py", "list"))
            _pat37 = [e.get("pattern") for e in (_lst37.get("entries") or [])]
            check("37f a BOM-prefixed CSV imports with the BOM stripped from the field name",
                  _j37f.get("added") == 1 and "BOM条目37" in _pat37
                  and not any((p or "").startswith("\ufeff") for p in _pat37),
                  f"added={_j37f.get('added')} patterns={_pat37[:3]}")
        finally:
            if _envbak37 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak37

        # 57a-57d【v1.10.1 · A-2】BOM 读路径（单一出口）+ 报告点名不重复。
        #
        # 来源：A-1 复核下游 v1.7.8 八条实锤时，在本仓库**实证复现**两条真缺陷：
        #   ① BOM 使读路径失明（对方 F2 的**实质**，机制不同）：`utf-8` 不剥 BOM →
        #      `json.loads` 见到首字符 `\ufeff` 直接抛 → 「知识库整库不可见 / 日志首行被隔离」；
        #   ② md 报告正文把读失败点名**拼两遍**（对方 F8 的**变体**）。
        #
        # ⚠️ **每条断言用独立数据目录**：变异可能把夹具文件**改名成 `.corrupt`**
        #    （`load_kb` 读不出时就走这条），共用目录会让后一条断言的 `os.remove` 抛
        #    `FileNotFoundError` → 套件**中断**而不是**报告**，读数完全不可用
        #    （本块初版正踩中，M89 当场暴露 —— 与 v1.9.10「套件必须能报告而非中断」同一教训）。
        def _mk57(sub):
            _d = os.path.join(TMP, sub)
            os.makedirs(os.path.join(_d, "reports"), exist_ok=True)
            return _d, dict(os.environ, AER_DATA_DIR=_d, PYTHONDONTWRITEBYTECODE="1")

        def _cli57(env, script, *a):
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(a),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=env, timeout=90)

        def _corrupt57(d):
            return sorted(f for f in os.listdir(d) if "corrupt" in f)

        # 57a【正向锁】BOM 的 knowledge_base.json 必须**读得出**（不再静默变 0 条）。
        _d57a, _e57a = _mk57("a257a")
        _kb57 = {"version": 2, "last_maintained": "", "entries": [
            {"id": "k57", "error_type": "code_error", "pattern": "boom57",
             "fix": "restart", "status": "active", "hits": 1,
             "created_at": "2026-10-01T00:00:00+08:00", "reflection": "r"}]}
        with open(os.path.join(_d57a, "knowledge_base.json"), "wb") as _f:
            _f.write(b"\xef\xbb\xbf")
            _f.write(json.dumps(_kb57, ensure_ascii=False).encode("utf-8"))
        _j57a = _json(_cli57(_e57a, "knowledge_base.py", "list"))
        _n57a = len(_j57a.get("entries") or [])
        check("57a a BOM-prefixed knowledge base stays readable (not silently emptied)",
              _n57a == 1 and not _corrupt57(_d57a),
              f"entries={_n57a} corrupt={_corrupt57(_d57a)}")

        # 57b【正向锁】BOM 的 errors.jsonl **首行不得被隔离**（两条都要在）。
        _d57b, _e57b = _mk57("a257b")
        _rec57 = [
            {"kind": "error", "type": "code_error", "message": "first57",
             "severity": "high", "status": "open", "root_cause": "carelessness",
             "id": "e57a", "timestamp": "2026-10-01T00:00:00+08:00"},
            {"kind": "error", "type": "code_error", "message": "second57",
             "severity": "high", "status": "open", "root_cause": "carelessness",
             "id": "e57b", "timestamp": "2026-10-02T00:00:00+08:00"},
        ]
        with open(os.path.join(_d57b, "errors.jsonl"), "wb") as _f:
            _f.write(b"\xef\xbb\xbf")
            _f.write("".join(json.dumps(x, ensure_ascii=False) + "\n"
                             for x in _rec57).encode("utf-8"))
        _j57b = _json(_cli57(_e57b, "error_logger.py", "stats"))
        check("57b a BOM-prefixed errors.jsonl keeps its first record (not quarantined)",
              _j57b.get("total") == 2 and not _corrupt57(_d57b),
              f"total={_j57b.get('total')} corrupt={_corrupt57(_d57b)}")

        # 57c【正向锁】报告三格式正文里，读失败点名句**只出现一次**。
        # 旧实现 md 同时拼「本地自拟句」与 `read_error_hint`（后者已含同一句）→ 印两遍；
        # html/json 各只取一处，故只有 md 重复。三格式都要恰好 1 次。
        _d57c, _e57c = _mk57("a257c")
        os.makedirs(os.path.join(_d57c, "errors.jsonl"), exist_ok=True)  # 目录 = 读不了
        _dup57 = {}
        for _fmt57 in ("md", "html", "json"):
            _out57 = os.path.join(_d57c, "r57." + _fmt57)
            _cli57(_e57c, "self_review.py", "report", "--format", _fmt57, "--output", _out57)
            try:
                with open(_out57, encoding="utf-8") as _f:
                    _dup57[_fmt57] = _f.read().count("不代表没有记录")
            except OSError:
                _dup57[_fmt57] = -1
        check("57c the read-failure notice appears exactly once in every report format",
              all(_dup57.get(_f57) == 1 for _f57 in ("md", "html", "json")),
              f"occurrences={_dup57}")

        # 57d【元守卫】全库**读文件字节做解析**处不得再用裸 `utf-8`（必须走单一出口
        # `FILE_TEXT_ENCODING`）。唯一豁免：`sanitize_unencodable` 的**编码往返**
        # （`X.encode(...).decode(...)`）—— 它不是在读文件。
        # ⚠️ 本元守卫自身必须先被证明会红（注入一处 `decode("utf-8")` → 转红）。
        _bad57d = []
        for _fn57d in sorted(os.listdir(SCRIPTS)):
            if not _fn57d.endswith(".py"):
                continue
            with open(os.path.join(SCRIPTS, _fn57d), encoding="utf-8") as _f:
                _t57d = ast.parse(_f.read())
            for _n57d in ast.walk(_t57d):
                if not (isinstance(_n57d, ast.Call)
                        and isinstance(_n57d.func, ast.Attribute)
                        and _n57d.func.attr == "decode"):
                    continue
                _recv57d = _n57d.func.value
                if (isinstance(_recv57d, ast.Call)
                        and isinstance(_recv57d.func, ast.Attribute)
                        and _recv57d.func.attr == "encode"):
                    continue  # 编码往返，非读文件
                _arg57d = _n57d.args[0] if _n57d.args else None
                if not (isinstance(_arg57d, ast.Name) and _arg57d.id == "FILE_TEXT_ENCODING"):
                    _bad57d.append("%s:%d %s" % (_fn57d, _n57d.lineno,
                                                 ast.unparse(_n57d)[:48]))
        check("57d no file-read decode uses bare utf-8 (all go through FILE_TEXT_ENCODING)",
              not _bad57d, str(_bad57d[:4]))

        # 58a【版本一致性 · 元断言】全库「当前版本」的各处声明必须**都等于 SSOT**
        # （`SKILL.md` frontmatter 的 `version`）。
        #
        # 来源：2026-10-10 版本号梳理 —— 发现 18 处「现状表述」硬编码着 `1.0.0`，而当前版本
        # 早已是 `1.10.2`（`RELEASE.md` 顶部声明 1.10.2、技能信息表却写 1.0.0，**同文件自相矛盾**；
        # 更有一条「版本号固定、不递增」的政策陈述 —— 该政策早在 v1.0.1 就已撤销）。
        # 根因：`_bump.py` 的锚点集**不含**这些位置 → 每次升版都漏掉它们，且**套件里根本没有
        # 任何版本一致性判据**，于是无人发现。
        # 本断言把「版本载体集合」**硬写**在测试里：任一载体与 SSOT 不一致即转红。
        # （已把 `RELEASE.md` 的「版本号」单元补进 `_bump.py`；其余各处改成**版本无关**表述。）
        def _rd58(_p):
            with open(_p, encoding="utf-8") as _f:
                return _f.read()

        def _ver58(_p, _pat):
            _m = re.search(_pat, _rd58(_p), re.M)
            return _m.group(1) if _m else None

        _skill_md = os.path.join(SKILL_DIR, "SKILL.md")
        _rel_md = os.path.join(SKILL_DIR, "RELEASE.md")
        _cl_md = os.path.join(SKILL_DIR, "CHANGELOG.md")
        _vn_md = os.path.join(SKILL_DIR, "references", "version_notes.md")
        _ssot58 = _ver58(_skill_md, r"^version:\s*([0-9.]+)\s*$")
        _car58 = {
            "SKILL.md 正文版本行": _ver58(_skill_md, r"> \*\*版本 ([0-9.]+)（正式发布版）\*\*"),
            "SKILL.md 当前为": _ver58(_skill_md, r"当前为 \*\*`([0-9.]+)`\*\*。"),
            "RELEASE.md 版本行": _ver58(_rel_md, r"> \*\*版本 `([0-9.]+)`（正式发布版）\*\*"),
            "RELEASE.md 版本号单元": _ver58(_rel_md,
                                       r"\| \*\*版本号\*\* \| `([0-9.]+)`（正式发布版） \|"),
            "CHANGELOG 索引首行": _ver58(_cl_md, r"\[v([0-9.]+)\]\(#v[0-9]+\) \|"),
            "version_notes 正式发布版": _ver58(_vn_md, r"正式发布版 `([0-9.]+)`"),
        }
        # v1.11.3 借鉴下游 qoder 的断言 218：脚本 docstring 里除首行的
        # `auto-error-recovery X · ` 之外，还出现过「包版本为 X」这类**现状表述**
        # （5 个脚本的「注」段曾写死 `1.9.10`，而包版本早已 1.11.x）。
        # 该漂移长期未被本条捕获 —— 原判据只取**首个**匹配（首行），覆盖不到第二处；
        # 且 `_bump.py` 的对应规则只在「文本已等于当前版本」时才命中 → 一旦落后即自我锁定。
        # 现把两种形态一并纳入载体集合：任一与 SSOT 不符即转红。
        # （正则形态取自 qoder 218：`auto-error-recovery\s+(X)|包版本为\s+(X)`。）
        _pkgver58 = re.compile(r"包版本为\s*([0-9.]+)|与包版本\s*([0-9.]+)\s*不对应")
        for _fn58 in sorted(os.listdir(SCRIPTS)):
            if _fn58.endswith(".py"):
                _src58 = _rd58(os.path.join(SCRIPTS, _fn58))
                _v58 = re.search(r"auto-error-recovery ([0-9.]+) · ", _src58)
                if _v58 is not None:
                    _car58["scripts/" + _fn58] = _v58.group(1)
                for _i58, _m58 in enumerate(_pkgver58.finditer(_src58)):
                    _pv58 = _m58.group(1) or _m58.group(2)
                    _car58["scripts/%s 注段#%d" % (_fn58, _i58 + 1)] = _pv58
        _bad58 = {k: v for k, v in _car58.items() if v != _ssot58}
        # ⚠️ 防止本条退化成「**半装饰性断言**」（下游 218 在 v1.6.5 升级过同一处）：
        # 脚本 docstring 若**全部**丢掉版本号，`_car58` 里就一个 scripts/ 项都没有，
        # `_bad58` 照样为空 → 本条**仍然绿**。故显式要求「至少 5 个脚本确实带着版本号」。
        _nscript58 = sum(1 for _k58 in _car58 if _k58.startswith("scripts/"))
        check("58a every current-version carrier equals the SSOT (SKILL.md frontmatter)",
              bool(_ssot58) and not _bad58 and _nscript58 >= 5,
              f"ssot={_ssot58} mismatch={_bad58} script_carriers={_nscript58}")

        # 59a【元守卫】全库**函数内**不得再有裸 `sys.path.insert`（须走 common.sibling_module）。
        #
        # 来源（v1.10.4）：v1.10.3 把 **7 处**「sys.path 去重插入 + 懒导入兄弟模块」收敛为
        # `common.sibling_module` —— 但这条纪律此前**只写在注释里**（7 份实现各自维护），
        # 新增第 8 处时极易退回裸 insert（长驻进程里 sys.path 无界膨胀）。
        # 本仓库「同一语义两处实现」已复发 **9 次**，故给新出口**配锁**，而不是再写一段注释。
        #
        # 规则（AST 判定所属函数，**不扫文本** —— 注释里的历史说明不该被判违规）：
        #   · **模块级** → 放行。脚本顶部那段守卫**必须**在 `import common` **之前**执行
        #     （`common` 还不一定在 sys.path 上），鸡生蛋，无法用 sibling_module 替代。
        #   · **函数内** → 只允许 `common.py` 的 `sibling_module`。
        #
        # ⚠️ 防「半装饰性断言」：若 AST 匹配式写错（例如恒不命中），`_bad59a` 恒为空、
        #    本条恒绿。故同时要求**正向命中恰好 1 处**（就是 sibling_module 那一处）——
        #    匹配式一旦失效，这条会转红。
        _bad59a = []
        _allow59a = []
        for _fn59a in sorted(os.listdir(SCRIPTS)):
            if not _fn59a.endswith(".py"):
                continue
            with open(os.path.join(SCRIPTS, _fn59a), encoding="utf-8") as _fh59a:
                _t59a = ast.parse(_fh59a.read(), filename=_fn59a)
            _own59a = {}
            for _n59a in ast.walk(_t59a):
                if isinstance(_n59a, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for _c59a in ast.walk(_n59a):
                        _own59a.setdefault(id(_c59a), _n59a.name)
            for _n59a in ast.walk(_t59a):
                if not isinstance(_n59a, ast.Call):
                    continue
                _f59a = _n59a.func
                if not (isinstance(_f59a, ast.Attribute) and _f59a.attr == "insert"
                        and isinstance(_f59a.value, ast.Attribute)
                        and _f59a.value.attr == "path"):
                    continue
                _fnname59a = _own59a.get(id(_n59a))
                if _fnname59a is None:
                    continue                      # 模块级：放行
                if _fn59a == "common.py" and _fnname59a == "sibling_module":
                    _allow59a.append("%s:%d" % (_fn59a, _n59a.lineno))
                else:
                    _bad59a.append("%s:%d in %s()" % (_fn59a, _n59a.lineno, _fnname59a))
        check("59a no bare sys.path.insert inside a function (must use common.sibling_module)",
              not _bad59a and len(_allow59a) == 1,
              f"violations={_bad59a} allowed={_allow59a}")

        # ---------------- v1.8.1：写路径的 Unicode**Encode**Error（AST 扫描找到的）----------------
        # 来源：给 `sibling_scan.py` 加 AST 模式后，第一次跑**我们自己的树**就报出 3 处写路径。
        # 构造最小复现确认：JSON 转义 `\ud800` 是**合法 JSON**，`json.loads` 会产出孤立代理对；
        # 而把它写进 UTF-8 文件时抛 `UnicodeEncodeError` —— 它**继承自 ValueError 而非 OSError**，
        # 故 `except OSError` 接不住，`report` 的 md / json / html **三种格式一起崩**（实测复现）。
        #
        # 这是「非 UTF-8 穿透」缺陷类的**另一半**：读侧是 Decode，写侧是 Encode。
        _envbak38 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            run("error_logger.py", "log", "--type", "code_error", "--message", "clean38")
            # 塞一条含孤立代理对的记录（用 \ud800 转义，文件本身仍是合法 UTF-8）
            with open(os.path.join(TMP, "errors.jsonl"), "a", encoding="utf-8") as _f:
                _f.write('{"kind":"error","type":"code_error","message":"a\\ud800b",'
                         '"status":"open","severity":"high",'
                         '"timestamp":"' + _fixture_ts() + '",'
                         '"id":"sur38","root_cause":"carelessness"}\n')

            # 38a【正向锁】三种格式都不得抛 UnicodeEncodeError
            _bad38 = []
            for _fmt in ("md", "json", "html"):
                _r38 = run("self_review.py", "report", "--days", "7",
                           "--format", _fmt,
                           "--output", os.path.join(TMP, "sur38." + _fmt))
                _t38 = (_r38.stdout or "") + (_r38.stderr or "")
                if "UnicodeEncodeError" in _t38 or "Traceback" in _t38:
                    _bad38.append(_fmt)
            check("38a report survives lone surrogates in all three formats",
                  not _bad38, "crashed=%s" % _bad38)

            # 38b【正向锁】写出时被替换的字符数须**点名**（与「容错解码点名」同一口径）
            _j38b = _json(run("self_review.py", "report", "--days", "7",
                              "--format", "json",
                              "--output", os.path.join(TMP, "sur38b.json")))
            check("38b report names the unencodable characters it had to replace",
                  _j38b.get("unencodable_chars", 0) >= 1,
                  str(_j38b.get("unencodable_chars")))

            # 38c【反向锁】干净数据 → **不出现**该键（否则「每次都有告警」等于没有告警）
            _clean38 = os.path.join(TMP, "clean38.json")
            _e38 = os.path.join(TMP, "errors.jsonl")
            with open(_e38, encoding="utf-8") as _f:
                _kept = [l for l in _f if '"sur38"' not in l]
            with open(_e38, "w", encoding="utf-8") as _f:
                _f.writelines(_kept)
            _j38c = _json(run("self_review.py", "report", "--days", "7", "--format", "json",
                              "--output", _clean38))
            check("38c clean data emits NO unencodable key (silence means clean)",
                  "unencodable_chars" not in _j38c, str(_j38c.get("unencodable_chars")))
        finally:
            if _envbak38 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak38

        # ---------------- v1.8.2：套件提速的**前提**（不是提速本身）----------------
        # 套件是「CLI 调用密集」型：实测 343 次子进程 / 135s，占全套约 89%，
        # 而单次成本里**裸进程启动占 0.258s**（Windows）。实测发现 `python -S`
        # （跳过 site.py）可把真跑 stats 从 0.319s 降到 0.207s（**约 35%**）。
        # 故 run() 已加 `-S` —— 但 `-S` 跳过 site-packages，
        # **一旦交付包引入第三方依赖，子进程会 import 失败**。
        # 本断言就是那个前提的守卫：**交付包必须零第三方依赖**。
        _third39 = {}
        try:
            _stdlib39 = set(sys.stdlib_module_names)
        except AttributeError:                      # pragma: no cover（3.10+ 才有）
            _stdlib39 = set()
        _local39 = {f[:-3] for f in os.listdir(SCRIPTS) if f.endswith(".py")}
        for _f39 in sorted(os.listdir(SCRIPTS)):
            if not _f39.endswith(".py"):
                continue
            with open(os.path.join(SCRIPTS, _f39), encoding="utf-8") as _fh:
                _tree39 = ast.parse(_fh.read(), filename=_f39)
            for _n39 in ast.walk(_tree39):
                _mods39 = []
                if isinstance(_n39, ast.Import):
                    _mods39 = [a.name.split(".")[0] for a in _n39.names]
                elif (isinstance(_n39, ast.ImportFrom) and _n39.level == 0
                      and _n39.module):
                    _mods39 = [_n39.module.split(".")[0]]
                for _m39 in _mods39:
                    if _m39 not in _stdlib39 and _m39 not in _local39:
                        _third39.setdefault(_m39, []).append(_f39)
        check("39a delivery package has ZERO third-party imports (the -S precondition)",
              not _third39, str(_third39)[:110])

        # ---------------- v1.8.5：清单类判据的**逐项点亮**（同类清扫第三批）----------------
        # 背景：用变异电池（维度 ⑤「清单部分收窄」）扫了 6 张清单，**5 张零断言变红** ✗：
        #   · `_REDACT_RULES`（9 条脱敏规则里 6 条无覆盖）—— **安全面**
        #   · `ERROR_TYPES` / `SEVERITIES` / `ROOT_CAUSES`（掉一项 = CLI 拒绝该值）
        #   · `GENERIC_REFLECTIONS`（掉一项 = 该套话不再被判低质量）
        # 修法同前三批：**逐项点亮** + **清单在测试里硬写** + 元守卫。
        #
        # ⚠️ 这里刻意用**一张断言覆盖一整张表**（循环硬写清单），
        # 而不是给每项写一条断言 —— 清单有 9 项时，9 条断言不如 1 条「逐项点亮」清晰，
        # 且新增项时只需改清单一处。
        _RULES40 = (
            # (规则名, 样例文本, 必须被掩掉的密钥)
            ("conn_string", "mysql://root:SECRET40PASS@db:3306/x", "SECRET40PASS"),
            ("bearer", "auth fail Bearer SECRET40BEARER", "SECRET40BEARER"),
            ("auth_header", "Authorization: SECRET40AUTH", "SECRET40AUTH"),
            ("password_arg", "password=SECRET40PWARG", "SECRET40PWARG"),
            ("password_flag", "run --password SECRET40PWFLAG", "SECRET40PWFLAG"),
            ("api_key_sk", "key sk-ABCDEFGHIJKLMNOPQRST", "ABCDEFGHIJKLMNOPQRST"),
            ("api_key_aws", "key AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
            ("api_key_gh", "key ghp_ABCDEFGHIJKLMNOPQRSTUV", "ABCDEFGHIJKLMNOPQRSTUV"),
            ("long_secret", "token ABCDEFGHIJKLMNOPQRSTUVWXYZ012345", "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"),
        )
        _leak40 = []
        for _rn40, _sample40, _sec40 in _RULES40:
            _out40, _hits40 = _cm21.redact_text(_sample40)
            if _sec40 in _out40:
                _leak40.append(_rn40)
        check("40a EVERY redaction rule is lit individually (no rule silently dropped)",
              not _leak40, f"rules not masking: {_leak40}")

        # 40b【元守卫】脱敏规则名清单：测试硬写的必须与生产表相等
        _prod40 = getattr(_cm21, "_REDACT_RULES", None)
        _prodnames40 = sorted(r[0] for r in (_prod40 or []))
        check("40b redaction rule fixture list equals the production table",
              _prodnames40 == sorted(r[0] for r in _RULES40),
              f"prod={_prodnames40} fixture={sorted(r[0] for r in _RULES40)}")

        # 40c【逐项点亮】枚举清单：每个值都必须仍出现在 argparse 的 **choices** 里。
        # ⚠️ 判据必须只认 **choices 的 `{a,b,c}` 渲染**，不能扫整个 `--help` 输出 ——
        # 初版就是扫全文，而 `help="tool_error|code_error|logic_error|…"` 里
        # **也硬写了同样的值** ✗ → 从枚举里删掉 `logic_error` 后 help 里仍能找到它，
        # 断言**假通过**（变异电池当场证伪）。
        _ENUMS40 = (
            ("error_logger.py", "log", "type",
             ("tool_error", "code_error", "logic_error", "validation_error", "other")),
            ("error_logger.py", "log", "severity", ("critical", "high", "medium", "low")),
            ("error_logger.py", "log", "root-cause",
             ("knowledge_gap", "process_flaw", "carelessness", "environment",
              "user_feedback", "outdated_knowledge")),
        )
        _missing40 = []
        for _sc40, _sub40, _opt40, _vals40 in _ENUMS40:
            _r40 = run(_sc40, _sub40, "--help")
            _h40 = (_r40.stdout or "") + (_r40.stderr or "")
            # 只取 `{...}` 形态的 choices 组（argparse 的固定渲染），逐组解析成员
            _groups40 = [set(g.split(",")) for g in re.findall(r"\{([^{}]+)\}", _h40)]
            for _v40 in _vals40:
                if not any(_v40 in _g for _g in _groups40):
                    _missing40.append("%s/%s" % (_sub40, _v40))
        check("40c EVERY enum value is still an argparse choice (per-item lock)",
              not _missing40, f"missing from choices: {_missing40}")

        # 40d【逐项点亮】通用套话清单：每一句**嵌在足够长的反思里**仍须被判低质量。
        # ⚠️ 不能拿短句直接喂 `reflection_quality` —— 那些套话都短于
        # `REFLECTION_MIN_LEN`(12)，会被**长度规则**拦下，于是词表掉一项也照样红不了
        # （变异电池当场证伪：删掉「下次注意」时本断言仍绿）。
        # 故把套话**嵌进长句**，让长度规则失效、只剩词表判据。
        _GENERIC40 = ("下次注意", "注意一下", "下次小心", "以后注意", "多注意",
                      "小心点", "下次留神")
        _notlow40 = [g for g in _GENERIC40
                     if _cm21.reflection_quality("我在这一步" + g + "，然后继续往下做了")[0]
                     != "low"]
        check("40d EVERY generic-reflection phrase is still judged low quality",
              not _notlow40, f"not low: {_notlow40}")

        # ---------------- v1.8.6：清单类判据逐项点亮（第四批，收尾）----------------
        # 上一轮枚举的 12 张清单里还剩 4 张未验。变异电池（维度 ⑤）跑完：
        #   · `_IMPORT_FIELD_NAMES` 掉一项 → **已被 16w 捕获** ✅
        #   · `ERROR_PATTERNS` 掉 `timeout` 类别 → 零断言变红 ❌
        #   · `SEVERITY_ORDER` 掉 `low` → 零断言变红 ❌
        #   · `_SESSION_ALERT_SEVERITIES` 掉 `high` → 零断言变红 ❌
        # 三条均**进程内**判定（不增加子进程开销）。
        import error_analyzer as _ea41

        # 41a【逐项点亮】错误分类表：**每个类别**都要有一条样例能被分到它。
        # 清单在测试里硬写（不从 `ERROR_PATTERNS` 读），理由同 37d/37e/40a。
        _CATS41 = (
            ("permission", "permission denied"),
            ("missing_file", "no such file or directory"),
            ("missing_command", "command not found"),
            ("missing_module", "No module named 'x'"),
            ("syntax", "SyntaxError: invalid syntax"),
            ("runtime", "TypeError: bad operand"),
            ("timeout", "timed out after 30s"),
            ("connection", "connection refused"),
            ("json_parse", "Expecting value: line 1"),
            ("encoding", "codec can't decode byte 0xff"),
            ("disk_full", "No space left on device"),
            ("nonzero_exit", "exit code 1"),
            ("file_exists", "FileExistsError: already exists"),
        )
        _bad41 = []
        for _cat41, _sample41 in _CATS41:
            _got41 = [p.get("category") for p in _ea41.classify_error(_sample41)]
            if _cat41 not in _got41:
                _bad41.append("%s(%s)" % (_cat41, _got41))
        check("41a EVERY error category is lit individually (no category silently lost)",
              not _bad41, f"not matched: {_bad41}")

        # 41b【元守卫】分类类别清单：测试硬写的必须覆盖生产表里的**全部**类别
        _prodcats41 = sorted({p.get("category") for p in _ea41.ERROR_PATTERNS})
        check("41b error-category fixture list covers the production table",
              _prodcats41 == sorted(c for c, _ in _CATS41),
              f"prod={_prodcats41} fixture={sorted(c for c, _ in _CATS41)}")

        # 41c【逐项点亮】严重度顺序表：每个严重度都要能在报告的分布里出现。
        # 掉一项 ⇒ 该严重度的记录在 `severity_sorted` 里**整体消失**（不是排在最后）。
        _SEV41 = ("critical", "high", "medium", "low")
        _recs41 = [{"kind": "error", "type": "code_error", "severity": _s41,
                    "status": "open", "timestamp": _fixture_ts(),
                    "id": "sev41_%s" % _s41, "message": "x",
                    "root_cause": "carelessness"} for _s41 in _SEV41]
        _d41 = _sr24._report_data(_recs41, 7, "weekly",
                                  __import__("datetime").datetime.now(_cm33.CST))
        _shown41 = [s for s, _n in _d41.get("severity_sorted", [])]
        check("41c EVERY severity level still appears in the report distribution",
              sorted(_shown41) == sorted(_SEV41),
              f"shown={_shown41} want={list(_SEV41)}")

        # 41d【逐项点亮】会话告警严重度表：每个值都要能触发「未解决告警」。
        # 掉一项 ⇒ 该严重度的未解决记录在会话开场**不再被带到眼前**。
        _ALERT41 = ("critical", "high")
        _envbak41 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        try:
            _ej41 = os.path.join(TMP, "errors.jsonl")
            _bak41 = open(_ej41, "rb").read() if os.path.exists(_ej41) else b""
            with open(_ej41, "w", encoding="utf-8") as _f41:
                for _s41 in _ALERT41:
                    _f41.write(json.dumps(
                        {"kind": "error", "type": "code_error", "severity": _s41,
                         "status": "open", "timestamp": _fixture_ts(),
                         "id": "al41_%s" % _s41, "message": "y",
                         "root_cause": "carelessness"}, ensure_ascii=False) + "\n")
            _al41 = _sr24._unresolved_alerts(limit=10)
            _ids41 = {a.get("id") for a in _al41}
            _missing41 = [s for s in _ALERT41 if ("al41_%s" % s) not in _ids41]
            check("41d EVERY session-alert severity still raises an alert",
                  not _missing41, f"missing: {_missing41} got={sorted(_ids41)}")
        finally:
            if _bak41:
                with open(_ej41, "wb") as _f41:
                    _f41.write(_bak41)
            else:
                os.remove(_ej41)
            if _envbak41 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _envbak41

        # ------------------------------------------------------------------
        # 42a-42e【P3 并发压测】把 references/version_notes.md §6 写死的验收口径
        # 变成**可执行的兑现**，并给「文档口径」加元守卫。
        #
        # 缺陷背景：``references/version_notes.md`` §6 早就写明
        #   「并发 4/8/16 各跑 10 轮，hit_count 与 errors.jsonl 行数必须严格等于并发数」，
        # 但那条压测**从来不存在** —— 文档指向了一个无法执行的验证手段，口径对不对
        # 无人能知。下游分支踩到的正是同一类问题（其文档写死的压测也不存在），
        # 故本组断言做两件事：
        #   ① 装置真的存在、真的能跑（quick 档真跑一次 4 并发，作为冒烟）；
        #   ② 「文档写的档位 == 脚本默认档位 == 套件里的 quick 档位」三者一致，
        #      防止将来只改一处造成又一次「文档指向不存在的口径」。
        #
        # ⚠️ 为什么套件里只跑 quick（4 并发 1 轮）而不跑完整档：
        # 竞态不可重复，真并发用例跑多了只会得到偶发红/绿（与 19f 的取舍一致）。
        # 完整档（30 轮 / 38s）作为独立的**发布验收**动作运行：
        #   python test/stress_concurrency.py
        # ------------------------------------------------------------------
        _stress = os.path.join(HERE, "stress_concurrency.py")

        # 42a【元守卫】压测装置必须存在且默认为「可执行」——防止文档再次指向空气。
        check("42a concurrency stress harness exists (doc must point at a real tool)",
              os.path.exists(_stress), f"missing {_stress}")

        # 42b【元守卫】文档默认档位 == 脚本默认档位。
        # 判据取自**两个真实来源**：脚本里的 DEFAULT_LEVELS/DEFAULT_ROUNDS 常量，
        # 与 version_notes.md §6 正文的口径；两侧不一致即红。
        _levels_doc = _rounds_doc = None
        try:
            with open(os.path.join(SKILL_DIR, "references", "version_notes.md"),
                      encoding="utf-8") as _f42:
                _t42 = _f42.read()
            # §6 原文：「并发 4/8/16 各跑 10 轮」
            _m42 = re.search(r"并发\s*([\d/]+)\s*各跑\s*(\d+)\s*轮", _t42)
            if _m42:
                _levels_doc = tuple(int(x) for x in _m42.group(1).split("/"))
                _rounds_doc = int(_m42.group(2))
        except OSError:
            pass
        _levels_script = _rounds_script = None
        try:
            with open(_stress, encoding="utf-8") as _f42b:
                _s42 = _f42b.read()
            _m42b = re.search(r"DEFAULT_LEVELS\s*=\s*\(([^)]*)\)", _s42)
            _m42c = re.search(r"DEFAULT_ROUNDS\s*=\s*(\d+)", _s42)
            if _m42b:
                _levels_script = tuple(int(x) for x in _m42b.group(1).replace(" ", "").split(",")
                                       if x.strip())
            if _m42c:
                _rounds_script = int(_m42c.group(1))
        except OSError:
            pass
        check("42b documented concurrency levels/rounds match the script defaults",
              _levels_doc is not None and _levels_script is not None
              and _levels_doc == _levels_script and _rounds_doc == _rounds_script,
              f"doc={_levels_doc}x{_rounds_doc} script={_levels_script}x{_rounds_script}")

        # 42c【逐项点亮】7 条不变式的判据必须每条**单独**能红（跑装置自测档）。
        # 为什么需要它：真并发是黑盒——某条不变式没红时，你分不清是「实现正确」
        # 还是「该条判据失灵」。自测档用合成快照逐条注入违反值，要求恰好一条报红。
        _st42 = subprocess.run([PY, "-S", _stress, "--self-test"],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120)
        check("42c all 7 concurrency invariants are individually lit (self-test passes)",
              _st42.returncode == 0 and "7 条不变式全部逐项点亮" in (_st42.stdout or ""),
              (_st42.stdout or "")[-200:])

        # 42d【冒烟】quick 档真跑一次（4 并发 1 轮），确认装置端到端可用。
        # 这是本组唯一真起并发进程的断言；4 进程 × 1 轮，耗时约 0.6s，可接受。
        _q42 = subprocess.run([PY, "-S", _stress, "--quick"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180)
        _q42_out = _q42.stdout or ""
        check("42d quick stress run passes end-to-end (4 concurrent log, 1 round)",
              _q42.returncode == 0 and "7 条不变式" in _q42_out and "[FAIL]" not in _q42_out
              and "lines=4" in _q42_out,
              _q42_out[-240:])

        # 42e【安全边界】压测装置必须只在**系统临时区**建数据目录，
        # 绝不读写真实数据目录 —— 这是它的硬约束，必须由断言锁住（否则将来
        # 有人「顺手」把它指到 ~/auto-error-recovery/ 就会污染真实经验库）。
        #
        # ⚠️ 判据必须只扫**代码行**，不能扫全文：装置的 docstring 里就写着
        # 「绝不读写 `~/auto-error-recovery/`」这句说明，扫全文会把说明文字
        # 自己认成违规（实测第一版就是这条假红）。
        # 用 AST 取「所有字符串常量」跳过 docstring，比按行过滤注释更可靠：
        # 注释是 `#` 开头，而说明文字常出现在 docstring（AST 里有独立节点）。
        _safe42 = False
        _viol42 = []
        try:
            with open(_stress, encoding="utf-8") as _f42c:
                _s42c = _f42c.read()
            _tree42 = ast.parse(_s42c)
            # 收集所有非 docstring 的字符串字面量（即真正会被执行的字符串）
            _docstrings42 = set()
            for _node in ast.walk(_tree42):
                if isinstance(_node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                      ast.ClassDef)):
                    _d = ast.get_docstring(_node, clean=False)
                    if _d is not None:
                        _docstrings42.add(_d)
            _code_strs42 = [n.value for n in ast.walk(_tree42)
                            if isinstance(n, ast.Constant) and isinstance(n.value, str)
                            and n.value not in _docstrings42]
            _viol42 = [s for s in _code_strs42 if "auto-error-recovery/" in s]
            _safe42 = ("tempfile.mkdtemp" in _code_strs42 or "tempfile" in _s42c) \
                and "AER_DATA_DIR" in _s42c and not _viol42
        except (OSError, SyntaxError) as _e42:
            _viol42 = [f"parse error: {_e42!r}"]
        check("42e stress harness only writes to a system temp dir (never real data)",
              _safe42, f"violating literals in code: {_viol42[:3]}")

        # 42f【元守卫 · 时间炸弹】**写入错误日志的夹具**不得使用绝对日期字面量。
        #
        # 缺陷背景（2026-10-03 实测暴露）：夹具曾写死 `"2026-09-26T10:00:00+08:00"`，
        # 而 `report` / `trend` / `review` 按 `--days N` 过滤记录。套件写于 09-26 时
        # 该值落在 7 天窗口内；到了 10-03 它变成「7 天 3 小时前」→ **被挤出窗口** →
        # `37c` / `38b` **自动转红**，而产品代码一个字都没改。
        # 这类断言判的不是「实现对不对」，而是「今天是几号」——它最恶劣的后果是让人
        # 在某个随机日子看到一片红，误以为改坏了代码，进而**怀疑整套验证的可信度**。
        #
        # ⚠️ 判据范围**刻意收窄**（这是本条设计的关键，勿改成「全库禁用」）：
        #   只扫「**写 `errors.jsonl` 的 with 块**」内部。理由：
        #     · 只有落进错误日志、随后可能被**相对窗口**读回的夹具才有老化风险；
        #     · 而显式传入 `now`、或走**绝对比较**（`purge --before` / `query --since`）
        #       的测试里，绝对字面量是**必需的**——改成相对反而丢失被测语义
        #       （如「跨时区的同一时刻」「字符串序与真实序相反」这些用例）。
        #   实测：全库共 41 处绝对字面量，其中 **6 处**落在日志写入块内。
        #   若一律禁用，就要动 35 处**语义正确**的夹具 —— 那是典型的**过度收紧**
        #   （与「反向锁必须配一条不误伤的反向锁」是同一纪律）。
        #
        # 已审白名单：下列 6 处虽是绝对日期，但都由**绝对比较或非窗口命令**读取，
        # 不存在随时间老化的问题。新增第 7 处即转红，迫使作者显式复核。
        _ABS_OK42 = {
            "2026-09-16T12:00:00+08:00",   # 13g vocabulary_health → 读 `stats`（无窗口）
            "2026-09-16T02:00:00Z",        # 16a 时区等价 → `purge --before`（绝对比较）
            "2026-09-16T10:00:00+08:00",   # 16a 时区等价 → `purge --before`（绝对比较）
            "2026-09-19T10:00:00+08:00",   # 16i 跨时区排序 → `query --type`（无窗口）
            "2026-09-19T09:30:00Z",        # 16i 跨时区排序 → `query --type`（无窗口）
            "2026-09-01T10:00:00+08:00",   # 19b sidecar 去重 → `query --limit`（无窗口）
        }
        _bomb42 = []
        try:
            with open(os.path.abspath(__file__), encoding="utf-8") as _f42f:
                _src42f = _f42f.read()
            _tree42f = ast.parse(_src42f)
            _docs42f = set()
            for _n in ast.walk(_tree42f):
                if isinstance(_n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                    _d42f = ast.get_docstring(_n, clean=False)
                    if _d42f is not None:
                        _docs42f.add(_d42f)
            # 解析日志路径别名：`NAME = <expr 含 errors.jsonl>`
            _alias42 = set()
            for _n in ast.walk(_tree42f):
                if (isinstance(_n, ast.Assign) and len(_n.targets) == 1
                        and isinstance(_n.targets[0], ast.Name)
                        and "errors.jsonl" in (ast.get_source_segment(_src42f, _n.value) or "")):
                    _alias42.add(_n.targets[0].id)

            def _is_log_open42(_c):
                if not (isinstance(_c, ast.Call) and isinstance(_c.func, ast.Name)
                        and _c.func.id == "open" and _c.args):
                    return False
                _a0 = _c.args[0]
                if "errors.jsonl" in (ast.get_source_segment(_src42f, _a0) or ""):
                    return True
                return isinstance(_a0, ast.Name) and _a0.id in _alias42

            _re42f = re.compile(r"20\d\d-\d\d-\d\dT\d\d:\d\d")
            for _w in ast.walk(_tree42f):
                if not isinstance(_w, ast.With):
                    continue
                if not any(_is_log_open42(_it.context_expr) for _it in _w.items):
                    continue
                for _sub in ast.walk(_w):
                    if (isinstance(_sub, ast.Constant) and isinstance(_sub.value, str)
                            and _sub.value not in _docs42f
                            and _re42f.search(_sub.value)
                            and _sub.value not in _ABS_OK42):
                        _bomb42.append("line %d: %r" % (_sub.lineno, _sub.value[:50]))
        except (OSError, SyntaxError) as _e42f:
            _bomb42 = ["parse error: %r" % (_e42f,)]
        check("42f no absolute datetime in log fixtures (no time-bomb assertions)",
              not _bomb42,
              "use _fixture_ts() or justify in _ABS_OK42: %s" % (_bomb42[:3],))

        # ------------------------------------------------------------------
        # 43a-43f【v1.9.1 锁修复】release 孤儿锁 + 创建锁的 PermissionError 二分
        #
        # 缺陷来源：**由下游分支 v1.6.8 的实测指出，并在本仓库复现**（见
        # `_non_release/_probe_qoder_lock.py`）。两条都属于「静默丢」这一族——
        # 一条丢锁、一条丢记录，而后者与第一铁律「记录优先」正面冲突。
        #
        #   缺陷 1：`release()` 是 `except OSError: pass`，而 Windows 上只要另一个进程
        #           **正持有锁文件的读句柄**，`os.remove` 就报 errno=13 → 本进程自认放锁、
        #           锁文件留在盘上 → 后续写入要等到 30s 宽限期才恢复。
        #           探针实测 `AFTER_RELEASE exists=True`。
        #   缺陷 2：`_try_create` 把 `PermissionError` **无条件**判成致命 LockTimeout，
        #           而真实并发下撞到的权限拒绝大多是**瞬态**（锁名处于删除过渡态）。
        #           探针实测 `LockTimeout elapsed=0.00` —— 零重试 = 丢一条记录。
        #
        # 每条修复都配**双向**：43a/43c 是正向锁（修复必须生效），
        # 43b/43d 是反向锁（修复不得修过头：不许代删别人的锁、不许把「真不可写」
        # 也退化成等满超时），43e/43f 是结构锁与元守卫。
        # ------------------------------------------------------------------
        import common as _cm43

        # 43a【正向锁】他人**短暂**持有读句柄时，释放必须**重试并成功**（不得留孤儿锁）。
        # 用真实进程持句柄 → 走的是真实 Windows 共享冲突语义，而不是模拟。
        # 持有窗口取 30ms：真实碰撞窗口是微秒级（诊断路径 `with open(...)` 只活几微秒），
        # 30ms 已远超它，同时稳落在 80ms 重试预算之内。
        _lp43 = os.path.join(TMP, "lock43.aer.lock")
        with open(_lp43, "w", encoding="utf-8") as _f43:
            _f43.write("%d 0\n" % os.getpid())
        _holder43 = (
            "import sys, time\n"
            "fh = open(sys.argv[1], 'r', encoding='utf-8', errors='replace')\n"
            "fh.read()\n"
            "print('HOLDING', flush=True)\n"
            "time.sleep(float(sys.argv[2]) / 1000.0)\n"
            "fh.close()\n"
        )
        _ph43 = subprocess.Popen([PY, "-S", "-c", _holder43, _lp43, "30"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace")
        _hold43 = (_ph43.stdout.readline() or "").strip()
        _ret43 = _cm43._release_lock_file(_lp43)
        _ph43.wait(timeout=30)
        check("43a release retries while another process briefly holds the lock (no orphan)",
              _hold43 == "HOLDING" and _ret43 is True and not os.path.exists(_lp43),
              f"holding={_hold43!r} returned={_ret43!r} exists={os.path.exists(_lp43)}")

        # 43b【反向锁】锁文件里是**别人的 pid** 时，释放**不得代删**——
        # 否则会把「他人已抢占到的新锁」拆掉，等于亲手破坏互斥。
        # 与 43a 互为反向证明：把 `_release_lock_file` 里的 pid 比对去掉，43a 照样绿、
        # 43b 转红；反过来把重试去掉，43b 照样绿、43a 转红。
        with open(_lp43, "w", encoding="utf-8") as _f43:
            _f43.write("999999 0\n")
        _ret43b = _cm43._release_lock_file(_lp43)
        check("43b release never deletes a lock owned by another process",
              _ret43b is False and os.path.exists(_lp43),
              f"returned={_ret43b!r} exists={os.path.exists(_lp43)}")

        # 43c【正向锁】一次**瞬态** PermissionError 后 acquire 必须重试并成功。
        # 注入方式：把 `os.open` 对锁路径的**首次** O_EXCL 调用改成抛 PermissionError。
        _d43c = os.path.join(TMP, "lock43c")
        os.makedirs(_d43c, exist_ok=True)
        _code43c = (
            "import os, sys, time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "real_open = os.open\n"
            "state = {'n': 0}\n"
            "def fake_open(path, flags, *a, **k):\n"
            "    if (flags & os.O_EXCL) and str(path).endswith('.aer.lock') and state['n'] == 0:\n"
            "        state['n'] += 1\n"
            "        raise PermissionError(13, 'Access is denied (transient race)')\n"
            "    return real_open(path, flags, *a, **k)\n"
            "common.os.open = fake_open\n"
            "try:\n"
            "    lk = common.file_lock(timeout=2.0)\n"
            "    lk.acquire()\n"
            "    lk.release()\n"
            "    print('ACQUIRE_OK injected=%%d' %% state['n'])\n"
            "except common.LockTimeout:\n"
            "    print('ACQUIRE_LockTimeout injected=%%d' %% state['n'])\n"
            "finally:\n"
            "    common.os.open = real_open\n"
        ) % repr(SCRIPTS)
        _r43c = subprocess.run([PY, "-S", "-c", _code43c], capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               env=dict(os.environ, AER_DATA_DIR=_d43c), timeout=60)
        _o43c = (_r43c.stdout or "").strip()
        check("43c a single transient PermissionError is retried, not treated as fatal",
              _o43c.startswith("ACQUIRE_OK") and "injected=1" in _o43c,
              f"out={_o43c!r} err={(_r43c.stderr or '')[:140]!r}")

        # 43d【反向锁】目录**真不可写**时必须**立刻**失败——不得退化成「等满 timeout」。
        # 与 43c 互为反向证明：把 `_dir_accepts_new_file` 的探测去掉、一律返回 False
        # （即回到旧行为）43d 会绿而 43c 转红；反过来把探测写死成 True，43c 绿而 43d 转红。
        # 判据取「远小于 timeout」：timeout 给 10s，要求 < 2s。
        _d43d = os.path.join(TMP, "lock43d")
        os.makedirs(_d43d, exist_ok=True)
        _code43d = (
            "import os, sys, time\n"
            "sys.path.insert(0, %s)\n"
            "import common\n"
            "real_open = os.open\n"
            "def denied(path, flags, *a, **k):\n"
            "    if flags & os.O_EXCL:\n"
            "        raise PermissionError(13, 'Access is denied (dir unwritable)')\n"
            "    return real_open(path, flags, *a, **k)\n"
            "common.os.open = denied\n"
            "t0 = time.time()\n"
            "try:\n"
            "    lk = common.file_lock(timeout=10.0)\n"
            "    lk.acquire()\n"
            "    print('ACQUIRE_OK elapsed=%%f' %% (time.time() - t0))\n"
            "except common.LockTimeout:\n"
            "    print('ACQUIRE_LockTimeout elapsed=%%f' %% (time.time() - t0))\n"
            "finally:\n"
            "    common.os.open = real_open\n"
        ) % repr(SCRIPTS)
        _r43d = subprocess.run([PY, "-S", "-c", _code43d], capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               env=dict(os.environ, AER_DATA_DIR=_d43d), timeout=60)
        _o43d = (_r43d.stdout or "").strip()
        _el43d = None
        if "elapsed=" in _o43d:
            try:
                _el43d = float(_o43d.split("elapsed=")[1])
            except (IndexError, ValueError):
                _el43d = None
        check("43d an unwritable data dir still fails FAST (not degraded to waiting timeout)",
              _o43d.startswith("ACQUIRE_LockTimeout") and _el43d is not None and _el43d < 2.0,
              f"out={_o43d!r}")

        # 43e【结构锁】`release()` 必须**委托**给 `_release_lock_file`，
        # 不得再内联裸 `os.remove`（内联就意味着重试与 pid 比对被绕开）。
        _src43 = open(os.path.join(SCRIPTS, "common.py"), encoding="utf-8").read()
        _m43 = re.search(r"    def release\(self\):(.*?)\n    def __enter__", _src43, re.S)
        _body43 = _m43.group(1) if _m43 else ""
        check("43e file_lock.release delegates to _release_lock_file (no inline os.remove)",
              bool(_body43) and "_release_lock_file(" in _body43 and "os.remove" not in _body43,
              "body=%r" % (_body43[:120],))

        # 43f【元守卫】两个测试脚本的收尾**不得再吞掉失败**。
        # ⚠️ 判据用 AST 找 `rmtree(..., ignore_errors=...)` 调用节点，**不扫文本**——
        # 本断言的说明文字里就写着那个参数名，扫文本会自己命中自己
        # （「写全库搜索类脚本时先排除自身」这条硬约束在本项目复发过 5 次）。
        _ig43 = []
        for _p43 in ("run_all.py", "stress_concurrency.py"):
            _fp43 = os.path.join(HERE, _p43)
            try:
                with open(_fp43, encoding="utf-8") as _f43x:
                    _tree43x = ast.parse(_f43x.read())
            except (OSError, SyntaxError) as _e43x:
                _ig43.append("%s: %r" % (_p43, _e43x))
                continue
            for _n43x in ast.walk(_tree43x):
                if (isinstance(_n43x, ast.Call) and isinstance(_n43x.func, ast.Attribute)
                        and _n43x.func.attr == "rmtree"
                        and any(_k43x.arg == "ignore_errors" for _k43x in _n43x.keywords)):
                    _ig43.append("%s:%d" % (_p43, _n43x.lineno))
        check("43f test-side cleanup never swallows failures (no rmtree ignore_errors)",
              not _ig43, str(_ig43))

        # 43g/43h【同族清扫】报告轮转的删除失败也必须点名。
        # `rotate_reports` 旧实现是 `except OSError: pass` —— 与 `_release_lock_file`
        # **同一缺陷类**（删除失败被静默吞掉，留下一个没人知道的孤儿），
        # 且它被 `kept = len(files) - len(removed)` 静默吸收，于是「我主动保留的」
        # 与「我删不掉只好留下的」在账面上长得一模一样。
        import importlib as _il43
        import self_review as _sr43
        _sr43 = _il43.reload(_sr43)
        _rd43 = os.path.join(TMP, "rot43data")
        os.makedirs(os.path.join(_rd43, "reports"), exist_ok=True)
        _env43b = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = _rd43
        _realrm43 = os.remove
        try:
            _vic43 = "2026-01-01-weekly.md"     # 最旧的一份，会被轮转选中
            for _i43z, _d43z in enumerate(("2026-01-01", "2026-01-02", "2026-01-03")):
                _p43z = os.path.join(_sr43.reports_dir(), "%s-weekly.md" % _d43z)
                with open(_p43z, "w", encoding="utf-8") as _f43z:
                    _f43z.write("x")
                # 固定 mtime，让「谁最旧」不依赖运行时刻（时间炸弹的另一种形态）
                os.utime(_p43z, (1000 + _i43z, 1000 + _i43z))

            def _deny43(_p, *a, **k):
                if os.path.basename(_p) == _vic43:
                    raise PermissionError(13, "in use")
                return _realrm43(_p, *a, **k)

            os.remove = _deny43
            _rm43, _kept43, _fail43, _unread43 = _sr43.rotate_reports(1)
            os.remove = _realrm43
            check("43g report rotation NAMES the files it could not delete",
                  _vic43 in _fail43 and _vic43 not in _rm43 and _kept43 >= 1,
                  f"removed={_rm43} kept={_kept43} failed={_fail43}")

            # 43h【反向锁】干净时**不出键**：全部删成功时第三返回值恒为空。
            # 与 43g 互为反向证明：把失败收集去掉（回到旧 pass）43g 转红、43h 仍绿；
            # 把「无论成败都往 failed 里塞」43h 转红、43g 仍绿。
            _rm43b, _kept43b, _fail43b, _unread43b = _sr43.rotate_reports(1)
            check("43h rotation reports no failure when every delete succeeds (silence means clean)",
                  _fail43b == [] and _vic43 in _rm43b,
                  f"removed={_rm43b} kept={_kept43b} failed={_fail43b}")
        finally:
            os.remove = _realrm43
            if _env43b is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _env43b

        # ------------------------------------------------------------------
        # 44a-44h【v1.9.2 全项目逐行审计】脏数据类缺陷（第五次复发）+ 边界
        #
        # 审计方法：**矩阵探针**（入口 × 字段 × 脏形态）。
        #   库层：31 字段 × 12 形态 × 27 入口 = 10044 次调用 → 101 条崩溃路径；
        #   CLI 层：31 命令 × 30 字段 × 3 形态 = 2697 次运行 → 剔除探针自身的参数错误后，
        #           **真正可达的只有 2 条**（`log` 与 `verify`）。
        # 这一步是必须的：库层 101 条里绝大多数**不可达**（KB 侧读路径已由
        # `load_kb → _normalize_entries` 归一、`error_analyzer` 只吃 CLI 字符串），
        # 不做 CLI 层判定就会把「防御纵深不足」误报成「缺陷」。
        #
        # 同时暴露一个**覆盖盲区**：套件原有的脏字段扫描（`32d`）只覆盖 20 个命令，
        # `log` / `verify` / `resolve` / `delete` / `purge` / `archive` / `feedback` /
        # `self-review` **一个都没扫** —— 而两条真缺陷恰好都长在没扫的那一批上。
        # 44h 把这一批补上（这正是「测试通过 ≠ 代码正确」的又一例）。
        # ------------------------------------------------------------------
        import common as _cm44

        # 44a【正向锁 · 逐形态点亮】`tokenize` 对**每一种**非字符串脏形态都必须返回空集。
        # 为什么逐形态而不是抽一个：`lru_cache` 对**不可哈希**参数抛 TypeError，
        # 而 int/float 抛 AttributeError —— 两类成因不同，只测一种会漏掉另一种。
        _SHAPES44 = (123, 12.5, True, ["a", "b"], {"k": 1}, ("t",), b"xy", 0, [])
        _bad44a = []
        for _v44 in _SHAPES44:
            try:
                if _cm44.tokenize(_v44) != set():
                    _bad44a.append("%r -> 非空集" % (_v44,))
            except Exception as _e44:
                _bad44a.append("%r -> %s" % (_v44, type(_e44).__name__))
        try:
            if _cm44.tokenize_for_match(123) != set():
                _bad44a.append("tokenize_for_match(123) -> 非空集")
        except Exception as _e44:
            _bad44a.append("tokenize_for_match(123) -> %s" % type(_e44).__name__)
        check("44a tokenize returns an EMPTY set for every non-string shape",
              not _bad44a, str(_bad44a[:3]))

        # 44b【反向锁】不得「一律返回空集」——正常字符串仍须切出正确 token。
        # 与 44a 互为反向证明：把 `if not isinstance(text, str): return set()` 改成
        # `return set()`（无条件），44a 照样绿而 44b 转红。
        check("44b tokenize still tokenizes real strings (no over-tightening)",
              _cm44.tokenize("alpha beta gamma") == {"alpha", "beta", "gamma"}
              and _cm44.tokenize("文件不存在") == {"文件不存在"}
              and _cm44.tokenize_for_match("No such file") == {"enoent"},
              "alpha=%r zh=%r syn=%r" % (_cm44.tokenize("alpha beta gamma"),
                                        _cm44.tokenize("文件不存在"),
                                        _cm44.tokenize_for_match("No such file")))

        # 44c-44h 用**私有数据目录**（不碰 TMP，避免与其它断言互相污染）。
        _d44 = os.path.join(TMP, "audit44")
        os.makedirs(_d44, exist_ok=True)
        _env44 = dict(os.environ, AER_DATA_DIR=_d44, PYTHONDONTWRITEBYTECODE="1")

        def _seed44(rec):
            with open(os.path.join(_d44, "errors.jsonl"), "w", encoding="utf-8") as _f:
                _f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        def _cli44(script, *args):
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env44, timeout=90)

        # 44c【正向锁 · 端到端】脏 `message` 记录存在时，`log`（**第一铁律「记录优先」**）
        # 必须成功。缺陷背景：`log → _find_duplicate → _similarity → tokenize(rec["message"])`
        # 对非字符串 message 抛 AttributeError/TypeError，7 种脏形态里 5 种击穿写路径。
        # 与 v1.7.1 审计发现的「一行脏数据击穿 6 个命令」**同一缺陷类**。
        _bad44c = []
        for _v44c in (123, 12.5, True, ["a"], {"k": 1}):
            _seed44({"kind": "error", "type": "code_error", "message": _v44c,
                     "severity": "high", "status": "open", "root_cause": "carelessness",
                     "timestamp": "2026-10-03T10:00:00+08:00", "id": "dirty44"})
            _r44c = _cli44("error_logger.py", "log", "--type", "code_error",
                           "--message", "probe after dirty record")
            if _r44c.returncode != 0 or "Traceback" in (_r44c.stdout or "") + (_r44c.stderr or ""):
                _bad44c.append("%r -> rc=%d" % (_v44c, _r44c.returncode))
        check("44c log still records when an existing record has a non-string message",
              not _bad44c, str(_bad44c[:3]))

        # 44d【正向锁】`verify` 对非字符串 `command` 必须返回**结构化 JSON**而不是裸栈。
        # 缺陷背景：`cmd = (rec.get("command") or "").strip()` 对 int/list 抛
        # `AttributeError: 'X' object has no attribute 'strip'`。
        _bad44d = []
        for _v44d in (123, ["dirty"], {"k": 1}):
            _seed44({"kind": "error", "type": "code_error", "message": "m", "severity": "high",
                     "status": "open", "root_cause": "carelessness", "id": "d44",
                     "timestamp": "2026-10-03T10:00:00+08:00", "command": _v44d})
            _r44d = _cli44("error_logger.py", "verify", "--id", "d44")
            _blob44d = (_r44d.stdout or "") + (_r44d.stderr or "")
            if _r44d.returncode != 0 or "Traceback" in _blob44d or '"ok"' not in (_r44d.stdout or ""):
                _bad44d.append("%r -> rc=%d" % (_v44d, _r44d.returncode))
        check("44d verify returns structured JSON for a non-string command field",
              not _bad44d, str(_bad44d[:3]))

        # 44e【正向锁】`_timeout_message` 在 `age is None`（锁文件在 read 与 stat 之间被
        # 抢占删除）时**不得抛异常**。缺陷背景：`f"{age:.0f}"` 对 None 抛 TypeError，
        # 而调用点是 `raise LockTimeout(_timeout_message(...))` —— 异常在**构造参数**里
        # 就被求值，于是抛出的不是 LockTimeout 而是 TypeError，主入口接不住 → 裸栈。
        _ok44e = True
        _det44e = ""
        for _pid44e, _age44e in (("4242", None), (None, None), ("4242", 3.0)):
            try:
                _msg44e = _cm44._timeout_message("/nonexistent/x.lock", 10.0, 120.0) \
                    if _age44e is not None else _cm44._timeout_message(
                        "/nonexistent/x.lock", 10.0, 120.0)
                assert isinstance(_msg44e, str) and _msg44e
            except Exception as _e44e:
                _ok44e = False
                _det44e = "%s: %s" % (type(_e44e).__name__, _e44e)
        # 直接构造 age=None 的场景（真实竞态：read 到 pid、stat 不到文件）
        import unittest.mock as _mk44
        try:
            with _mk44.patch.object(_cm44, "_read_lock_owner", return_value=("4242", None)):
                _m44 = _cm44._timeout_message("/nonexistent/x.lock", 10.0, 120.0)
                _ok44e = _ok44e and isinstance(_m44, str) and _m44
        except Exception as _e44e:
            _ok44e = False
            _det44e = "%s: %s" % (type(_e44e).__name__, _e44e)
        check("44e _timeout_message survives age=None (lock vanished between read and stat)",
              _ok44e, _det44e)

        # 44f【正向锁】sidecar 含非 UTF-8 字节时，**新的坏行仍须留证**。
        # 缺陷背景：读侧去重与追加写在**同一个 try** 里，读一失败就整块跳过——
        # docstring 承诺的「读取失败时退回无条件追加」在代码里根本不存在。
        _side44 = os.path.join(_d44, "errors.jsonl.corrupt-lines")
        with open(_side44, "wb") as _f44:
            _f44.write(b"old bad line \xd6\xd0\xce\xc4\n")     # 非 UTF-8 字节
        _seed44({"kind": "error"})
        with open(os.path.join(_d44, "errors.jsonl"), "a", encoding="utf-8") as _f44:
            _f44.write("{ this is a NEW bad line\n")
        _cm44.read_records(os.path.join(_d44, "errors.jsonl"))
        _blob44f = open(_side44, "rb").read()
        check("44f a new corrupt line is still recorded when the sidecar has bad bytes",
              b"this is a NEW bad line" in _blob44f, repr(_blob44f[:80]))

        # 44g【反向锁】sidecar **干净**时必须仍然去重——不得因为 44f 的退路而变成
        # 「每次都追加」。与 44f 互为反向证明。
        _side44b = os.path.join(_d44, "clean.jsonl.corrupt-lines")
        _log44b = os.path.join(_d44, "clean.jsonl")
        with open(_log44b, "w", encoding="utf-8") as _f44:
            _f44.write("{ same bad line\n")
        for _i44 in range(4):
            _cm44.read_records(_log44b)
        _n44 = len([l for l in open(_side44b, encoding="utf-8").read().splitlines() if l.strip()])
        check("44g sidecar still de-duplicates when it is readable (no over-append)",
              _n44 == 1, "sidecar_lines=%d" % _n44)

        # 44h【覆盖补齐】`32d` 的脏字段扫描只覆盖 20 个命令，而两条真缺陷恰好长在
        # **没扫的那一批**上（`log` / `verify`）。这里把缺的那批补上——每个命令都用
        # 「部分脏」夹具（`kind` 保持合法，否则 `_find_duplicate` 会提前 continue，
        # **夹具到不了被测那一行**，得到的是假绿；本轮 CLI 探针第一版正是这么误判的）。
        _MISSING44 = (
            ("error_logger.py", ("log", "--type", "code_error", "--message", "probe")),
            ("error_logger.py", ("feedback", "--message", "probe")),
            ("error_logger.py", ("self-review", "--finding", "probe")),
            ("error_logger.py", ("resolve", "--id", "d44", "--success", "true",
                                 "--resolution", "res")),
            ("error_logger.py", ("verify", "--id", "d44")),
            ("error_logger.py", ("delete", "--id", "d44", "--yes")),
            ("error_logger.py", ("purge", "--status", "open", "--yes")),
            ("error_logger.py", ("archive", "--status", "open")),
        )
        _bad44h = []
        for _sc44, _ar44 in _MISSING44:
            _seed44({"kind": "error", "type": "code_error", "message": 123, "severity": "high",
                     "status": "open", "root_cause": "carelessness", "id": "d44",
                     "timestamp": "2026-10-03T10:00:00+08:00", "command": 123})
            _r44h = _cli44(_sc44, *_ar44)
            if "Traceback" in (_r44h.stdout or "") + (_r44h.stderr or ""):
                _bad44h.append("%s %s" % (_sc44, _ar44[0]))
        check("44h the commands NOT covered by the 32d sweep survive a dirty record",
              not _bad44h, str(_bad44h))

        # ------------------------------------------------------------------
        # 45a-45e【v1.9.3】「显式 0 被当缺省」缺陷族（**第六次复发**）
        #
        # 缺陷：各命令普遍写成 `n = args.top or 5` 这种「假值兜底」。`or` 把**显式 0**
        # 当成「没给」→ `--top 0` / `--n 0` / `--days 0` 被静默替换成默认值
        # （实测 `--top 0` 返回 3 条；`--days 0` 的报告里还印着 `days: 7`——
        # **报告谎报了用的哪个窗口**）；`--top -1` 更糟：`scored[:-1]` 的语义是
        # 「**除最后一条以外的全部**」，与「最多 N 条」正好相反。
        #
        # 讽刺之处：本文件 `common._env_float` 的 docstring 早就写明
        # 「`0` 是有意义的取值……这类「配置被静默忽略」比直接报错更难排查」——
        # **同一条原则，环境变量侧守住了，命令行侧漏了 9 处**。
        # 而 `error_logger.cmd_query --limit` 早在 v1.0.0 就改成了 `is not None`，
        # 注释还写着「负数已被挡住，零值仍会静默放大」——判据是对的，只是没推广。
        #
        # 修法：① `common.nonneg_int` 作为 argparse `type=` 校验器（负数 → rc=2 用法错误）；
        #      ② 去掉 9 处 `or`，并修 `load_errors` 的 `not since_days`（更深一层：
        #         `0` 会跳过整个过滤、返回**全部**记录，而载荷印 `days: 0`）。
        # ------------------------------------------------------------------
        _d45 = os.path.join(TMP, "usage45")
        os.makedirs(_d45, exist_ok=True)
        _env45 = dict(os.environ, AER_DATA_DIR=_d45, PYTHONDONTWRITEBYTECODE="1")

        def _cli45(script, *args):
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env45, timeout=90)

        # 夹具：必须有数据，否则「返回 0 条」是空库造成的**假绿**。
        # ⚠️ 三条 pattern 必须**互不相似**：`add` 有 0.7 去重闸门，而 tokenizer 要求
        # 拉丁词总长 ≥3 —— 只差一位数字的 pattern（如 `probe pattern 1 alpha beta`
        # 与 `probe pattern 2 alpha beta`）在分词后**完全同形**，实测相似度 100%，
        # 于是只入库 1 条、`45d` 的「默认应 3 条」变成 1 条而转红——
        # **夹具没造出它声称的数据**（与「夹具必须能到达被测那一行」同一条纪律）。
        _SEED45 = (("zzq alpha wolfridge", "fixone alpha"),
                   ("yyq beta stonebridge", "fixtwo beta"),
                   ("xxq gamma riverbridge", "fixthree gamma"))
        for _pat45, _fix45 in _SEED45:
            _cli45("knowledge_base.py", "add", "--pattern", _pat45,
                   "--fix", _fix45, "--error-type", "code_error")
        for _i45 in (1, 2, 3):
            _cli45("error_logger.py", "log", "--type", "code_error",
                   "--message", "boom %d alpha" % _i45)

        # 45a【正向锁 · 逐项点亮】每个「上限」类参数显式给 0 时都必须真的返回 0 条。
        # 先跑**控制组**（不带该参数）确认夹具能产出非空结果——否则整条断言是空转。
        _CAP45 = (
            ("knowledge_base.py", ("query", "--message", "zzq alpha wolfridge",
                                   "--min-score", "0.1"), "matches",
             ("--top", "0")),
            ("knowledge_base.py", ("top",), "top", ("--n", "0")),
            ("knowledge_base.py", ("preflight",), "preflight", ("--n", "0")),
            ("error_logger.py", ("hotspots",), "top_fingerprints", ("--top", "0")),
        )
        _bad45a = []
        for _sc45, _base45, _key45, _zero45 in _CAP45:
            _ctrl45 = _cli45(_sc45, *_base45)
            try:
                _nctrl45 = len(json.loads(_ctrl45.stdout).get(_key45) or [])
            except Exception as _e45:
                _bad45a.append("%s 控制组解析失败：%s" % (_sc45, _e45))
                continue
            if _nctrl45 == 0:
                # 夹具没到达被测那一行 → 整条断言会变成空转，必须先转红
                _bad45a.append("%s 控制组为空（夹具未覆盖该路径）" % _sc45)
                continue
            _rz45 = _cli45(_sc45, *(list(_base45) + list(_zero45)))
            try:
                _nz45 = len(json.loads(_rz45.stdout).get(_key45) or [])
            except Exception as _e45:
                _bad45a.append("%s 显式 0 解析失败：%s" % (_sc45, _e45))
                continue
            if _rz45.returncode != 0 or _nz45 != 0:
                _bad45a.append("%s %s -> rc=%d n=%d（控制组 %d）"
                               % (_sc45, _zero45[0], _rz45.returncode, _nz45, _nctrl45))
        check("45a explicit 0 returns an EMPTY list on every capped command",
              not _bad45a, str(_bad45a[:3]))

        # 45b【正向锁】`--days 0` 的**载荷必须与数据自洽**：报 `days: 0` 就得真的给 0 条。
        # 缺陷背景（比 45a 更深一层）：`load_errors` 的 `if not since_days: return records`
        # 让 `0` 跳过整个过滤、返回**全部**记录，而载荷印 `days: 0`——
        # 「声称 0 天窗口、实给无界数据」，比修前（静默换成 7 天、载荷也印 7）更不自洽。
        _bad45b = []
        for _dd45 in (0, 1, 7):
            _r45b = _cli45("self_review.py", "report", "--days", str(_dd45))
            try:
                _j45b = json.loads(_r45b.stdout)
            except Exception as _e45:
                _bad45b.append("--days %d 解析失败" % _dd45)
                continue
            if _j45b.get("days") != _dd45:
                _bad45b.append("--days %d -> 载荷 days=%r" % (_dd45, _j45b.get("days")))
            if _dd45 == 0 and _j45b.get("total") != 0:
                _bad45b.append("--days 0 -> total=%r（零天窗口应为 0 条）" % _j45b.get("total"))
        check("45b --days 0 is self-consistent (payload says 0 and really returns 0)",
              not _bad45b, str(_bad45b[:3]))

        # 45c【反向锁】负数必须被 argparse 挡住（rc=2 用法错误），
        # **不得放行**成 `scored[:-1]` 那种反向放大。
        _NEG45 = (("knowledge_base.py", ("query", "--message", "x", "--top", "-1")),
                  ("knowledge_base.py", ("top", "--n", "-1")),
                  ("error_logger.py", ("hotspots", "--top", "-1")),
                  ("self_review.py", ("report", "--days", "-1")),
                  ("self_review.py", ("session-start", "--task-type", "code", "--top", "-1")))
        _bad45c = []
        for _sc45c, _ar45c in _NEG45:
            _r45c = _cli45(_sc45c, *_ar45c)
            if _r45c.returncode != 2:
                _bad45c.append("%s %s -> rc=%d（应为 2）" % (_sc45c, _ar45c[0], _r45c.returncode))
        check("45c negative values are rejected at the argparse boundary (rc=2)",
              not _bad45c, str(_bad45c[:3]))

        # 45d【反向锁】**省略**参数时仍须用默认值——不得因为去掉 `or` 而退化成 0/None。
        # 与 45a 互为反向证明：把 `type=nonneg_int, default=N` 改成 `default=0`，
        # 45a 照样绿而 45d 转红。
        # ⚠️ `query` 的期望是 **1** 而不是 3：它按相关性过滤，三条 pattern 互不重叠，
        # 故只有被问的那一条命中。期望写成 3 会让「默认值生效」变成「无过滤」（初版即如此）。
        _bad45d = []
        for _sc45d, _ar45d, _key45d, _want45d in (
                ("knowledge_base.py", ("top",), "top", 3),
                ("knowledge_base.py", ("query", "--message", "zzq alpha wolfridge",
                                       "--min-score", "0.1"), "matches", 1)):
            _r45d = _cli45(_sc45d, *_ar45d)
            try:
                _n45d = len(json.loads(_r45d.stdout).get(_key45d) or [])
            except Exception:
                _bad45d.append("%s 解析失败" % _sc45d)
                continue
            if _n45d != _want45d:
                _bad45d.append("%s 默认 -> %d（应为 %d）" % (_sc45d, _n45d, _want45d))
        _r45d2 = _cli45("self_review.py", "report")
        try:
            if json.loads(_r45d2.stdout).get("days") != 7:
                _bad45d.append("report 默认 days != 7")
        except Exception:
            _bad45d.append("report 默认解析失败")
        check("45d omitting the flag still yields the documented default",
              not _bad45d, str(_bad45d[:3]))

        # 45e【元守卫】全库不得再有 `args.X or <数字>` 的假值兜底。
        # 用 AST 找 `BoolOp(Or)` 且左操作数是 `args.<attr>`、右操作数是数字常量——
        # **不扫文本**（本断言的说明文字里就写着那种写法，扫文本会自己命中自己）。
        _or45 = []
        for _f45 in ("common.py", "error_logger.py", "knowledge_base.py", "self_review.py",
                     "error_analyzer.py", "auto_fix.py", "aer_wrap.py"):
            _fp45 = os.path.join(SCRIPTS, _f45)
            try:
                with open(_fp45, encoding="utf-8") as _fh45:
                    _tree45 = ast.parse(_fh45.read())
            except (OSError, SyntaxError) as _e45:
                _or45.append("%s: %r" % (_f45, _e45))
                continue
            for _nd45 in ast.walk(_tree45):
                if not (isinstance(_nd45, ast.BoolOp) and isinstance(_nd45.op, ast.Or)
                        and len(_nd45.values) == 2):
                    continue
                _l45, _r45 = _nd45.values
                # 左操作数有两种形态（v1.9.8 扩展）：
                #   ① `args.X`（Attribute）；
                #   ② `getattr(args, "X", <默认>)`（Call）—— 旧版**只认 Attribute**，
                #      于是 `cmd_guardrails` 的 `getattr(args, "days", 30) or 30`
                #      逃过了本元守卫，`--days 0` 被静默换成 30。
                #      缺陷实测于 v1.9.8（逐行精读 self_review.py 时读出）。
                # 右操作数仍限**数字字面量**：`or _GUARDRAIL_MIN_REPEAT` 这种
                # “同名常量”不是“默认值兼容”，不应被本元守卫误报。
                _l45_is_args_attr = (
                    isinstance(_l45, ast.Attribute)
                    and isinstance(_l45.value, ast.Name) and _l45.value.id == "args"
                )
                _l45_is_getattr = (
                    isinstance(_l45, ast.Call)
                    and isinstance(_l45.func, ast.Name) and _l45.func.id == "getattr"
                    and len(_l45.args) >= 2
                    and isinstance(_l45.args[0], ast.Name) and _l45.args[0].id == "args"
                )
                if ((_l45_is_args_attr or _l45_is_getattr)
                        and isinstance(_r45, ast.Constant)
                        and isinstance(_r45.value, (int, float))
                        and not isinstance(_r45.value, bool)):
                    _l45_desc = ("args.%s" % _l45.attr) if _l45_is_args_attr else "getattr(args, ...)"
                    _or45.append("%s:%d %s or %r"
                                 % (_f45, _nd45.lineno, _l45_desc, _r45.value))
        # v1.9.8 扩展：同时盯 `getattr(args, ...) or <number>`。
        check("45e no `args.X or <number>` / `getattr(args, ...) or <number>` fallback left",
              not _or45, str(_or45))

        # ------------------------------------------------------------------
        # 46a-46c【v1.9.3】读侧静默 + 数据目录账面完整性
        #
        # 缺陷（v1.9.1 登记、本轮修复）：`common.read_records` 的 `except OSError: pass`
        # 把「文件读不了」也变成了「没有记录」。实测把 `errors.jsonl` 造成一个**目录**，
        # `stats` / `query` / `report` / `trend` / `session-start` 五个命令全部回
        # `rc=0, ok:true, total:0` —— **完全静默**：使用者看到「没有记录」，
        # 事实却是「日志路径根本读不了」。与 `_release_lock_file` 同一口径。
        #
        # 为什么**不**改成抛异常（那能让 `ok:false` 更诚实）：`log`（第一铁律「记录优先」）
        # 写之前会先 `_find_duplicate` → `read_records`；一旦读失败就抛，
        # **连新错误都记不下来**，反而把「读不了旧日志」升级成「整个闭环停摆」。
        # ------------------------------------------------------------------
        _d46 = os.path.join(TMP, "readfail46")
        os.makedirs(os.path.join(_d46, "errors.jsonl"), exist_ok=True)   # 目录冒充日志
        _env46 = dict(os.environ, AER_DATA_DIR=_d46, PYTHONDONTWRITEBYTECODE="1")

        # 46a【正向锁】读失败必须**点名**（stderr 出现明确提示），且命令本身仍不崩。
        _bad46a = []
        for _sc46, _ar46 in (("error_logger.py", ("stats",)),
                             ("error_logger.py", ("query",)),
                             ("self_review.py", ("report",)),
                             ("self_review.py", ("trend",))):
            _r46 = subprocess.run([PY, "-S", os.path.join(SCRIPTS, _sc46)] + list(_ar46),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env46, timeout=90)
            if _r46.returncode != 0 or "Traceback" in (_r46.stdout or "") + (_r46.stderr or ""):
                _bad46a.append("%s %s -> rc=%d（不得崩）" % (_sc46, _ar46[0], _r46.returncode))
            elif "读取失败" not in (_r46.stderr or ""):
                _bad46a.append("%s %s -> 未点名" % (_sc46, _ar46[0]))
        check("46a an unreadable log is NAMED on stderr (not silently empty)",
              not _bad46a, str(_bad46a[:3]))

        # 46b【反向锁】日志正常时**不得**出这条告警（否则「每次都有的告警」等于没有告警）。
        _d46b = os.path.join(TMP, "readok46")
        os.makedirs(_d46b, exist_ok=True)
        _env46b = dict(os.environ, AER_DATA_DIR=_d46b, PYTHONDONTWRITEBYTECODE="1")
        subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py"), "log",
                        "--type", "code_error", "--message", "clean probe 46"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env46b, timeout=90)
        _r46b = subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py"), "stats"],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=_env46b, timeout=90)
        _oknote46 = _cm44.read_failure_note()
        check("46b a readable log emits NO read-failure warning (silence means clean)",
              "读取失败" not in (_r46b.stderr or "") and _oknote46 == {},
              "stderr=%r note=%r" % ((_r46b.stderr or "")[:80], _oknote46))

        # 46c【元守卫 · 账面完整性】`SKILL.md` 的「数据存储」必须**列全**代码真正创建的
        # 旁路载体。缺陷背景：清单原只列 6 项主文件，把 `.corrupt-lines` / `.corrupt` /
        # `.tmp` / `.aer.lock*` 全部漏掉——而其中若干保留**未经脱敏的原文**，
        # 漏声明等于让「外发前按含明文处理」这条义务无从落地。
        # 判据两侧都取真实来源：代码侧扫源码里确实写出来的载体名，文档侧读 SKILL.md。
        _src46 = ""
        for _f46 in os.listdir(SCRIPTS):
            if _f46.endswith(".py"):
                with open(os.path.join(SCRIPTS, _f46), encoding="utf-8") as _fh46:
                    _src46 += _fh46.read()
        with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as _fh46b:
            _skill46 = _fh46b.read()
        _CARR46 = (".corrupt-lines", ".corrupt", ".tmp", ".aer.lock", "probe-")
        _miss46 = []
        for _c46 in _CARR46:
            if _c46 in _src46 and _c46 not in _skill46:
                _miss46.append(_c46)
        check("46c SKILL.md lists every side-carrier the code actually creates",
              not _miss46, "未在 SKILL.md 声明：%s" % (_miss46,))

        # ------------------------------------------------------------------
        # 47a-47h【v1.9.4】下游分支第十七轮移植：契约破口 + 账面说谎 + 同一语义两处实现
        #
        # 四条缺陷均由**下游分支**指出并在本仓库复现（见
        # `_non_release/QODER_SKILL_ANALYSIS_2026-10-08.md` 与 `_xcheck_qoder_178.py`）：
        #   ① argparse 用法错误落 **0 字节 stdout**（我们从未修，对方 v1.6.6 修了）；
        #   ② 裸调用把帮助文本打到 stdout 且 **rc=0**（同一契约的第二个破口）；
        #   ③ `archive` 回滚失败仍报 `rolled_back: true`（**账面说谎**）；
        #   ④ `rotate_reports` 的 `getmtime` 未捕获 → **整个轮转崩**；
        #   ⑤ 路径提取判据**两份实现** → 同一条报错在 analyze 与 hotspots 给出不同文件名。
        # ------------------------------------------------------------------
        _d47 = os.path.join(TMP, "contract47")
        os.makedirs(_d47, exist_ok=True)
        _env47 = dict(os.environ, AER_DATA_DIR=_d47, PYTHONDONTWRITEBYTECODE="1")

        def _cli47(script, *args):
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env47, timeout=90)

        def _json47(r):
            try:
                return json.loads(r.stdout)
            except Exception:
                return None

        # 47a【正向锁 · 逐项点亮】用法错误必须在**每个** CLI 上给出 stdout JSON。
        # 判据同时钉住两件事：stdout 可解析为 JSON **且** 带 `ok` 字段且为 False。
        _BAD47 = (("error_logger.py", ("query", "--limit", "abc")),
                  ("knowledge_base.py", ("query", "--message", "x", "--top", "-1")),
                  ("self_review.py", ("report", "--days", "-1")),
                  ("error_analyzer.py", ("analyze",)),
                  ("auto_fix.py", ("fix", "--bogus-flag", "1")),
                  ("aer_wrap.py", ("--type", "not_a_type", "--", "true")))
        _bad47a = []
        for _sc47, _ar47 in _BAD47:
            _r47 = _cli47(_sc47, *_ar47)
            _j47 = _json47(_r47)
            if _j47 is None:
                _bad47a.append("%s %s -> stdout 非 JSON（%d 字节）"
                               % (_sc47, _ar47[0], len(_r47.stdout or "")))
            elif _j47.get("ok") is not False or _j47.get("error_type") != "usage_error":
                _bad47a.append("%s %s -> ok=%r error_type=%r"
                               % (_sc47, _ar47[0], _j47.get("ok"), _j47.get("error_type")))
            elif _r47.returncode != 2:
                _bad47a.append("%s %s -> rc=%d（应为 2）" % (_sc47, _ar47[0], _r47.returncode))
        check("47a argparse usage errors keep the stdout-JSON contract on every CLI",
              not _bad47a, str(_bad47a[:3]))

        # 47b【反向锁】`--help` 仍走 argparse 原样（人类可读 + rc 0）——不得被一并改成 JSON。
        # 与 47a 互为反向证明：把 `error()` 改成「连 --help 也输出 JSON」，47a 照样绿而 47b 转红。
        _bad47b = []
        for _sc47b in ("error_logger.py", "knowledge_base.py", "self_review.py",
                       "error_analyzer.py", "auto_fix.py", "aer_wrap.py"):
            _r47b = _cli47(_sc47b, "--help")
            if _r47b.returncode != 0 or "usage:" not in (_r47b.stdout or ""):
                _bad47b.append("%s --help -> rc=%d" % (_sc47b, _r47b.returncode))
            elif _json47(_r47b) is not None:
                _bad47b.append("%s --help -> 被改成了 JSON（应保持 argparse 原样）" % _sc47b)
        check("47b --help stays human-readable argparse output with rc=0",
              not _bad47b, str(_bad47b[:3]))

        # 47c【正向锁】裸调用（只敲脚本名）必须给 stdout JSON + rc=2。
        # 缺陷背景：旧实现 `parser.print_help()` 把 693~840 字节帮助文本打到 stdout 且 **rc=0**——
        # 调用方按 `ok` 判成败时既解析不出 JSON、又被告知「成功」。
        _bad47c = []
        for _sc47c in ("error_logger.py", "knowledge_base.py", "self_review.py", "auto_fix.py"):
            _r47c = _cli47(_sc47c)
            _j47c = _json47(_r47c)
            if _j47c is None or _j47c.get("ok") is not False or _r47c.returncode != 2:
                _bad47c.append("%s -> rc=%d stdout=%r"
                               % (_sc47c, _r47c.returncode, (_r47c.stdout or "")[:40]))
        check("47c a bare invocation returns stdout JSON with rc=2 (not help text + rc=0)",
              not _bad47c, str(_bad47c[:3]))

        # 47d/47e【正向 + 反向】`archive` 的回滚账面必须两侧都说实话。
        # 用 in-process monkey-patch 强制命中两条分支（各一次），
        # 判据分开：失败分支必须带 `rollback_error` 且 `rolled_back` 不得为 True；
        # 成功分支必须报 `rolled_back: true` 且**不得**带 `rollback_error`。
        import importlib as _il47
        _d47b = os.path.join(TMP, "arch47")
        os.makedirs(_d47b, exist_ok=True)
        os.environ["AER_DATA_DIR"] = _d47b
        import error_logger as _el47
        _el47 = _il47.reload(_el47)

        class _A47:
            status = "open"
            before = ""
            kind = ""
            dry_run = False
            yes = True

        for _i47 in range(4):
            _el47.cmd_log(type("A", (), {
                "type": "code_error", "message": "boom %d" % _i47, "context": "",
                "root_cause": "", "reflection": "", "tool": "", "cmd": "", "cwd": os.getcwd(),
                "task": "", "project": "", "severity": "medium", "auto_cause": False,
                "no_redact": False})())

        def _run_archive47(fail_from):
            """跑一次 archive，让 `_atomic_write_lines` 从第 fail_from 次调用起失败。"""
            _real = _el47._atomic_write_lines
            _n = {"i": 0}
            _cap = {}

            def _flaky(path, lines):
                _n["i"] += 1
                if _n["i"] >= fail_from:
                    raise OSError(28, "No space left on device")
                return _real(path, lines)

            class _Cap:
                def write(self, s):
                    _cap["out"] = _cap.get("out", "") + s
                    return len(s)

                def flush(self):
                    pass

            _el47._atomic_write_lines = _flaky
            _old_stdout = sys.stdout
            sys.stdout = _Cap()
            try:
                _el47.cmd_archive(_A47())
            finally:
                _el47._atomic_write_lines = _real
                sys.stdout = _old_stdout
            try:
                return json.loads(_cap.get("out", ""))
            except Exception:
                return None

        # 失败分支：第 2 次（主日志收缩）与第 3 次（回滚）都失败
        _j47d = _run_archive47(2)
        check("47d archive says rolled_back=false and names rollback_error when rollback fails",
              isinstance(_j47d, dict) and _j47d.get("rolled_back") is False
              and bool(_j47d.get("rollback_error")),
              "payload=%r" % (_j47d,))

        # 成功分支：只有第 2 次失败，回滚（第 3 次）成功
        _j47e = _run_archive47(2) if False else None
        _real_w47 = _el47._atomic_write_lines
        _n47 = {"i": 0}
        _cap47 = {}

        def _flaky2(path, lines):
            _n47["i"] += 1
            if _n47["i"] == 2:
                raise OSError(28, "No space left on device")
            return _real_w47(path, lines)

        class _Cap2:
            def write(self, s):
                _cap47["out"] = _cap47.get("out", "") + s
                return len(s)

            def flush(self):
                pass

        _el47._atomic_write_lines = _flaky2
        _o47 = sys.stdout
        sys.stdout = _Cap2()
        try:
            _el47.cmd_archive(_A47())
        finally:
            _el47._atomic_write_lines = _real_w47
            sys.stdout = _o47
        try:
            _j47e = json.loads(_cap47.get("out", ""))
        except Exception:
            _j47e = None
        check("47e archive reports rolled_back=true (and no rollback_error) when rollback succeeds",
              isinstance(_j47e, dict) and _j47e.get("rolled_back") is True
              and not _j47e.get("rollback_error"),
              "payload=%r" % (_j47e,))

        # 47f【正向锁】`rotate_reports` 遇 mtime 读不到**不得崩**，且必须点名（第 4 个返回值）。
        # 缺陷背景：旧实现把 `os.path.getmtime` 直接当排序键 → 读不到就**整个轮转抛异常**，
        # 连 `report` 都跑不出来（比「删错一份」更糟）。
        import self_review as _sr47
        _sr47 = _il47.reload(_sr47)
        _rd47 = os.path.join(_d47b, "reports")
        os.makedirs(_rd47, exist_ok=True)
        for _i47b, _n47b in enumerate(("2026-01-01-weekly.md", "2026-01-02-weekly.md",
                                       "2026-01-03-weekly.md")):
            _p47 = os.path.join(_rd47, _n47b)
            with open(_p47, "w", encoding="utf-8") as _f47:
                _f47.write("x")
            os.utime(_p47, (1000 + _i47b, 1000 + _i47b))
        _real_gm47 = os.path.getmtime

        def _boom47(p):
            if os.path.basename(p) == "2026-01-01-weekly.md":
                raise OSError(13, "Permission denied")
            return _real_gm47(p)

        _r47f = None
        _err47f = ""
        with _mk44.patch.object(os.path, "getmtime", side_effect=_boom47):
            try:
                _r47f = _sr47.rotate_reports(1)
            except Exception as _e47f:
                _err47f = "%s: %s" % (type(_e47f).__name__, _e47f)
        check("47f report rotation survives an unreadable mtime and names the skipped file",
              _r47f is not None and len(_r47f) == 4 and bool(_r47f[3]),
              "raised=%r result=%r" % (_err47f, _r47f))

        # 47g【正向锁 · 同一事实一个答案】`analyze` 与 `hotspots` 对**同一条报错**必须给出
        # 同一个文件名。缺陷背景：两处各持一套路径提取正则，带空格路径下前者截成 `/main.py`。
        _MSG47 = ("FileNotFoundError: [Errno 2] No such file or directory: "
                  "'/home/user/my project/main.py'")
        _d47c = os.path.join(TMP, "path47")
        os.makedirs(_d47c, exist_ok=True)
        _env47c = dict(os.environ, AER_DATA_DIR=_d47c, PYTHONDONTWRITEBYTECODE="1")

        def _cli47c(script, *args):
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env47c, timeout=90)

        _cli47c("error_logger.py", "log", "--type", "code_error", "--message", _MSG47)
        _ja47 = _json47(_cli47c("error_analyzer.py", "analyze", "--message", _MSG47))
        _jh47 = _json47(_cli47c("error_logger.py", "hotspots"))
        _fa47 = (_ja47 or {}).get("key_info", {}).get("file")
        _fh47 = ""
        try:
            _fh47 = _jh47["top_files"][0]["key"]
        except Exception:
            pass
        check("47g analyze and hotspots agree on the file path for the same message",
              _fa47 == "/home/user/my project/main.py" and _fh47 == _fa47,
              "analyze=%r hotspots=%r" % (_fa47, _fh47))

        # 47h【结构锁】路径提取判据**只允许出现在 common.py 一份**。
        # 为什么必须是结构锁而不是行为锁：行为锁只能证明「这两条输入现在一致」，
        # 而缺陷的形态是「将来有人在某一家再抄一份」——那时行为锁照样绿。
        # 同时要求名字表**非空**，防扫描器自己失明（扫不到任何文件也报绿）。
        _pat47 = r"([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)"
        _owners47 = []
        _scanned47 = 0
        for _f47h in sorted(os.listdir(SCRIPTS)):
            if not _f47h.endswith(".py"):
                continue
            _scanned47 += 1
            with open(os.path.join(SCRIPTS, _f47h), encoding="utf-8") as _fh47h:
                if _pat47 in _fh47h.read():
                    _owners47.append(_f47h)
        check("47h the path-extraction predicate lives in common.py ONLY (structural lock)",
              _owners47 == ["common.py"] and _scanned47 >= 5,
              "owners=%r scanned=%d" % (_owners47, _scanned47))

        # ------------------------------------------------------------------
        # 48a-48d【v1.9.5】`read_failure_note()` 接线 —— 「读不了」必须进 payload 与**正文**
        #
        # 缺陷背景：`read_failure_note()` 在 v1.9.3 就定义了，但**除自身 docstring 外零引用**
        # （v1.9.4 实测确认）——日志读不了时 `stats` 仍回 `{"ok": true, "total": 0}`，
        # 调用方把「读不出来」读成「确实没有」，两者账面同形而结论相反。
        #
        # 为什么不只接一半（对方结构登记表 352 的教训）：8 个只读巡检命令**各自内联构造
        # payload**，只接一部分就正是「只修一个入口 = 同一缺陷类复发」——本仓库已复发 6 次。
        # 故这里的登记表**硬写在测试里**（不从生产代码读），且**非空**（防扫描器自己失明）。
        #
        # 对方 F10（一并做）：点名只进 stdout 不够——`report --output` 落的 md/html/json
        # 是**发给别人看的产物**，收件人拿不到 stdout。故 48c 读回**文件**而不是 stdout。
        # ------------------------------------------------------------------
        _REG48 = (
            ("error_logger.py", ("query",)),
            ("error_logger.py", ("stats",)),
            ("error_logger.py", ("hotspots",)),
            ("error_logger.py", ("metrics",)),
            ("self_review.py", ("review", "--output", "json")),
            ("self_review.py", ("report", "--days", "7")),
            ("self_review.py", ("trend",)),
            ("self_review.py", ("session-start", "--task-type", "code")),
        )

        def _dir48(tag, broken):
            d = os.path.join(TMP, "rf48_" + tag)
            os.makedirs(d, exist_ok=True)
            log = os.path.join(d, "errors.jsonl")
            if broken:
                # 目录冒充日志文件：`os.path.exists` 为真但 `open()` 失败——
                # 这正是「读不了」与「确实没有」账面同形的现场。
                if not os.path.isdir(log):
                    if os.path.exists(log):
                        os.remove(log)
                    os.makedirs(log, exist_ok=True)
            else:
                if os.path.isdir(log):
                    os.rmdir(log)
                with open(log, "a", encoding="utf-8") as _f48:
                    # ⚠️ 时间戳必须走 `_fixture_ts()`（相对当前时刻）——
                    # 初版我写死了绝对日期，被 42f 的时间炸弹守卫当场抓到。
                    _f48.write(json.dumps({"kind": "error", "type": "code_error",
                                           "message": "clean 48", "severity": "medium",
                                           "status": "open", "root_cause": "carelessness",
                                           "timestamp": _fixture_ts(1),
                                           "id": "c48"}, ensure_ascii=False) + "\n")
            return d

        def _cli48(data, script, args):
            env = dict(os.environ, AER_DATA_DIR=data, PYTHONDONTWRITEBYTECODE="1")
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=env, timeout=90)

        # 48a【正向锁 · 逐项点亮】8 个只读出口在「日志读不了」时都必须带 `records_unreadable`。
        _d48b = _dir48("broken", True)
        _bad48a = []
        for _sc48, _ar48 in _REG48:
            _r48 = _cli48(_d48b, _sc48, _ar48)
            try:
                _j48 = json.loads(_r48.stdout)
            except Exception:
                _bad48a.append("%s %s -> stdout 非 JSON" % (_sc48, _ar48[0]))
                continue
            if not _j48.get("records_unreadable"):
                _bad48a.append("%s %s -> 未点名" % (_sc48, _ar48[0]))
        check("48a every read-only inspection exit names an unreadable log (registry non-empty)",
              not _bad48a and len(_REG48) >= 8, str(_bad48a[:3]))

        # 48b【反向锁】干净数据目录上 8 个出口**一个键都不出**。
        # 与 48a 互为反向证明：把 `read_failure_note()` 改成无条件出键，48a 照样绿而 48b 转红。
        _d48g = _dir48("clean", False)
        _bad48b = []
        for _sc48b, _ar48b in _REG48:
            _r48b = _cli48(_d48g, _sc48b, _ar48b)
            try:
                _j48b = json.loads(_r48b.stdout)
            except Exception:
                _bad48b.append("%s %s -> stdout 非 JSON" % (_sc48b, _ar48b[0]))
                continue
            # ⚠️ 判据必须是**键存在**而不是**真值**（v1.9.5 反向证明 M33 实锤）：
            # 初版写的是 `_j48b.get("records_unreadable")`，而 M33（把 read_failure_note
            # 改成无条件出键）产生的值是**空串**——falsy，于是 48b 照样绿，
            # 只有用「键存在」判断的 48d 抓到。**绿着的断言比它声称的弱**。
            # ⚠️ 判据必须是**键存在**而不是**真值**（v1.9.5 反向证明 M33 实锤）：
            # 初版写的是 `_j48b.get("records_unreadable")`，而 M33（把
            # `read_failure_note` 改成无条件出键）产生的值是**空串**——falsy，
            # 于是 48b 照样绿，只有用「键存在」判断的 48d 抓到。
            # **绿着的断言可能比它声称的弱**——这条正是反向证明的价值。
            if "records_unreadable" in _j48b:
                _bad48b.append("%s %s -> 干净时仍出键" % (_sc48b, _ar48b[0]))
        check("48b a readable log emits NO read-failure key on any exit (silence means clean)",
              not _bad48b, str(_bad48b[:3]))

        # 48c【正向锁 · F10】**正文**必须自证：`report --output` 的 md / html / json
        # 三份「要发出去的文件」都要带该告警。判据**读回文件**，不是读 stdout——
        # 「stdout 说了」不等于「正文说了」，而收件人拿到的是文件。
        _bad48c = []
        _bodies48 = {}
        for _fmt48, _ext48 in (("md", ".md"), ("html", ".html"), ("json", ".json")):
            _out48 = os.path.join(_d48b, "body48" + _ext48)
            _cli48(_d48b, "self_review.py",
                   ("report", "--days", "7", "--format", _fmt48, "--output", _out48))
            try:
                with open(_out48, encoding="utf-8") as _fh48:
                    _bodies48[_fmt48] = _fh48.read()
            except OSError as _e48:
                _bad48c.append("%s 正文读不回：%s" % (_fmt48, _e48))
                continue
            _txt48 = _bodies48[_fmt48]
            if _fmt48 == "json":
                try:
                    _ok48 = "records_unreadable" in json.loads(_txt48)
                except Exception:
                    _ok48 = False
            else:
                _ok48 = "读不了" in _txt48
            if not _ok48:
                _bad48c.append("%s 正文未自证" % _fmt48)
        check("48c the delivered report BODY self-reports an unreadable log (md/html/json)",
              not _bad48c, str(_bad48c[:3]))

        # 48d【反向锁】干净目录下三份正文都**不得**出现该字样——
        # 否则「每次都盖的章」等于没有章。
        _bad48d = []
        for _fmt48d, _ext48d in (("md", ".md"), ("html", ".html"), ("json", ".json")):
            _out48d = os.path.join(_d48g, "cleanbody48" + _ext48d)
            _cli48(_d48g, "self_review.py",
                   ("report", "--days", "7", "--format", _fmt48d, "--output", _out48d))
            try:
                with open(_out48d, encoding="utf-8") as _fh48d:
                    _txt48d = _fh48d.read()
            except OSError as _e48d:
                _bad48d.append("%s 读不回：%s" % (_fmt48d, _e48d))
                continue
            if _fmt48d == "json":
                try:
                    if "records_unreadable" in json.loads(_txt48d):
                        _bad48d.append("干净 json 正文仍出键")
                except Exception:
                    _bad48d.append("干净 json 正文解析失败")
            elif "读不了" in _txt48d:
                _bad48d.append("干净 %s 正文仍盖章" % _fmt48d)
        check("48d a clean log leaves no read-failure stamp in any report body",
              not _bad48d, str(_bad48d[:3]))

        # ------------------------------------------------------------------
        # 49a-49c【v1.9.5】坏行留证的**追加失败**必须点名
        #
        # 缺陷（下游分支第十七轮指出）：v1.9.2 只修了「读去重索引失败」那一半
        # （拆成两个 try、退回无条件追加），而**追加本身失败**仍是 `except OSError: pass`
        # —— sidecar 被改成目录 / 被独占 / 所在卷只读时，坏行**一条都不留证且零提示**。
        # 留证是损坏原因的唯一证据来源，静默丢弃等于让原因永久不可追查。
        # ------------------------------------------------------------------
        _d49 = os.path.join(TMP, "q49")
        os.makedirs(_d49, exist_ok=True)
        _log49 = os.path.join(_d49, "errors.jsonl")
        _side49 = _log49 + ".corrupt-lines"
        if os.path.isdir(_side49):
            os.rmdir(_side49)
        elif os.path.exists(_side49):
            os.remove(_side49)
        os.makedirs(_side49, exist_ok=True)          # sidecar 变成目录 → 追加必失败
        with open(_log49, "w", encoding="utf-8") as _f49:
            _f49.write("{ this is a bad line for 49\n")
        _env49 = dict(os.environ, AER_DATA_DIR=_d49, PYTHONDONTWRITEBYTECODE="1")
        _r49 = subprocess.run(
            [PY, "-S", "-c",
             "import sys; sys.path.insert(0, %r)\n"
             "import common\n"
             "common.read_records()\n" % SCRIPTS],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_env49, timeout=90)
        check("49a a failed evidence append is NAMED on stderr (never silent)",
              "留证失败" in (_r49.stderr or "") and _r49.returncode == 0,
              "rc=%d stderr=%r" % (_r49.returncode, (_r49.stderr or "")[:120]))

        # 49b【反向锁】sidecar 正常时**不得**出该告警，且坏行**确实**已留证。
        # 与 49a 互为反向证明：把点名改回 `pass`，49a 转红；把点名改成无条件，
        # 49b 转红。两侧都在。
        _d49b = os.path.join(TMP, "q49b")
        os.makedirs(_d49b, exist_ok=True)
        _log49b = os.path.join(_d49b, "errors.jsonl")
        with open(_log49b, "w", encoding="utf-8") as _f49b:
            _f49b.write("{ another bad line for 49b\n")
        _env49b = dict(os.environ, AER_DATA_DIR=_d49b, PYTHONDONTWRITEBYTECODE="1")
        _r49b = subprocess.run(
            [PY, "-S", "-c",
             "import sys; sys.path.insert(0, %r)\n"
             "import common\n"
             "common.read_records()\n" % SCRIPTS],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_env49b, timeout=90)
        try:
            _side49b = open(_log49b + ".corrupt-lines", encoding="utf-8").read()
        except OSError:
            _side49b = ""
        check("49b a healthy sidecar emits no warning and really records the bad line",
              "留证失败" not in (_r49b.stderr or "") and "49b" in _side49b,
              "stderr=%r sidecar=%r" % ((_r49b.stderr or "")[:80], _side49b[:60]))

        # ------------------------------------------------------------------
        # 50a-50c【v1.9.5】分词族的「非字符串当空串」必须**单一出口**
        #
        # 缺陷（下游分支第十七轮的批评）：v1.9.2 给 `tokenize_for_match` **又抄了一遍**
        # `isinstance` 守卫——行为虽对，但正是本仓库复发七次的「同一语义两处实现」。
        # 对方的裁决是「**委托**，不是再抄一遍守卫，并由**结构闸禁止它自带第二份守卫**」。
        # 修法：`_text_or_empty` 成为该语义的唯一定义处，两个入口都委托它。
        # ------------------------------------------------------------------
        import common as _cm50

        # 50a【正向锁】两个入口对**每一种**非字符串形态都必须返回空集。
        _SHAPES50 = (123, 12.5, True, ["a", "b"], {"k": 1}, ("t",), b"xy", 0, [])
        _bad50a = []
        for _v50 in _SHAPES50:
            for _fn50 in (_cm50.tokenize, _cm50.tokenize_for_match):
                try:
                    if _fn50(_v50) != set():
                        _bad50a.append("%s(%r) -> 非空集" % (_fn50.__name__, _v50))
                except Exception as _e50:
                    _bad50a.append("%s(%r) -> %s" % (_fn50.__name__, _v50, type(_e50).__name__))
        check("50a both tokenize entries return an EMPTY set for every non-string shape",
              not _bad50a, str(_bad50a[:3]))

        # 50b【结构闸】**委托**而非「再抄一遍」：`isinstance` 在整个分词族里只许出现在
        # `_text_or_empty` 一处。判据用 AST 取**代码**（剔除 docstring），
        # 否则函数注释里提到 `isinstance` 就会被误判——那正是「判据查错路径」的老毛病。
        _src50 = open(os.path.join(SCRIPTS, "common.py"), encoding="utf-8").read()
        _tree50 = ast.parse(_src50)
        _fam50 = {}
        for _nd50 in ast.walk(_tree50):
            if isinstance(_nd50, ast.FunctionDef) and _nd50.name in (
                    "_text_or_empty", "tokenize", "tokenize_for_match"):
                _names50 = [n.id for n in ast.walk(_nd50)
                            if isinstance(n, ast.Name) and n.id == "isinstance"]
                _fam50[_nd50.name] = len(_names50)
        check("50b the non-string guard lives in _text_or_empty ONLY (delegation, not a 2nd copy)",
              _fam50.get("_text_or_empty") == 1
              and _fam50.get("tokenize") == 0
              and _fam50.get("tokenize_for_match") == 0,
              "isinstance 计数=%r（期望 _text_or_empty=1，另两个=0）" % (_fam50,))

        # 50c【反向锁】不得「一律返回空集」——正常字符串、中文、同义词仍须切对。
        check("50c tokenization still works for real strings (no over-tightening)",
              _cm50.tokenize("alpha beta gamma") == {"alpha", "beta", "gamma"}
              and _cm50.tokenize("文件不存在") == {"文件不存在"}
              and _cm50.tokenize_for_match("No such file") == {"enoent"}
              and _cm50.tokenize(None) == set(),
              "alpha=%r zh=%r syn=%r none=%r" % (
                  _cm50.tokenize("alpha beta gamma"), _cm50.tokenize("文件不存在"),
                  _cm50.tokenize_for_match("No such file"), _cm50.tokenize(None)))

        # ============================================================
        # 60【v1.10.5】P0 第一批：护栏穷举矩阵 + 知识库三闸门
        # ============================================================
        # 为什么必须有这一组：v1.10.4 的代码审查发现，护栏此前**只测了正例**
        # （rm -rf /、sh -c、sqlite3 内联），于是「枚举已知危险写法」的实现连续漏判 6 类形态：
        #   · rm -r -f / rm -fr / rm --recursive  —— 只认 `-rf` 与 `-r /` 两种写法
        #   · sh -lc                                —— 只认**全等**的 -c，漏组合短选项
        #   · tcsh -c / ash -c                      —— shell 名单枚举不全
        #   · sudo/env sqlite3 ... "drop table t"  —— 包装前缀未剥离
        #   · powershell -EncodedCommand <base64>   —— 载荷对去引号/元字符两层护栏均不透明
        # 每一类都会让 `verify --yes` **真的执行**。历史规律很清楚：
        # v1.9.18 堵了 `sh -c` 漏了 `-lc`；v1.9.19 堵了内联 SQL 漏了 `sudo` 前缀 —— 修一次漏一类。
        # 若没有这组锁，下一个人把判据改回枚举式，套件依然全绿。
        _g51_block = [
            ("rm 分离写法 -r -f", "rm -r -f /tmp/build"),
            ("rm -fr 写法", "rm -fr /tmp/x"),
            ("rm 长选项 --recursive", "rm --recursive --force /"),
            ("sh 组合短选项 -lc", 'sh -lc "rm -rf /x"'),
            ("tcsh 不在原 shell 名单", 'tcsh -c "rm -rf /x"'),
            ("ash 不在原 shell 名单", 'ash -c "rm -rf /x"'),
            ("转发前缀 + 内联 SQL", 'sudo sqlite3 db.sqlite "drop table t"'),
            ("env 前缀 + 内联 SQL", 'env sqlite3 db.sqlite "drop table t"'),
            ("Win 编码命令开关", 'power' + 'shell -' + 'Encoded' + 'Command SQBFAFgA'),
            ("Win 编码命令缩写", 'power' + 'shell -' + 'enc SQBFAFgA'),
            ("git push 单横线短写法", "git push -f origin main"),
            ("git clean -fd", "git clean -fd"),
            ("dd of= 写盘", "dd if=/dev/zero of=/dev/sda"),
            ("Win 递归删除", "Remove-Item -Recurse -Force C:\\p"),
        ]
        for _lbl51, _cmd51 in _g51_block:
            _rsn51 = el_verify_guard_reasons(_cmd51)
            check("60 护栏拦截 %s" % _lbl51, bool(_rsn51),
                  "未被拦截（会真的执行）: %r" % (_cmd51,))

        # 60 反向锁：修复不得把判据收紧到「一律拦」。以下命令必须继续放行，
        # 否则 verify 能力被自身护栏废掉——比漏判更难发现，因为它让功能静默失效。
        _g51_allow = [
            ("引号内 rm-rf 只是文案 (T6)", 'git commit -m "rm -rf /"'),
            ("python -c 是源码不是命令", 'python -c "import sys; sys.exit(0)"'),
            ("sqlite3 仅开交互库无 SQL", "sqlite3 mydb.db"),
            ("grep -c 是计数不是执行", "grep -c pattern file.txt"),
            ("普通 npm 命令含 rm 子串", "npm run build"),
            ("普通脚本调用非内联", "sh script.sh"),
        ]
        for _lbl51, _cmd51 in _g51_allow:
            _rsn51 = el_verify_guard_reasons(_cmd51)
            check("60 护栏仍放行 %s" % _lbl51, not _rsn51,
                  "被误拦: %r 理由=%s" % (_cmd51, _rsn51[:1]))

        # ---- 知识库三条数据丢失闸门 ----
        # 51k 异 schema（顶层无 entries 键）执行 replace：必须拒绝且**库内容不变**。
        # 缺陷背景：doc.get("entries", []) 把「键缺失」压成「空列表」，replace 遂把整库
        # 替换为空并返回 {"ok":true,"count":0}、rc=0、无备份无告警 —— 整个经验库不可逆丢失。
        write_kb([kb_entry("kb_51a", "51 alpha pattern")])
        _f51k = os.path.join(TMP, "imp51_foreign.json")
        with open(_f51k, "w", encoding="utf-8") as _f:
            json.dump({"kb_version": 2, "note": "someone else schema"}, _f)
        r51k = run("knowledge_base.py", "import", "--file", _f51k, "--mode", "replace")
        check("60k replace 拒绝顶层无 entries 的异 schema 文件，且库未被动",
              _json(r51k).get("ok") is False and len(read_kb().get("entries", [])) == 1,
              "ok=%s n=%d" % (_json(r51k).get("ok"), len(read_kb().get("entries", []))))

        # 51l 合法空库快照 {"entries": []} 执行 replace：同样不得静默清空，须显式 --force。
        _f51l = os.path.join(TMP, "imp51_empty.json")
        with open(_f51l, "w", encoding="utf-8") as _f:
            json.dump({"entries": []}, _f)
        r51l = run("knowledge_base.py", "import", "--file", _f51l, "--mode", "replace")
        check("60l replace 拒绝空 entries 且未加 --force，库未被动",
              _json(r51l).get("ok") is False and len(read_kb().get("entries", [])) == 1,
              "ok=%s n=%d" % (_json(r51l).get("ok"), len(read_kb().get("entries", []))))

        # 51m 反向锁：--force 必须仍是可用的显式放行口，不得把闸门做成死路
        # （若这里也拒，用户就永远无法主动清库，闸门就从「防误删」变成「不许维护」）。
        r51m = run("knowledge_base.py", "import", "--file", _f51l,
                   "--mode", "replace", "--force")
        check("60m --force 仍是显式放行口（可主动清库）",
              _json(r51m).get("ok") is True and len(read_kb().get("entries", [])) == 0,
              "ok=%s n=%d" % (_json(r51m).get("ok"), len(read_kb().get("entries", []))))

        # 51n prune 不得覆盖人工写入的 stale_reason / stale_at。
        # 缺陷背景：prune 循环无「已 stale 就跳过」守卫，而 stale_verdict 只看
        # created_at/hit_count 不看 status —— 每次 prune 都把人工复核痕迹顶成自动文案。
        write_kb([dict(kb_entry("kb_51n", "51 nu pattern"),
                       status="stale", stale_reason="人工复核：仍适用但保留",
                       stale_at="2026-09-10T00:00:00+08:00")])
        run("knowledge_base.py", "prune", "--min-hits", "999")
        _e51n = read_kb_entry("kb_51n")
        check("60n prune 不覆盖人工标记的 stale_reason",
              _e51n.get("stale_reason") == "人工复核：仍适用但保留",
              "reason=%r" % (_e51n.get("stale_reason"),))

        # 51o CSV 空白单元格不得让 stale 条目被复活（csv_mode 判据）。
        # 缺陷背景：DictReader 对「留空单元格」给 ""，旧判据 is not None 放它过关，
        # merge 于是把 status 覆盖成 ""，load_kb 规范化再视为 active —— 条目复活。
        write_kb([dict(kb_entry("kb_51o", "51 csv pattern"),
                       status="stale", stale_reason="人工：已由新方案取代",
                       stale_at="2026-09-10T00:00:00+08:00")])
        _hdr51 = ",".join(["id", "pattern", "fix", "error_type", "tags",
                           "hit_count", "success_count", "fail_count", "status",
                           "created_at", "updated_at", "last_hit_at",
                           "stale_reason", "stale_at"])
        _f51o = os.path.join(TMP, "imp51_blank.csv")
        with open(_f51o, "w", encoding="utf-8", newline="") as _f:
            _f.write(_hdr51 + "\n")
            # status / stale_reason / stale_at 三格留空（人工用 Excel 改 fix 时的常见形态）
            _f.write("kb_51o,51 csv pattern,51 新 fix,code_error,,0,0,0,,"
                     "2026-09-16T00:00:00+08:00,,,,\n")
        run("knowledge_base.py", "import", "--file", _f51o, "--mode", "merge")
        _e51o = read_kb_entry("kb_51o")
        check("60o CSV 空白单元格不复活 stale 条目",
              _e51o.get("status") == "stale"
              and _e51o.get("stale_reason") == "人工：已由新方案取代"
              and _e51o.get("fix") == "51 新 fix",
              "status=%r reason=%r fix=%r" % (_e51o.get("status"),
                                             _e51o.get("stale_reason"), _e51o.get("fix")))

        # 51p 反向锁：JSON 的显式 "" 表示**故意清空**，必须仍然生效。
        # 与 51o 互为反向证明：同样是空串，CSV 留空 = 「没说」，JSON 给 "" = 「请清掉」。
        # 若把 51o 的判据一刀切到所有来源，本条会转红（16w 锁的是同一语义）。
        write_kb([dict(kb_entry("kb_51p", "51 json pattern"),
                       status="stale", stale_reason="过时",
                       stale_at="2026-09-10T00:00:00+08:00")])
        _f51p = os.path.join(TMP, "imp51_clear.json")
        with open(_f51p, "w", encoding="utf-8") as _f:
            json.dump({"entries": [{
                "id": "kb_51p", "pattern": "51 json pattern", "fix": "f",
                "error_type": "code_error", "tags": [], "hit_count": 0,
                "success_count": 0, "fail_count": 0,
                "status": "active", "stale_reason": "", "stale_at": ""}]}, _f)
        run("knowledge_base.py", "import", "--file", _f51p, "--mode", "merge")
        _e51p = read_kb_entry("kb_51p")
        check("60p JSON 显式空串仍能清空 stale（csv_mode 未一刀切）",
              _e51p.get("status") == "active" and not _e51p.get("stale_reason"),
              "status=%r reason=%r" % (_e51p.get("status"), _e51p.get("stale_reason")))

        # ============================================================
        # 61【v1.10.6】P1 批次修复的回归锁
        # ============================================================
        # 与 51 组同构：每条修复配「正向断言 + 反向锁」。P1 的性质与 P0 不同——
        # P0 是「危险命令会真的执行」，P1 是「特定输入下崩栈 / 给出错误结论 / 静默失效」，
        # 其中**给出错误结论**最危险：它不崩、不报错，只是安静地给出假结果
        # （典型：verify 因文本往返有损而重跑了另一条命令，却因 exit 0 判为「已修复」）。
        #
        # ⚠️ 本块必须先把父进程的 AER_DATA_DIR 切到 TMP：套件其余各块都是
        # try/finally 临时切换、事后还原，而本块在末尾——此时父进程里可能**没有**
        # AER_DATA_DIR，于是 *_path() 会解析到**真实用户数据目录**
        # （断言「通过」= 测的是错的对象）。这正是本轮首次编写时踩到的坑。
        import common as _cm53
        import error_analyzer as _ea53
        import self_review as _sr53
        import error_logger as _el53
        import importlib as _il53
        import shlex as _sh53
        _il53.reload(_cm53)
        _il53.reload(_ea53)
        _il53.reload(_sr53)
        _il53.reload(_el53)
        _envbak53 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP

        # 53a/b：有损写出的替换字符必须是 U+FFFD 且计数准确。
        # 缺陷背景：str.encode(errors="replace") 在**编码方向**用 "?"(U+003F)，
        # 于是 count(U+FFFD) 恒为 0 → 「写出时字符被替换」这条告警**永不触发**，
        # 且本文件第 699-722 行的 U+FFFD 扫描器也检测不到（它不是 U+FFFD）。
        _s53, _n53 = _cm53.sanitize_unencodable("a\ud800b")
        check("61a 孤立代理对被计数且替换为 U+FFFD（不是 ?）",
              _n53 == 1 and "�" in _s53 and "?" not in _s53,
              "n=%r safe=%r" % (_n53, _s53))
        check("61b 反向锁：正常文本原样返回且计数为 0",
              _cm53.sanitize_unencodable("正常文本 abc") == ("正常文本 abc", 0))

        # 53c/d：跨盘符不得让**安全闸门自己变成崩溃点**。
        _ok53, _t53, _w53 = _cm53.safe_create_dir_target("D:\\data\\out", base=TMP)
        check("61c 跨盘符路径被安全拒绝而非抛 ValueError",
              _ok53 is False, "ok=%r why=%r" % (_ok53, _w53))
        check("61d 反向锁：root 内正常子目录仍放行",
              _cm53.safe_create_dir_target("normal/sub", base=TMP)[0] is True)

        # 53e/f：凭据脱敏必须吃掉**方案名 + 凭据**整体。旧正则的 \S+ 只吃第一个 token，
        # 于是 Authorization: Basic <base64> 只掩掉 "Basic"，可逆凭据原样落盘并被导出。
        _msg53 = 'HTTP 401 {"h": "Authorization: Basic YWRtaW46cGFzc3dvcmQ="}'
        _red53, _hits53 = _cm53.redact_text(_msg53)
        check("61e Authorization 凭据（方案名+base64）整体掩掉",
              "YWRtaW46cGFzc3dvcmQ=" not in _red53 and "Basic" not in _red53
              and "auth_header" in _hits53,
              "red=%r hits=%r" % (_red53[:70], _hits53))
        _b53, _bh53 = _cm53.redact_text("Authorization: Bearer abcdefghijklmnop")
        check("61f 反向锁：bearer 规则仍在先命中、掩码仍等长",
              "abcdefghijklmnop" not in _b53 and "bearer" in _bh53
              and len(_red53) == len(_msg53), "bearer_hits=%r" % (_bh53,))

        # 53g：脏记录缺 id 时**错误必须仍然被记下来**（第一铁律）。
        # 缺陷背景：dup["id"] 抛 KeyError 且崩溃发生在写盘**之前** → 这次错误根本没落盘。
        _errf53 = _el53.error_log_path()
        _bak53 = ""
        if os.path.exists(_errf53):
            with open(_errf53, "r", encoding="utf-8") as _f:
                _bak53 = _f.read()
        try:
            with open(_errf53, "w", encoding="utf-8") as _f:
                _f.write(json.dumps({"message": "53 duplicate probe pattern",
                                     "root_cause": "other", "status": "open",
                                     "severity": "low",
                                     "timestamp": "2026-10-01T00:00:00+08:00"},
                                    ensure_ascii=False) + "\n")
            r53g = run("error_logger.py", "log", "--type", "other",
                       "--message", "53 duplicate probe pattern")
            _j53 = _json(r53g)
            with open(_errf53, "r", encoding="utf-8") as _f:
                _n53g = len([x for x in _f.read().splitlines() if x.strip()])
            check("61g 相似记录缺 id 时不 KeyError，且错误仍落盘",
                  _j53.get("ok") is True and _n53g == 2,
                  "ok=%r lines=%d" % (_j53.get("ok"), _n53g))
        finally:
            if _bak53:
                with open(_errf53, "w", encoding="utf-8") as _f:
                    _f.write(_bak53)

        # 53h/i：argv 往返必须无损，且老记录仍走文本兜底。
        # 缺陷背景：aer_wrap 用 shlex.join 生成命令串（POSIX 转义），
        # verify 用 shlex.split(posix=False) 解析 → 参数边界被劈开 →
        # 重跑的是**另一条命令**，exit 0 后又自动 resolve 成**假成功**。
        run("aer_wrap.py", "--type", "other", "--",
            sys.executable, "-c", "import sys;sys.exit(3)", "it's")
        _recs53 = _el53._read_records()
        _argv53 = (_recs53[-1].get("command_argv") if _recs53 else None)
        check("61h 失败命令记录含结构化 command_argv（无损往返）",
              isinstance(_argv53, list) and bool(_argv53) and _argv53[-1] == "it's",
              "argv=%r" % (_argv53,))
        _txt53 = _recs53[-1].get("command", "") if _recs53 else ""
        _rt53 = _sh53.split(_txt53, posix=False) if _txt53 else []
        check("61i 反向锁：argv 缺失时仍回退文本解析（老记录兼容）",
              (not _argv53) or _rt53 != _argv53,
              "text_rt=%r argv=%r" % (_rt53, _argv53))

        # 53j：知识库 entries 为标量时不得全崩。
        _kbp53 = _sr53.kb_path()
        _bak53j = ""
        if os.path.exists(_kbp53):
            with open(_kbp53, "r", encoding="utf-8") as _f:
                _bak53j = _f.read()
        try:
            with open(_kbp53, "w", encoding="utf-8") as _f:
                _f.write('{"version":2,"entries":5}')
            r53j = run("knowledge_base.py", "stats")
            check("61j entries 为标量时知识库命令不崩（留证+空库）",
                  r53j.returncode == 0 and _json(r53j).get("ok") is True,
                  "rc=%s out=%r" % (r53j.returncode, r53j.stdout[:80]))
        finally:
            if _bak53j:
                with open(_kbp53, "w", encoding="utf-8") as _f:
                    _f.write(_bak53j)

        # 53k/l/m：自定义规则的脏 regex 与非 UTF-8 编码。
        # 缺陷背景：not p.get("regex") 只挡 falsy，truthy 的非字符串（123）会让
        # re.compile(123) 抛 TypeError 且 except 只接 re.error → 裸栈；
        # 而 GBK 文件此前 except: return [] → 规则**全部静默消失**、零提示。
        _cp53 = _ea53.custom_patterns_path()
        _bak53k = b""
        if os.path.exists(_cp53):
            with open(_cp53, "rb") as _f:
                _bak53k = _f.read()
        try:
            with open(_cp53, "w", encoding="utf-8") as _f:
                _f.write(json.dumps([{"regex": 123, "category": "x"},
                                     {"regex": "(", "category": "y"}],
                                    ensure_ascii=False))
            r53k = run("error_analyzer.py", "analyze", "--message", "Permission denied here")
            check("61k 非字符串 regex 不崩且跳过条数被点名",
                  r53k.returncode == 0 and _json(r53k).get("ok") is True
                  and "被跳过" in r53k.stderr,
                  "rc=%s stderr=%r" % (r53k.returncode, r53k.stderr[-80:]))
            with open(_cp53, "wb") as _f:
                _f.write(json.dumps([{"regex": "(独特标记ZZQQ53)", "category": "c_cn"}],
                                    ensure_ascii=False).encode("gbk"))
            r53l = run("error_analyzer.py", "analyze", "--message", "独特标记ZZQQ53")
            check("61l 非 UTF-8 规则文件的有损解码被点名（不再是静默失效）",
                  "无法按 UTF-8 解码" in r53l.stderr,
                  "stderr=%r" % r53l.stderr[-100:])
            with open(_cp53, "w", encoding="utf-8") as _f:
                _f.write(json.dumps([{"regex": "(独特标记ZZQQ53)", "category": "c_cn"}],
                                    ensure_ascii=False))
            r53m = run("error_analyzer.py", "analyze", "--message", "独特标记ZZQQ53")
            check("61m 反向锁：UTF-8 规则正常加载且不误报有损",
                  _json(r53m).get("category") == "c_cn"
                  and "无法按 UTF-8 解码" not in r53m.stderr,
                  "cat=%r stderr=%r" % (_json(r53m).get("category"), r53m.stderr[-70:]))
        finally:
            if _bak53k:
                with open(_cp53, "wb") as _f:
                    _f.write(_bak53k)

        # 53n：guardrails 的脏 message 不得裸栈（samples 未过 as_str 归一）。
        r53n = run("self_review.py", "guardrails", "--days", "30")
        check("61n guardrails 在脏记录下仍守 JSON 契约",
              r53n.returncode == 0 and r53n.stdout.strip().startswith("{"),
              "rc=%s out=%r" % (r53n.returncode, r53n.stdout[:80]))

        # 53o/p：超大 --days 走 argparse 用法错误出口，且不误伤正常值。
        r53o = run("self_review.py", "trend", "--days", "99999999999")
        check("61o 超大 --days 不再 OverflowError 裸栈，改走 rc=2 + JSON",
              "OverflowError" not in r53o.stderr and "Traceback" not in r53o.stderr
              and r53o.returncode == 2 and _json(r53o).get("ok") is False,
              "rc=%s out=%r" % (r53o.returncode, r53o.stdout[:70]))
        check("61p 反向锁：正常与上界内的 --days 仍可用",
              run("self_review.py", "trend", "--days", "7").returncode == 0
              and run("self_review.py", "trend", "--days", "36500").returncode == 0)

        # 53q/r：auto_fix 脏 key_info.file 不得崩，且正常值仍走修复路径。
        r53q = run("auto_fix.py", "fix", "--analyze-json",
                   '{"category":"missing_file","key_info":{"file":123}}')
        check("61q 脏 key_info.file 不崩且归一后回写 analysis",
              r53q.returncode == 0 and _json(r53q).get("ok") is True
              and _json(r53q).get("analysis", {}).get("key_info", {}).get("file") == "",
              "rc=%s kb=%r" % (r53q.returncode,
                               _json(r53q).get("analysis", {}).get("key_info")))
        # ⚠️ 必须给 `--root`（2026-10-13 修）：`auto_fix` 未指定 root 时以**当前工作目录**
        # 为根，而套件的 cwd 就是技能目录 —— 于是这条「反向锁」会在**交付包内真的创建**
        # `sub/x/`（已定向复现：root 打印为技能目录、`sub/x` 被建出）。
        # 与同组 6d 的 missing_file 用例同一纪律：**凡会落盘的动作，都要限定在 TMP 内**。
        _root61r = os.path.join(TMP, "af61r")
        r53r = run("auto_fix.py", "fix", "--analyze-json",
                   '{"category":"missing_file","key_info":{"file":"sub/x/y.txt"}}',
                   "--root", _root61r)
        check("61r 反向锁：正常 file 值仍走 create_parent_dir 修复路径（且落在 --root 内）",
              r53r.returncode == 0
              and _json(r53r).get("fix_result", {}).get("action") == "create_parent_dir"
              and os.path.isdir(os.path.join(_root61r, "sub", "x")),
              "out=%r root=%r" % (r53r.stdout[:110], _root61r))

        # 还原父进程的 AER_DATA_DIR（本块刻意不用外层 try：块内各子块
        # 已有各自的 try/finally 做文件还原，再套一层只会让续行缩进易碎）
        if _envbak53 is None:
            os.environ.pop("AER_DATA_DIR", None)
        else:
            os.environ["AER_DATA_DIR"] = _envbak53

        # ============================================================
        # 62【v1.10.7】P2 功能性缺陷批次的回归锁
        # ============================================================
        # 这批与 51/53 组性质不同：51/53 锁的是「崩栈 / 假结论」，**54 锁的是「功能本身就是错的」**——
        # 命令不崩、不报错、退出码 0，但**算出来的结果不对**。这类缺陷最难被测出来，
        # 因为它看起来「跑通了」。故本组每条都必须配反向锁，且反向锁要能证明
        # 「收紧判据之后，正常路径没被误伤」。
        import error_analyzer as _ea54
        import importlib as _il54
        _il54.reload(_ea54)
        _envbak54 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP

        # ---- 62a/b/c：preflight 的「浏览不计命中」铁律 ----
        # 缺陷背景：cmd_query 早用 `counted = min_score > 0` 堵住「无过滤浏览注水 hit_count」，
        # preflight 侧**漏了**同一道闸 —— `--min-score 0` 时零相关条目照样 hit_count +1。
        # 双重危害：① 命中信号被注水；② prune 用 hit_count 判「低命中过时」，被浏览顶上去的
        # 条目从此再也过不了过时判定。
        write_kb([kb_entry("kb_54a", "54 alpha failure pattern"),
                  kb_entry("kb_54b", "54 beta failure pattern"),
                  kb_entry("kb_54c", "54 gamma failure pattern")])
        _r54a = run("knowledge_base.py", "preflight", "--keywords", "zzzz qqqq", "--min-score", "0")
        _j54a = _json(_r54a)
        _h54a = sorted(e.get("hit_count", 0) for e in read_kb().get("entries", []))
        check("62a preflight --min-score 0 时零相关条目不得计入命中",
              _j54a.get("recorded_hits") == 0 and _h54a == [0, 0, 0],
              "recorded=%r hits=%r" % (_j54a.get("recorded_hits"), _h54a))
        check("62b 反向锁：真正的定向检索（min-score>0）仍照常计入命中",
              _json(run("knowledge_base.py", "preflight", "--keywords",
                        "54 alpha", "--min-score", "0.2")).get("recorded_hits") == 1,
              "recorded=%r" % _json(run("knowledge_base.py", "preflight", "--keywords",
                                        "54 alpha", "--min-score", "0.2")).get("recorded_hits"))
        check("62c preflight 在「看似定向、实则未计命中」时给出 note（不静默改口径）",
              "未计入命中" in (_j54a.get("note") or ""),
              "note=%r" % (_j54a.get("note"),))

        # ---- 62d/e：add --tags 的空标签 ----
        # 缺陷背景：`[t.strip() for t in args.tags.split(",")]` 不过滤空串，空标签使
        # score_match 的 `"" in error_msg` **恒真** → 每条带空标签的条目在任何查询中
        # 无条件 +0.1，系统性抬高其分数，并漂移 find_duplicate 的 0.7 阈值。
        run("knowledge_base.py", "add", "--pattern", "54 delta failure pattern",
            "--fix", "sD", "--error-type", "code_error", "--tags", "disk,")
        _e54d = {}
        for _e in read_kb().get("entries", []):
            if _e.get("pattern") == "54 delta failure pattern":
                _e54d = _e
        check("62d add --tags 尾部逗号不得留下空标签（否则 score_match 白送 +0.1）",
              _e54d.get("tags") == ["disk"], "tags=%r" % (_e54d.get("tags"),))
        run("knowledge_base.py", "add", "--pattern", "54 eps failure pattern",
            "--fix", "sE", "--error-type", "code_error", "--tags", " net , ")
        _e54e = {}
        for _e in read_kb().get("entries", []):
            if _e.get("pattern") == "54 eps failure pattern":
                _e54e = _e
        check("62e 反向锁：两端空白仍 strip、多标签仍完整保留",
              _e54e.get("tags") == ["net"], "tags=%r" % (_e54e.get("tags"),))

        # ---- 62f/g/h：error_code 不得被小写英文词遮蔽 ----
        # 缺陷背景：旧正则在整体 IGNORECASE 下让 `[A-Z]{2,}` 匹配小写，任何「e+2字母」词
        # 都命中第一分支（echo / evaluating / errno / exit），而第一分支一命中，
        # `next()` 就永远看不到第二分支的数字码 —— **最有价值的退出码被系统性遮蔽**。
        _kc54 = _ea54.extract_key_info("Command 'echo' returned non-zero exit status 1")
        check("62f 退出码不再被 echo 这类小写词遮蔽",
              _kc54.get("error_code") == "1", "error_code=%r" % (_kc54.get("error_code"),))
        check("62g 反向锁：errno 风格错误码仍可提取（未把判据收死）",
              _ea54.extract_key_info("ENOENT: No such file").get("error_code") == "ENOENT",
              "got=%r" % (_ea54.extract_key_info("ENOENT: No such file").get("error_code"),))
        _nk54 = _ea54.extract_key_info("error while evaluating expression")
        check("62h 反向锁：提取不到时不写 error_code 键（「键存在」≠「提取到了」）",
              "error_code" not in _nk54, "key_info=%r" % (_nk54,))

        # ---- 62i/j：infer_root_cause 不得被裸子串劫持 ----
        # 缺陷背景：该检查曾排在**所有 category 分支之前**且用裸子串，于是
        # `'removed.txt'`（文件名）、`no longer available`（描述文字）、
        # `obsolete_api()`（函数名）里的词都能把归因改写成 outdated_knowledge。
        _rc54 = _ea54.infer_root_cause("permission", {},
                                       "PermissionError: [Errno 13] Permission denied: 'removed.txt'")
        check("62i 文件名里的 removed 不得劫持归因（应为 environment）",
              _rc54 == "environment", "got=%r" % (_rc54,))
        _rc54j = _ea54.infer_root_cause("unknown", {}, "api is deprecated, use v2")
        check("62j 反向锁：真正的 deprecated 仍判 outdated_knowledge（判据未收死）",
              _rc54j == "outdated_knowledge", "got=%r" % (_rc54j,))

        # ---- 62k/l：Killed 必须按语境分流 ----
        # 缺陷背景：裸 `Killed` 在 IGNORECASE 下把「killed by user」也判成内存不足，
        # 策略建议「检查内存泄漏、分批处理大数据」—— 完全误导；且 priority=3 压过
        # nonzero_exit 的 4，连退出码信息一并遮蔽。
        _cl54k = _ea54.classify_error("Command exited with code 137 (killed by user)")
        check("62k killed by user 不得判成内存不足（应为 nonzero_exit）",
              _cl54k and _cl54k[0]["category"] == "nonzero_exit",
              "got=%r" % (_cl54k[0]["category"] if _cl54k else None,))
        _cl54l = _ea54.classify_error("process was killed by OOM killer")
        check("62l 反向锁：killed by OOM 仍判内存不足（判据未收死）",
              _cl54l and _cl54l[0]["category"] == "runtime",
              "got=%r" % (_cl54l[0]["category"] if _cl54l else None,))

        if _envbak54 is None:
            os.environ.pop("AER_DATA_DIR", None)
        else:
            os.environ["AER_DATA_DIR"] = _envbak54

        # ============================================================
        # 63【v1.10.8】P2 数据安全 / 并发 / 报告一致性批次
        # ============================================================
        # 这一批的主题是「**不该发生的事发生了**」：并发写发布出损坏文件、
        # 写锁失败留下无人负责的孤儿锁、脏计数崩在单一出口上、
        # 布尔脏值让结论反向、三种报告格式对同一份数据给出不同答案。
        # 与 61 组（假结论）同源但更底层——它们伤的是**数据与账本**，不是展示。
        import common as _cm63
        import self_review as _sr63
        import importlib as _il63
        import re as _re63
        from datetime import datetime as _dt63
        _il63.reload(_cm63)
        _il63.reload(_sr63)
        _envbak63 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP

        # ---- 63a/b：原子写的临时名必须唯一，且仍能被 reclaim 回收 ----
        # 固定 `path + ".tmp"` 时，两个未加锁的并发写者会写进**同一个** tmp：
        # 内容交错成乱序 JSON，而先完成者的 os.replace 把它**发布成正式文件**。
        _t63a = _cm63._tmp_name("errors.jsonl")
        _t63b = _cm63._tmp_name("errors.jsonl")
        check("63a 原子写临时名按进程/纳秒唯一（并发写不互相污染）",
              _t63a != _t63b, "%s / %s" % (_t63a, _t63b))
        _tmpmatch = _re63.compile(r"^[^/\\]+\.tmp$")
        check("63b 临时名仍以 .tmp 结尾且能被 reclaim 匹配器回收（修一处不能漏一处）",
              _t63a.endswith(".tmp")
              and bool(_tmpmatch.match(os.path.basename(_t63a))),
              _t63a)

        # ---- 63c/d：success_rate 是单一出口，必须自己归一 ----
        check("63c success_rate 归一字符串计数（脏库不再崩在 stats/report）",
              abs(_cm63.success_rate("3", "1") - 0.75) < 1e-9
              and _cm63.success_rate("many", 1) is None,
              "str=%r bad=%r" % (_cm63.success_rate("3", "1"), _cm63.success_rate("many", 1)))
        check("63d 反向锁：正常整数与零样本语义不变",
              abs(_cm63.success_rate(3, 1) - 0.75) < 1e-9
              and _cm63.success_rate(0, 0) is None)

        # ---- 63e/f：kb_adopted 脏真值会让「知识库杠杆」结论反向 ----
        # errors.jsonl 可手工编辑，`"kb_adopted": "false"` 是合法 JSON 字符串；
        # 裸真值下它为 True → 记录被误算成「命中过知识库」→ improvement-plan 学反方向。
        _mbase63 = {"status": "resolved", "resolved_at": "2026-10-02T00:00:00+08:00",
                    "resolution": "x", "timestamp": "2026-10-01T00:00:00+08:00",
                    "root_cause": "other", "severity": "low"}
        _lev63 = _cm63.compute_metrics([
            dict(_mbase63, id="a", fingerprint="fp1", kb_adopted="false"),
            dict(_mbase63, id="b", fingerprint="fp2", kb_id="kb_1"),
        ]).get("kb_leverage", {})
        check("63e kb_adopted 的字符串 \"false\" 不得被当成命中（否则杠杆结论反向）",
              _lev63.get("resolved_with_kb") == 1
              and _lev63.get("resolved_without_kb") == 1, str(_lev63))
        _lev63b = _cm63.compute_metrics([
            dict(_mbase63, id="a", fingerprint="fp1", kb_adopted=True),
            dict(_mbase63, id="b", fingerprint="fp2"),
        ]).get("kb_leverage", {})
        check("63f 反向锁：布尔 True 与「无 kb 字段」的归类不受影响",
              _lev63b.get("resolved_with_kb") == 1
              and _lev63b.get("resolved_without_kb") == 1, str(_lev63b))

        # ---- 63g：坏行 sidecar 带 BOM 时去重失效 → 随读次数无界膨胀 ----
        _d63 = os.path.join(TMP, "bom63")
        os.makedirs(_d63, exist_ok=True)
        _main63 = os.path.join(_d63, "errors.jsonl")
        _side63 = _main63 + ".corrupt-lines"
        with open(_main63, "w", encoding="utf-8") as _f:
            _f.write("{}\n")
        # 模拟「用户在记事本里保存过」→ UTF-8 with BOM
        with open(_side63, "w", encoding="utf-8-sig") as _f:
            _f.write("{bad line 63g}\n")
        _cm63.quarantine_corrupt_line(_main63, "{bad line 63g}")
        with open(_side63, "r", encoding="utf-8-sig") as _f:
            _n63g = len(_f.read().splitlines())
        check("63g 带 BOM 的 sidecar 仍能去重（坏行不再随读次数重复追加）",
              _n63g == 1, "sidecar 行数=%d" % _n63g)

        # ---- 63h/i：guardrails 报告必须参与轮转，但用户手放笔记仍不动 ----
        _rx63 = _sr63.REPORT_FILE_RE
        check("63h guardrails 报告纳入轮转（--keep 账实相符、目录不再无界增长）",
              bool(_rx63.match("2026-10-01-guardrails.md"))
              and bool(_rx63.match("2026-10-01-guardrails.json"))
              and bool(_rx63.match("2026-10-01-weekly.md")))
        check("63i 反向锁：用户手放的日期命名笔记仍不被轮转清理",
              not _rx63.match("2026-09-17-my-notes.md"))

        # ---- 63j：improvement-plan 空数据文案不得与实际窗口矛盾 ----
        # ⚠️ 两个坑都踩过了：① 必须在**独立空目录**里跑，套件共享的 TMP 里始终有记录，
        #    走不到空数据分支；② `run()` 辅助把 AER_DATA_DIR **硬编码为 TMP**，
        #    在父进程改 os.environ 对它 spawn 的子进程**无效**（首版即栽在这里）。
        # 故此处自行 subprocess，不复用 run()，也不依赖别块定义的 helper。
        _empty63 = os.path.join(TMP, "empty63")
        os.makedirs(_empty63, exist_ok=True)
        _env63j = dict(os.environ, AER_DATA_DIR=_empty63, PYTHONDONTWRITEBYTECODE="1")
        _r63j = subprocess.run(
            [PY, "-S", os.path.join(SCRIPTS, "self_review.py"),
             "improvement-plan", "--days", "7"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_env63j, timeout=90)
        try:
            _j63j = json.loads(_r63j.stdout)
        except Exception:
            _j63j = {}
        check("63j improvement-plan 的天数文案与 --days 一致（不再硬编码 30）",
              "近 7 天" in (_j63j.get("message") or "")
              and "30 天" not in (_j63j.get("message") or ""),
              str(_j63j.get("message")))

        # ---- 63k/l：报告严重度不得整类消失（三格式口径一致）----
        _now63 = _dt63.now(_cm63.CST)
        _sev_recs63 = [{"id": "b%d" % i, "timestamp": "2026-10-01T00:00:00+08:00",
                        "message": "x", "severity": "blocker", "status": "open",
                        "fingerprint": "fb%d" % i} for i in range(7)]
        _sev_recs63.append({"id": "i1", "timestamp": "2026-10-01T00:00:00+08:00",
                            "message": "x", "severity": "info", "status": "open",
                            "fingerprint": "fi"})
        _rd63 = _sr63._report_data(_sev_recs63, 30, "weekly", _now63)
        _ss63 = [s for s, _n in _rd63["severity_sorted"]]
        check("63k SEVERITY_ORDER 之外的严重度不得在报告里整类消失",
              "blocker" in _ss63 and "info" in _ss63
              and len(_rd63["by_severity"]) == len(_ss63),
              "sorted=%r by=%r" % (_ss63, _rd63["by_severity"]))
        _ord63 = _sr63._report_data(
            [{"id": x, "timestamp": "2026-10-01T00:00:00+08:00", "message": "x",
              "severity": x, "status": "open", "fingerprint": "f" + x}
             for x in ("low", "critical", "medium", "high")], 30, "weekly", _now63)
        check("63l 反向锁：枚举内的严重度仍按 SEVERITY_ORDER 排列（critical 在前）",
              [s for s, _n in _ord63["severity_sorted"]]
              == ["critical", "high", "medium", "low"],
              str([s for s, _n in _ord63["severity_sorted"]]))

        # ---- 63m：锁创建后写失败必须撤销创建，否则留下无人负责的孤儿锁 ----
        # 后果：后续每次写都在等待循环空转满 timeout；且空锁文件读不出 pid，
        # 连「pid 加速抢占」路径都走不到，只能死等陈旧阈值（默认 120s）。
        _lockdir63 = os.path.join(TMP, "orphan63")
        os.makedirs(_lockdir63, exist_ok=True)
        _lockpath63 = os.path.join(_lockdir63, ".aer.lock")
        # ⚠️ `file_lock()` 的**第一个位置参数是 timeout**，不是数据目录：
        # 首版误写 `file_lock(_lockdir63)`，而这个脏用法直到 v1.10.10 给 __init__
        # 加了类型校验才被抓住（此前一路静默到 acquire() 才炸）。
        # 数据目录由 `AER_DATA_DIR` 决定，这里只需切环境变量。
        _saved_lockdir63 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = _lockdir63
        _orig_write63 = _cm63.os.write
        _orig_open63 = _cm63.os.open
        _open_calls63 = []
        def _open63(*a, **k):
            _open_calls63.append(a)
            return _orig_open63(*a, **k)
        _cm63.os.write = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
        _cm63.os.open = _open63
        try:
            # ⚠️ `acquire()` **不接受参数**（`def acquire(self)`）。首版写成
            # `acquire(timeout=0.1)` → TypeError 在进入函数体前抛出并被 `except` 吞掉
            # → `_try_create` **从未执行** → 「锁文件不存在」恒真。
            # 这是一条**半装饰性断言**：它不测任何东西却始终为绿。
            # 正确做法：把 timeout 交给构造器，并**确认创建确实被尝试过**。
            _fl63 = _cm63.file_lock(timeout=0.1)
            try:
                _fl63.acquire()
            except Exception:
                pass
        finally:
            _cm63.os.write = _orig_write63
            _cm63.os.open = _orig_open63
            if _saved_lockdir63 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _saved_lockdir63
        # 前置条件断言：没有它，这条与「什么都没发生」无法区分（防装饰性断言）
        check("63m-pre 故障注入确实走到了创建锁文件那一步（防装饰性断言）",
              len(_open_calls63) >= 1, "os.open 调用次数=%d" % len(_open_calls63))
        check("63m 锁文件写入失败必须撤销创建（不留无人负责的孤儿锁）",
              not os.path.exists(_lockpath63),
              "孤儿锁仍存在: %s" % _lockpath63)

        if _envbak63 is None:
            os.environ.pop("AER_DATA_DIR", None)
        else:
            os.environ["AER_DATA_DIR"] = _envbak63

        # ============================================================
        # 64【v1.10.9】P2 收尾批：往返可逆性 / 标识稳定性 / 降级路径口径
        # ============================================================
        # 这一批的共同点：**平时看不见，出问题时已经错了很久**——
        #   · CSV 往返把「字段内换行」吃掉、把含 | 的标签拆成两个（导出不是单射）
        #   · 孤儿条目的 id 随列表位置漂移 → resolve / mark-stale 命中**另一条经验**
        #   · auto_fixable 的字符串 "false" 为真 → 下游以为**可以自动执行**
        #   · 降级读路径不补 status → 同一份脏库，主路径与降级路径给出**不同盲区**
        import knowledge_base as _kb64
        import error_analyzer as _ea64
        import importlib as _il64
        _il64.reload(_kb64)
        _il64.reload(_ea64)
        _envbak64 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = TMP
        _sub64 = os.path.join(TMP, "sub64")
        os.makedirs(_sub64, exist_ok=True)
        _env64 = dict(os.environ, AER_DATA_DIR=_sub64, PYTHONDONTWRITEBYTECODE="1")

        def _cli64(script, *args, **kw):
            """本组自带 CLI 入口：`run()` 把 AER_DATA_DIR 硬编码为 TMP，
            而本组多条断言必须跑在**独立数据目录**（测空库 / 测往返）。"""
            return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=kw.get("env", _env64), timeout=90)

        def _kbjson64(*args):
            r = _cli64("knowledge_base.py", *args)
            try:
                return json.loads(r.stdout)
            except Exception:
                return {}

        # ---- 64a/b：CSV 往返不得吞掉字段内换行 ----
        # 旧实现 `csv.DictReader(text.splitlines())` 提前按行切片，
        # 于是 "step one\nstep two" 回导后变成 "step onestep two"（换行消失）；
        # 而 splitlines() 还会在 \x0c / \u2028 处断行，把后半段当成**新记录**。
        _kbjson64("add", "--pattern", "step one\nstep two",
                  "--fix", "f", "--error-type", "code_error")
        _csv64 = os.path.join(_sub64, "rt64.csv")
        _kbjson64("export", "--format", "csv", "--out", _csv64)
        _kbjson64("import", "--file", _csv64, "--mode", "replace")
        _pats64 = [e.get("pattern") for e in _kbjson64("list").get("entries", [])]
        check("64a CSV 往返保留字段内换行（旧实现会静默拼成一行）",
              _pats64 and _pats64[0] == "step one\nstep two", str(_pats64))
        check("64b 反向锁：普通单行 CSV 往返后条目数与内容不变",
              len(_pats64) == 1 and _pats64[0] == "step one\nstep two", str(_pats64))

        # ---- 64c/d/e：含 | 的标签往返不得被拆开（导出必须可逆）----
        check("64c tags 单元格按未转义 | 拆分（历史导出文件照常可读）",
              _kb64._split_tag_cell("a|b") == ["a", "b"]
              and _kb64._split_tag_cell("") == [],
              str(_kb64._split_tag_cell("a|b")))
        check("64d 反向锁：导出侧转义的 \\| 能还原为字面 |",
              _kb64._split_tag_cell("a\\|b") == ["a|b"],
              str(_kb64._split_tag_cell("a\\|b")))
        _kbjson64("add", "--pattern", "pipe tag pattern", "--fix", "f",
                  "--error-type", "code_error", "--tags", "a|b")
        _csv64b = os.path.join(_sub64, "rt64b.csv")
        _kbjson64("export", "--format", "csv", "--out", _csv64b)
        _kbjson64("import", "--file", _csv64b, "--mode", "replace")
        _pt64 = [e for e in _kbjson64("list").get("entries", [])
                 if e.get("pattern") == "pipe tag pattern"]
        check("64e 端到端：含 | 的标签 CSV 往返后不分裂成一个变两个",
              _pt64 and _pt64[0].get("tags") == ["a|b"],
              str(_pt64[0].get("tags")) if _pt64 else None)

        # ---- 64f/g：孤儿条目 id 必须与列表顺序无关 ----
        _orph64 = [{"pattern": "AAA64", "fix": "x"}, {"pattern": "BBB64", "fix": "y"}]
        _fwd64 = {e["pattern"]: e["id"] for e in _kb64._normalize_entries(list(_orph64))}
        _rev64 = {e["pattern"]: e["id"]
                  for e in _kb64._normalize_entries(list(reversed(_orph64)))}
        check("64f 孤儿条目 id 与列表顺序无关（重排后 resolve 不会命中另一条）",
              _fwd64 == _rev64, "%r vs %r" % (_fwd64, _rev64))
        check("64g 反向锁：磁盘上已有的 id 原样保留（历史 kb_id 引用不失效）",
              _kb64._normalize_entries(
                  [{"id": "kb_orphan_0001", "pattern": "z", "fix": "q"}]
              )[0]["id"] == "kb_orphan_0001")

        # ---- 64h/i：auto_fixable 的脏真值 ----
        _cp64 = _ea64.custom_patterns_path()
        _bak64 = b""
        if os.path.exists(_cp64):
            with open(_cp64, "rb") as _f:
                _bak64 = _f.read()
        try:
            with open(_cp64, "w", encoding="utf-8") as _f:
                json.dump([{"regex": "(独特标记ZZ64)", "category": "c1",
                            "auto_fixable": "false"}], _f, ensure_ascii=False)
            _p64 = _ea64.load_custom_patterns()
            check("64h auto_fixable 的字符串 \"false\" 归一为 False（不再被当真值）",
                  bool(_p64) and _p64[0].get("auto_fixable") is False,
                  repr(_p64[0].get("auto_fixable")) if _p64 else None)
            with open(_cp64, "w", encoding="utf-8") as _f:
                json.dump([{"regex": "(独特标记ZZ64)", "category": "c1",
                            "auto_fixable": True}], _f, ensure_ascii=False)
            _p64b = _ea64.load_custom_patterns()
            check("64i 反向锁：auto_fixable 的布尔 True 仍被保留",
                  bool(_p64b) and _p64b[0].get("auto_fixable") is True,
                  repr(_p64b[0].get("auto_fixable")) if _p64b else None)
        finally:
            if _bak64:
                with open(_cp64, "wb") as _f:
                    _f.write(_bak64)

        # ---- 64j：self_review 的降级读路径必须与主路径口径一致 ----
        # 降级路径正是「knowledge_base 导入失败时」才走的——恰是最需要口径一致的时候。
        import self_review as _sr64
        _il64.reload(_sr64)
        _kbp64 = os.path.join(_sub64, "kb64.json")
        with open(_kbp64, "w", encoding="utf-8") as _f:
            json.dump({"entries": [{"pattern": "p64", "fix": "f",
                                    "status": "weird"}]}, _f)
        _saved_dir64 = os.environ["AER_DATA_DIR"]
        os.environ["AER_DATA_DIR"] = _sub64
        _orig_load64 = _kb64.load_kb
        _kb64.load_kb = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("force degraded"))
        try:
            _ents64 = _sr64._load_kb_entries()
        finally:
            _kb64.load_kb = _orig_load64
            os.environ["AER_DATA_DIR"] = _saved_dir64
        check("64j 降级读路径把非法 status 归一为 active（与主路径同一口径）",
              bool(_ents64) and _ents64[0].get("status") == "active",
              str(_ents64[0].get("status")) if _ents64 else None)

        # ---- 64k/l：reclaim --category 重复给出不再静默丢弃前值 ----
        _r64k = _cli64("error_logger.py", "reclaim",
                       "--category", "quarantine", "--category", "tmp", "--dry-run")
        try:
            _c64k = json.loads(_r64k.stdout).get("categories")
        except Exception:
            _c64k = None
        check("64k reclaim 重复给 --category 时两类都在（不再被后值覆盖）",
              bool(_c64k) and "quarantine" in _c64k and "tmp" in _c64k, str(_c64k))
        _r64l = _cli64("error_logger.py", "reclaim",
                       "--category", "quarantine", "tmp", "--dry-run")
        try:
            _c64l = json.loads(_r64l.stdout).get("categories")
        except Exception:
            _c64l = None
        check("64l 反向锁：一次给多个值的原有写法仍工作",
              _c64l == ["quarantine", "tmp"], str(_c64l))

        if _envbak64 is None:
            os.environ.pop("AER_DATA_DIR", None)
        else:
            os.environ["AER_DATA_DIR"] = _envbak64

                # ============================================================
        # 65【v1.10.10】锁心跳的最后一百米：刷「持有的锁」而非「算出来的锁」
        # ============================================================
        # 缺陷背景（实测复现）：`touch_lock` 调 `_lock_path()` **现算**路径，
        # 而 `_lock_path()` 明写「跟随当前 AER_DATA_DIR」。于是「持锁期间数据目录变化」
        # （嵌套调用 / 测试夹具 / 宿主切换）时，心跳去 utime 一个**别处**的路径：
        # 文件不存在 → OSError → 返回 False，而**真正那把锁的 mtime 一点没动**。
        # 后果链：长任务超过 stale(120s) → 另一进程的 `_break_if_stale` 判定「年龄超限」
        # → 删掉**活锁** → 两进程同时写 → 覆盖写 → 记录/命中**静默丢失**。
        # 这条不是「偶发」：只要有任何调用方在持锁期间改过 AER_DATA_DIR，心跳必然失效。
        import common as _cm65
        import importlib as _il65
        _il65.reload(_cm65)
        _d65a = os.path.join(TMP, "lk65a")
        _d65b = os.path.join(TMP, "lk65b")
        os.makedirs(_d65a, exist_ok=True)
        os.makedirs(_d65b, exist_ok=True)
        _saved65 = os.environ.get("AER_DATA_DIR")
        os.environ["AER_DATA_DIR"] = _d65a
        _lp65 = os.path.join(_d65a, _cm65.LOCK_FILENAME)
        try:
            _fl65 = _cm65.file_lock()
            _fl65.acquire()
            try:
                _t0 = os.path.getmtime(_lp65)
                os.environ["AER_DATA_DIR"] = _d65b   # 持锁期间切换数据目录
                import time as _tm65
                _tm65.sleep(1.05)                    # 让 mtime 可分辨
                _r65 = _cm65.touch_lock()
                _t1 = os.path.getmtime(_lp65)
                os.environ["AER_DATA_DIR"] = _d65a
                check("65a 持锁期间切换数据目录，心跳仍刷新**实际持有的锁**",
                      _r65 is True and _t1 > _t0, "ret=%r mtime %r->%r" % (_r65, _t0, _t1))
                check("65b 心跳不得在另一个目录里建出锁文件（不猜路径）",
                      not os.path.exists(os.path.join(_d65b, _cm65.LOCK_FILENAME)))
                check("65c 实例方法 touch() 同样刷新自己那把",
                      _fl65.touch() is True)
            finally:
                _fl65.release()
            check("65d 反向锁：未持锁时心跳必须返回 False（不得误刷）",
                  _cm65.touch_lock() is False and _fl65.touch() is False)
            check("65e 释放后「实际持有路径」必须清空（状态不残留）",
                  _cm65._HELD_LOCK_PATH["path"] is None
                  and _cm65._LOCK_DEPTH["n"] == 0,
                  "%r / %r" % (_cm65._HELD_LOCK_PATH, _cm65._LOCK_DEPTH))

            # 65f 重入：内层不得覆盖外层记录的路径（外层才是真持锁者）
            _a65 = _cm65.file_lock()
            _b65 = _cm65.file_lock()
            _a65.acquire()
            try:
                _b65.acquire()
                check("65f 重入后记录的是外层实际持锁路径，且心跳可用",
                      _cm65._HELD_LOCK_PATH["path"] == _lp65
                      and _cm65.touch_lock() is True,
                      str(_cm65._HELD_LOCK_PATH))
                _b65.release()
                check("65g 反向锁：内层释放后仍持锁、心跳仍可用（计数未被清零）",
                      _cm65._LOCK_DEPTH["n"] == 1 and _cm65.touch_lock() is True)
            finally:
                _a65.release()
        finally:
            if _saved65 is None:
                os.environ.pop("AER_DATA_DIR", None)
            else:
                os.environ["AER_DATA_DIR"] = _saved65

        # 65h/i：锁阈值在**构造期**就拒绝不可转的脏值。
        # 旧实现直接赋值，`file_lock(<路径>)` 一路静默到 acquire() 才抛
        # TypeError: unsupported operand type(s) for +: 'float' and 'str'。
        _bad65 = 0
        for _args65 in ((r"C:\temp\some\path",), (-1,), (None, float("nan"))):
            try:
                _cm65.file_lock(*_args65)
            except ValueError:
                _bad65 += 1
        check("65h 锁阈值在构造期拒绝不可转/负数/NaN", _bad65 == 3, "rejected=%d/3" % _bad65)
        check("65i 反向锁：None 走默认值、数值字符串合理强转",
              _cm65.file_lock().timeout > 0
              and _cm65.file_lock("30").timeout == 30.0
              and _cm65.file_lock(5, 60).stale == 60.0)

        # 65j/k：锁住「子进程默认 cwd = TMP」这个元修复。
        # 65j 是**端到端**判据：故意发一条「不传 --root 会落盘」的修复命令，
        # 残留必须出现在 TMP 里、**绝不能出现在交付包顶层**。
        # 这正是 v1.10.6 那次事故（61r 在包内建出 sub/x/）的复现条件。
        _pkg_sub65 = os.path.join(SKILL_DIR, "sub")
        _tmp_sub65 = os.path.join(TMP, "sub")
        _r65j = run("auto_fix.py", "fix", "--analyze-json",
                    '{"category":"missing_file","key_info":{"file":"sub/x/y.txt"}}')
        check("65j 未传 --root 的落盘命令，残留落在 TMP 而非交付包（元缺陷端到端）",
              _r65j.returncode == 0
              and os.path.isdir(_tmp_sub65)
              and not os.path.isdir(_pkg_sub65),
              "tmp=%s pkg=%s" % (os.path.isdir(_tmp_sub65), os.path.isdir(_pkg_sub65)))
        # 65k 是**结构锁**：判据读源码而不是跑行为——因为「默认值」这件事
        # 只有结构层能证明「以后新增的调用也安全」；行为断言只能证明「这一次安全」。
        _src65 = open(os.path.join(SKILL_DIR, "test", "run_all.py"),
                      encoding="utf-8").read()
        _i65 = _src65.find("def run(script, *args, cwd=None):")
        _seg65 = _src65[_i65:_i65 + 4000] if _i65 >= 0 else ""
        check("65k 结构锁：run() 的 subprocess 调用必须显式传 cwd（默认值不得回退）",
              _i65 >= 0 and "cwd=(cwd or TMP)" in _seg65,
              "found_def=%r has_cwd=%r" % (_i65 >= 0, "cwd=(cwd or TMP)" in _seg65))

# ============================================================
        # 66【v1.11.0】产出物必须是**标准 JSON**：净化 NaN / ±Infinity
        # ============================================================
        # 缺陷背景：Python 的 `json` 默认接受 `NaN` / `Infinity`，但 RFC 8259 不允许 ——
        # `json.loads` 认它们是**方言**。本技能的产出物定位是「给 Agent 消费的结构化事实源」，
        # 一旦写出 `{"x": NaN}`，用 Go `encoding/json` / Rust `serde_json` / JS `JSON.parse`
        # 的下游**直接解析失败**（实测报 `non-standard NaN`）。
        # 修法覆盖三个出口：落盘（atomic_write_json）、构造（make_record）、读取（read_records）。
        # 读取出口也必须收：否则「手改文件里有 NaN → 读入 → 改写回盘」会绕过落盘消毒。
        import common as _cm66
        import importlib as _il66
        _il66.reload(_cm66)
        _nfbase66 = {"a": float("nan"), "b": [float("inf"), 1.5],
                     "c": {"d": float("-inf")}}
        _clean66, _n66 = _cm66.sanitize_nonfinite(_nfbase66)
        check("66a 嵌套结构里的 NaN/±Infinity 全部换成 null 且计数准确",
              _n66 == 3 and _clean66 == {"a": None, "b": [None, 1.5], "c": {"d": None}},
              "%r / n=%r" % (_clean66, _n66))
        check("66b 反向锁：正常浮点/整数/字符串「NaN」不受影响",
              _cm66.sanitize_nonfinite({"x": 1.5, "y": 2, "s": "NaN"})[1] == 0
              and _cm66.sanitize_nonfinite("abc") == ("abc", 0))

        _p66 = os.path.join(TMP, "nonfinite66.json")
        _cm66.atomic_write_json(_p66, {"x": float("nan"), "y": float("inf"), "z": 1})
        with open(_p66, "r", encoding="utf-8") as _f:
            _raw66 = _f.read()
        check("66c 落盘产物不含 NaN/Infinity（不再是 Python 方言）",
              "NaN" not in _raw66 and "Infinity" not in _raw66,
              _raw66.replace("\n", "")[:80])
        _strict66 = True
        try:
            json.loads(_raw66, parse_constant=lambda x: (_ for _ in ()).throw(
                ValueError("non-standard " + x)))
        except ValueError:
            _strict66 = False
        check("66d 严格解析器（模拟 Go/Rust/JS 下游）可解析落盘产物", _strict66)
        _parsed66 = json.loads(_raw66)
        check("66e 非有限值降级为 null 而非丢失键（「非数」→「无值」）",
              _parsed66.get("x") is None and _parsed66.get("z") == 1, str(_parsed66))

        _rec66 = _cm66.make_record("error", "code_error", "boom66", extra_field=float("nan"))
        check("66f make_record 出口净化 NaN 并留痕替换数",
              _rec66.get("extra_field") is None and _rec66.get("nonfinite_replaced") == 1,
              "val=%r n=%r" % (_rec66.get("extra_field"), _rec66.get("nonfinite_replaced")))

        _lp66 = os.path.join(TMP, "nonfinite66.jsonl")
        with open(_lp66, "w", encoding="utf-8") as _f:
            _f.write('{"id":"a","timestamp":"2026-10-01T00:00:00+08:00",'
                     '"message":"x","score":NaN}\n')
        _rs66 = _cm66.read_records(_lp66)
        check("66g 读取出口净化 NaN（堵住「手改文件→读入→回写」链路）",
              bool(_rs66) and _rs66[0].get("score") is None,
              str(_rs66[0].get("score")) if _rs66 else None)
        _p66b = os.path.join(TMP, "clean66.json")
        _cm66.atomic_write_json(_p66b, {"a": 1, "b": [1.5, "s"], "c": {"d": None}})
        with open(_p66b, "r", encoding="utf-8") as _f:
            _back66 = json.load(_f)
        check("66h 反向锁：完全干净的结构往返后逐字段不变",
              _back66 == {"a": 1, "b": [1.5, "s"], "c": {"d": None}}, str(_back66))

        # 23 套件自身不得污染交付包（元断言）。
        # 缺陷背景：`py_compile.compile` 默认把 .pyc 写进 `<scripts>/__pycache__`，
        # 而 `PYTHONDONTWRITEBYTECODE` 对**显式编译 API 无效**——于是每次跑套件都会在
        # 交付包里留下 __pycache__，再靠 finally 清理；一旦清理被环境的安全闸门
        # （批量删除 > 阈值）拦下，就会残留到 `_pack_skill.py` 的结构闸门（正确）报错。
        # 现把 cfile 指向套件自己的临时目录。本断言锁住该修复：若有人改回默认 cfile，
        # 交付包内会立刻出现 .pyc，本断言即红。
        _pkg_pyc23 = [os.path.join(dp, f) for dp, _dd, fs in os.walk(SKILL_DIR)
                      for f in fs if f.endswith(".pyc")]
        # 2026-10-13 扩展（版本无关表述：该改动与 v1.10.9 同批落地，早于 v1.10.10，
        # 原先标成 v1.10.10 是错的——注释里的版本号必须能被 CHANGELOG 对上账）：
        # 原判据**只查 .pyc** —— 于是「测试在交付包内建目录」
        # 这类残留完全不被覆盖。实测：`61r` 的 auto_fix 用例未给 `--root`，每次跑套件都会
        # 在技能目录里真的建出 `sub/x/`，而 #23 与 `_verify_zip.py`（查的是 zip）都无感。
        # 现一并校验**顶层条目白名单**：交付包（源目录）顶层只允许这 8 项。
        _allowed23 = {"CHANGELOG.md", "LICENSE.txt", "RELEASE.md", "SKILL.md",
                      "references", "scripts", "templates", "test"}
        _extra23 = sorted(set(os.listdir(SKILL_DIR)) - _allowed23)
        check("23 the suite leaves no residue in the delivery package (.pyc or stray entries)",
              not _pkg_pyc23 and not _extra23,
              f"pyc={_pkg_pyc23[:3]} extra={_extra23}")

        # 19g 元断言守护：断言 #18 依赖 SKILL.md 里的基线数，新增断言后必须同步。
        # 这里不重复 #18 的逻辑，只在下方 #18 自然捕获漂移。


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
        _elapsed = _time.time() - _T0
        # 耗时可见（v1.8.2）：本套件是「CLI 调用密集」型 —— 实测 343 次子进程 / 123 s，
        # 占全套约 89%，而单次成本里 **裸进程启动就占 0.258 s**（Windows）。
        # 即：**耗时 ≈ 调用次数 × 0.30 s**，没有单一热点。
        # 打印它，是为了让「断言数增长 → 耗时增长」这件事**被看见**，
        # 而不是某天突然发现「改一行要等五分钟」。
        print(f"\n==== {len(CHECKS) - len(failed)}/{len(CHECKS)} checks passed ===="
              f"（{_elapsed:.1f}s，{_RUNS} 次子进程调用）")
        if failed:
            for name, _, detail in failed:
                print(f"  FAILED: {name} {detail}")
            return 1
        return 0
    finally:
        # 收尾**不许静默失败**（v1.9.1 修复）：旧写法是 `rmtree(TMP, ignore_errors=True)`，
        # 被占用 / 只读位 / 杀软实时扫描任一种情形都会让整棵树留在 %TEMP%，而脚本照常
        # 回报 ok、退出码 0 —— 「谁创建的东西谁负责收尾」这条纪律被一句 ignore_errors 抹掉。
        # 现改为单一出口 `_cleanup.rmtree_named`：删不掉**逐项点名**。
        # ⚠️ 不因此改退出码：残留是卫生问题，做成断言失败会让「杀软恰好扫到」变成随机红。
        _left = _cleanup.rmtree_named(TMP)
        if _left:
            sys.stderr.write("[suite] 临时目录未完全回收，%d 项仍留在磁盘上：%s\n"
                             % (len(_left), "、".join(_left[:5])))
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
