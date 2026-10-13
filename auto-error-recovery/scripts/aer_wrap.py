#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令包装器：执行命令，非零退出时自动记录到错误库。

用法：
  python aer_wrap.py --type code_error --tool bash -- python script.py
  python aer_wrap.py --type tool_error --severity high --auto-cause -- pip install xyz
  python aer_wrap.py --type code_error --no-log -- pytest -q

设计目标：闭环第一步「捕获并记录」此前完全依赖 Agent 自觉——忘了跑 log，
后面七步（归因 / 查库 / 反思 / 修复 / 沉淀 / 自检 / 回顾）全是空谈。
包装器把「执行」与「记录」绑在一起：命令失败即自动落盘，不需要记得「出错后再 log」。

与豆包版 scripts/aer_wrap.py 职责相同，实现按本版口径重写，差异如下：

  1. **记录复用 error_logger.cmd_log 全链路**（重复检测 / --auto-cause 归因 /
     知识库回溯并落盘 suggested_kb_ids），而不是在包装器内自己拼一条精简记录。
     豆包版在包装器里重新实现了指纹正则（`_FP_TOKEN_RE`），等于指纹逻辑的第二真相——
     本版从 v1.7.0 起就在消灭这类「同名异实现」漂移，这里刻意不复制。
  2. 子进程输出显式 `encoding="utf-8"`（豆包版只写 text=True，Windows 中文会乱码）。
  3. 超时可配（`--timeout`，默认 300 秒），不是硬编码常量。
  4. 支持 `--no-log`：预期内的失败（如跑测试负例）不该污染错误库。
  5. 命令以**参数列表**执行、不经 shell，天然规避 shell 注入；
     记录里的命令串用 shlex.join 还原引号，不会像 " ".join 那样丢掉参数边界。
"""
import argparse
import contextlib
import io as _io
import json
import os
import shlex
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import error_logger  # noqa: E402
from common import (ERROR_TYPES, SEVERITIES, JsonArgumentParser,  # noqa: E402  v1.9.4
                    nonneg_int)   # argparse type= 校验器（v1.9.9：与全库数值参数同口径）

DEFAULT_TIMEOUT = 300
MAX_MSG_LEN = 500


def _run(cmd_parts, timeout):
    """执行命令，返回 (退出码, stdout, stderr)。异常一律转成可判定的退出码。"""
    try:
        r = subprocess.run(cmd_parts, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode, r.stdout or "", r.stderr or ""
    except FileNotFoundError as e:
        return 127, "", str(e)
    except subprocess.TimeoutExpired:
        return 124, "", "命令执行超时（%d 秒）" % timeout
    except PermissionError:
        return 126, "", "没有执行该命令的权限"
    except Exception as e:  # 兜底：包装器自身出错也必须给出可判定的退出码
        return 1, "", "包装器内部错误: %s" % e


def _record(args, cmd_str, error_msg, exit_code, cmd_parts=None):
    """把失败记录进错误库；返回 cmd_log 的输出 dict。

    复用 cmd_log 而非自建记录，是为了让包装器捕获的错误同样享有完整闭环：
    重复犯错告警、自动归因、以及命中知识库时写入 suggested_kb_ids
    （后者决定 resolve 时能否自动回填修复成功率）。

    v1.10.6：`cmd_parts` 是**结构化 argv**，一并落进 `command_argv` 字段。
    原因：`cmd_str` 由 shlex.join 生成，它对含单引号的参数采用 POSIX 转义 `'"'"'`，
    而 verify 侧用 `shlex.split(posix=False)` 解析——**两端约定不一致，往返有损**。
    实测 `-- echo "it's"` 记录的命令还原后变成 ['echo', 'it', "'", 's']（3 个参数而非 2 个），
    verify 于是执行了**另一条命令**，exit 0 后又自动 resolve 成「已修复」——
    一个由往返损失造出来的**假成功**。存 argv 是唯一无损的做法。
    """
    ns = argparse.Namespace(
        type=args.type,
        message=error_msg,
        context="命令: %s\n退出码: %d" % (cmd_str, exit_code),
        severity=args.severity,
        root_cause=args.root_cause or "",
        reflection="",
        tool=args.tool or "",
        cmd=cmd_str,
        task=args.task or "",
        project=args.project or "",
        cwd=os.getcwd(),
        auto_cause=args.auto_cause,
        command_argv=list(cmd_parts) if cmd_parts else None,
    )
    # cmd_log 会把 JSON 打到 stdout；包装器必须把原始 stdout 原样留给用户，
    # 故这里临时把它的输出接走（解析后只把摘要写 stderr）。
    buf = _io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            error_logger.cmd_log(ns)
    except Exception as e:  # 记录失败绝不能改变用户对命令成败的判断
        return {"ok": False, "error": str(e)}
    try:
        return json.loads(buf.getvalue() or "{}")
    except Exception:
        return {}


def main():
    parser = JsonArgumentParser(
        description="命令包装器：执行命令，非零退出时自动记录到错误库")
    parser.add_argument("--type", required=True, choices=ERROR_TYPES,
                        help="tool_error|code_error|logic_error|validation_error|other")
    parser.add_argument("--tool", default="", help="工具名（bash / power_shell / ...）")
    parser.add_argument("--severity", default="medium", choices=SEVERITIES)
    parser.add_argument("--auto-cause", action="store_true", help="自动推断根因")
    parser.add_argument("--task", default="", help="任务标签")
    parser.add_argument("--project", default="", help="项目标签")
    parser.add_argument("--root-cause", default="", help="指定根因（留空为未归因）")
    # v1.9.9：改 `nonneg_int`。旧写法放行 `--timeout -1`，它会被原样交给
    # `subprocess.run(timeout=-1)` → 立刻超时并报「命令执行超时（-1 秒）」。
    # 与 error_logger 的 `--timeout` 同批收敛，使**全库不再有裸 `type=int`**（元守卫 54d）。
    parser.add_argument("--timeout", type=nonneg_int, default=DEFAULT_TIMEOUT,
                        help="超时秒数（默认 %d）" % DEFAULT_TIMEOUT)
    parser.add_argument("--no-log", action="store_true",
                        help="失败也不记录（用于预期内的失败，如测试负例）")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="要执行的命令（用 -- 与包装器参数分隔）")
    args = parser.parse_args()

    cmd_parts = list(args.command or [])
    if cmd_parts and cmd_parts[0] == "--":
        cmd_parts = cmd_parts[1:]
    if not cmd_parts:
        print(json.dumps({"ok": False, "error": "未指定要执行的命令"}, ensure_ascii=False))
        return 2

    # shlex.join 会还原引号；" ".join 会丢掉含空格参数的边界，让记录不可复现
    cmd_str = shlex.join(cmd_parts)

    code, out, err = _run(cmd_parts, args.timeout)

    # 原样透传：调用方看到的 stdout/stderr 与直接执行命令一致
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)

    if code != 0 and not args.no_log:
        error_msg = (err or out or "命令退出码 %d" % code).strip()
        if len(error_msg) > MAX_MSG_LEN:
            error_msg = error_msg[:MAX_MSG_LEN] + "...(truncated)"
        info = _record(args, cmd_str, error_msg, code, cmd_parts)
        if info.get("ok") and info.get("id"):
            print("\n[aer_wrap] 错误已自动记录 id=%s root_cause=%s severity=%s"
                  % (info.get("id"), info.get("root_cause"), info.get("severity")),
                  file=sys.stderr)
            for tip in (info.get("known_fixes") or [])[:2]:
                print("[aer_wrap] 知识库已有同类教训 %s: %s"
                      % (tip.get("id"), (tip.get("fix") or "")[:80]), file=sys.stderr)
        else:
            print("\n[aer_wrap] 记录失败：%s（命令退出码 %d 不受影响）"
                  % (info.get("error", "未知原因"), code), file=sys.stderr)

    return code


if __name__ == "__main__":
    sys.exit(main())
