#!/usr/bin/env python3
"""
自动修复执行器（auto-error-recovery 1.15.0 · auto_fix 模块）- 分析错误并执行可修复的动作。

注：本文件 docstring 曾以 v1.4.0 标注，那是该模块最近一次功能变更的小版本；
包版本为 1.15.0，历史小版本演进见 CHANGELOG.md。

设计原则（安全红线）：
- 可逆且低风险的动作（创建父目录）可直接执行；
- 环境变更动作（pip install）默认只输出建议，必须 `--yes` 显式确认才执行；
- 不可逆动作（删除/覆盖）一律只给建议，不自动执行。

输入不可信原则（v1.4.0 新增）：
- 错误信息取自运行时环境，其中的「包名 / 路径」会被拼进真实命令；
- 任何包名先过 common.safe_package_name 白名单，再谈安装；
- 任何待创建目录先过 common.safe_create_dir_target，限定在 root（默认 cwd）之内；
- 校验不过时不产出命令、不产出建议，只给出拒绝理由——人也会复制粘贴。

用法:
  python auto_fix.py fix --message "<错误信息>" [--dry-run] [--yes] [--root <允许的根目录>]
  python auto_fix.py fix --analyze-json '<json>' [--dry-run] [--yes]
"""
import json
import os
import subprocess
import sys

# 导入同目录下的分析器
_guard_dir = os.path.dirname(os.path.abspath(__file__))
if _guard_dir not in sys.path:
    sys.path.insert(0, _guard_dir)  # 去重：避免重复插入让 sys.path 无界增长
# 上方原本是一行裸 insert：每次调用都插一次，长驻进程里 sys.path 会不断膨胀。
import error_analyzer
import common  # KB_DATA_DISCLAIMER 等常量经模块属性取用
from common import (clean_package_name, safe_create_dir_target, force_utf8_output,
                     main_guard, bare_invocation, JsonArgumentParser)


_SUPPLY_CHAIN_NOTICE = (
    "供应链提示：包名取自错误消息/调用方输入，pip install 会从默认源下载并执行其构建脚本；"
    "确认 --yes 前请先到 PyPI 核对包名拼写，谨防形近仿冒（typo-squatting）。"
)


def fix_missing_module(module_name, dry_run=False, confirmed=False):
    """安装缺失的 Python 包。默认不执行（除非 --yes 确认）。

    包名来自错误信息，属不可信输入：必须先在函数入口过白名单，
    绝不允许把 `../../evil`、`-r`、`https://...`、`pkg; <任意命令>` 之类的字符串拼进 argv。
    校验失败时 success=False 且 executed=False，并只给出拒绝理由——
    连「建议执行的命令文本」都不产出。
    """
    ok, pkg, reason = clean_package_name(module_name)
    if not ok:
        return {
            "action": "pip_install",
            "module": module_name,
            "success": False,
            "executed": False,
            "rejected": True,
            "reason": reason,
            "steps": [f"已拦截：{reason}"],
        }
    steps = []
    # v1.6.5：拼进 argv 的是**闸门验过的那个字符串**（clean_package_name 的返回值），
    # 不再是调用方手里的原始输入——「校验对象 ≠ 使用对象」是本技能反复复发的缺陷类。
    cmd = [sys.executable, "-m", "pip", "install", pkg]
    steps.append(f"拟执行: {' '.join(cmd)}")
    steps.append(_SUPPLY_CHAIN_NOTICE)
    if not confirmed:
        steps.append("未确认（缺 --yes），仅给出建议，不实际执行。")
        return {
            "action": "pip_install",
            "module": module_name,
            "success": False,
            "executed": False,
            "steps": steps,
        }
    if dry_run:
        steps.append("[dry-run] 跳过实际执行")
        return {
            "action": "pip_install", "module": module_name,
            "success": True, "executed": False, "steps": steps,
        }
    try:
        # 显式 utf-8：pip 的输出在中文 Windows 上默认按 cp936 解码，非 UTF-8 字节
        # 会 UnicodeDecodeError，把真正的 pip 报错吞成一句「执行异常」——
        # 与 aer_wrap / 测试套件里刻意写 encoding="utf-8" 是同一条纪律。
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        if proc.returncode == 0:
            steps.append("pip install 成功")
            verified = False
            try:
                import importlib
                # ⚠️ 已知取舍（L-1，刻意不改）：这里用 import 验证「装上了没」，
                # 代价是**会在本进程执行该包的顶层代码**。之所以接受：
                #   · 包名已过 safe_package_name 白名单（无路径/flag/远端源形态）；
                #   · pip install 本身已经执行过该包的构建脚本。
                # 若要彻底消除，应改为子进程执行 `python -c "import <pkg>"` 或用 `pip show`
                # 判断安装结果——那会多一次进程开销。改动前请先确认收益大于成本。
                importlib.import_module(module_name)
                steps.append(f"验证: import {module_name} 成功")
                verified = True
            except ImportError:
                steps.append("验证: import 失败（包名与模块名可能不同，如 Pillow/PIL），但 pip install 已成功")
            return {
                "action": "pip_install", "module": module_name,
                "success": True, "executed": True, "verified": verified,
                "supply_chain_notice": _SUPPLY_CHAIN_NOTICE, "steps": steps,
            }
        steps.append(f"pip install 失败: {proc.stderr.strip()[:200]}")
        return {
            "action": "pip_install", "module": module_name,
            "success": False, "executed": True, "steps": steps,
        }
    except subprocess.TimeoutExpired:
        steps.append("pip install 超时（120秒）")
        return {
            "action": "pip_install", "module": module_name,
            "success": False, "executed": True, "steps": steps,
        }
    except Exception as e:
        steps.append(f"执行异常: {e}")
        return {
            "action": "pip_install", "module": module_name,
            "success": False, "executed": True, "steps": steps,
        }


def fix_missing_file(file_path, dry_run=False, root=None):
    """如果文件路径的父目录不存在，自动创建目录（可逆、低风险，可直接执行）。

    即便是「只是建个目录」也必须限定作用范围：路径同样来自错误信息，
    形如 `FileNotFoundError: ... '../../../../tmp/evil/x'` 的输入会让一次自动修复
    在本机任意位置建目录。root 默认为当前工作目录，写到别处必须显式传 --root。

    v1.6.6（探针 D1 实锤）：路径同样可以是**非字符串**（`{"file": ["a","b"]}`），
    而 `os.path.dirname(list)` 直接 TypeError，整条 fix 以 unhandled_exception 崩溃。
    裁决方向与 pip 闸门一致：**拒绝，不摊平**——as_str 会把列表洗成 "['a', 'b']" 这种
    看着像路径的字符串，脏数据就借道变成了真实动作。
    """
    if not isinstance(file_path, str):
        return {"action": "create_parent_dir", "file": str(file_path)[:120],
                "success": False, "executed": False, "rejected": True,
                "reason": "路径不是字符串（实际类型 %s），拒绝据此建目录" % type(file_path).__name__,
                "steps": ["已拦截：路径不是字符串（实际类型 %s），拒绝据此建目录"
                          % type(file_path).__name__]}
    parent = os.path.dirname(file_path)
    steps = []
    if not parent:
        steps.append("无法确定父目录路径")
        return {"action": "create_parent_dir", "file": file_path, "success": False, "steps": steps}
    ok, target, reason = safe_create_dir_target(parent, base=root)
    if not ok:
        return {
            "action": "create_parent_dir", "file": file_path, "success": False,
            "executed": False, "rejected": True, "reason": reason,
            "steps": [f"已拦截：{reason}"],
        }
    if os.path.exists(target):
        steps.append(f"父目录已存在: {target}")
        return {"action": "create_parent_dir", "file": file_path, "target": target, "success": True, "note": "父目录存在但文件缺失，无法自动创建文件内容", "steps": steps}
    steps.append(f"创建父目录: {target}")
    if dry_run:
        steps.append("[dry-run] 跳过实际执行")
        return {"action": "create_parent_dir", "file": file_path, "target": target, "success": True, "executed": False, "steps": steps}
    try:
        os.makedirs(target, exist_ok=True)
        steps.append("目录创建成功")
        return {"action": "create_parent_dir", "file": file_path, "target": target, "success": True, "executed": True, "steps": steps}
    except OSError as e:
        steps.append(f"目录创建失败: {e}")
        return {"action": "create_parent_dir", "file": file_path, "target": target, "success": False, "executed": True, "steps": steps}


def cmd_fix(args):
    """分析错误并执行自动修复。"""
    if args.analyze_json:
        try:
            analysis = json.loads(args.analyze_json)
        except ValueError as e:
            # 非法 JSON 必须给出可判断的 ok:false，而不是抛一张栈：
            # 本技能的输出约定要求调用方一律以 ok / status 字段判断成败，
            # traceback 会把这个信息埋在几百字节噪音里，调用方无法据此分支。
            print(json.dumps({
                "ok": False,
                "error": f"--analyze-json 不是合法 JSON：{e}",
                "hint": "请用引号包裹整个 JSON，例如 --analyze-json '{\"category\":\"missing_module\"}'",
            }, ensure_ascii=False, indent=2))
            return
        # 合法 JSON 但**非对象**（如 [1,2]、3、"str"）同样必须给 ok:false：
        # 下游一律 analysis.get(...) 取字段，非 dict 会在 .get 上 AttributeError
        # 抛栈——与非法 JSON 一样破坏「调用方以 ok 字段判断成败」的输出契约。
        if not isinstance(analysis, dict):
            print(json.dumps({
                "ok": False,
                "error": f"--analyze-json 必须是 JSON 对象，实际为 {type(analysis).__name__}",
                "hint": "正确结构示例: {\"category\":\"missing_module\",\"key_info\":{\"module\":\"requests\"}}",
            }, ensure_ascii=False, indent=2))
            return
    else:
        patterns = error_analyzer.classify_error(args.message)
        key_info = error_analyzer.extract_key_info(args.message)
        if patterns:
            primary = patterns[0]
            root_cause = error_analyzer.infer_root_cause(primary["category"], key_info, args.message)
            analysis = {
                "category": primary["category"],
                "auto_fixable": primary["auto_fixable"],
                "root_cause": root_cause,
                "strategy": primary["strategy"],
                "key_info": key_info,
            }
        else:
            analysis = {"category": "unknown", "auto_fixable": False, "key_info": key_info}

    category = analysis.get("category", "unknown")
    key_info = analysis.get("key_info", {})
    # --analyze-json 是外部构造的结构化输入：key_info 非对象（如 [1,2]、3）时，
    # 下游 key_info.get(...) 会 AttributeError 抛栈。对象与否在这里一次性收口，
    # 与上面「analysis 必须是对象」是同一条纪律——结构校验要覆盖被取用的每个字段。
    if not isinstance(key_info, dict):
        key_info = {}
        # 归一化后必须**回写** analysis：输出里带着 analysis 原样返回，
        # 而下游（人 / Agent）读的是 `analysis["key_info"]`。此前只改了局部变量，
        # 于是出现「修复逻辑用的是干净的 {}、输出的 analysis 里却仍是非对象」的自相矛盾，
        # 调用方按输出取值会踩到与此处同样的 AttributeError。
        analysis["key_info"] = key_info
    # 目录类修复的作用范围：默认当前工作目录，需写到别处必须由调用方显式 --root 授权
    root = getattr(args, "root", "") or None
    output = {
        "ok": True,
        "category": category,
        "dry_run": args.dry_run,
        "confirmed": args.yes,
        "root": os.path.abspath(root or os.getcwd()),
        "analysis": analysis,
        "fix_result": None,
        "suggestion": None,
    }

    # 已知教训召回：报错文本同样可用于检索知识库，先给已知修复法，再谈自动执行。
    # record=False —— auto_fix 处于 log 下游，log 已为同一条错误记过一次命中；
    # 这里只是把同一份建议换个出口再给一次，一次事故不该注水两次计数。
    if args.message:
        try:
            import knowledge_base
            _tips = knowledge_base.consult(args.message, min_score=0.3, top=2, record=False)
        except Exception:
            _tips = None  # 召回失败不得阻塞修复动作本身
        if _tips:
            output["known_fixes"] = _tips
            output["known_fix_note"] = (common.KB_DATA_DISCLAIMER + " "
                                        "下列经验来自知识库（本次不计命中，已在 log 时计入）；"
                                        "先照此处理，若无效请用 knowledge_base add --force 更新原条目，"
                                        "而不是新增一条重复经验。")
            # 读取侧回显面（第十三轮探针 P6b 的 auto_fix 分支实锤）：known_fixes 里的
            # fix 文本实测出现过 `export NPM_TOKEN=AKIA… 后重试`——库内原文经这个载荷
            # 原样外发，而此前零计数。载体 = 本次真打印的这两条经验。
            output.update(common.outward_flags(entries=_tips))

    # 根据分类执行自动修复（全部经确认闸门）
    # v1.6.5（探针 P-B12）：dispatch 此前只看 category，**从不读 analysis["auto_fixable"]**
    # ——于是 `--analyze-json` 里明写 `"auto_fixable": false` 的一条，照样会被真的动手
    # （建目录 / 装包）。这个字段是分析侧对「能不能自动修」的判定，执行侧不看它，
    # 等于把「只建议」的东西变成了「已执行」。现在：显式声明不可自动修复即只给建议。
    # v1.6.6（探针 D2，同一判据的 fail-open 半边）：`is not False` 只挡住了布尔 false，
    # 而 `--analyze-json` 是**外部构造**的输入，`"auto_fixable": "false"` / `0` / `null`
    # 一律穿过守卫照样执行——判据写的是「别是 false」，用的却是「能不能自动修」，
    # 校验对象 ≠ 使用对象。现在收紧为「声明了就必须是布尔真才授权」；
    # **完全未声明**仍按分类规则走（历史行为，由反向锁 210r/210d 固定，不 over-tighten）。
    _af_declared = "auto_fixable" in analysis
    _af = analysis.get("auto_fixable")
    auto_ok = (_af is True) if _af_declared else True
    if not auto_ok:
        output["suggestion"] = analysis.get("strategy") or "分析判定该错误不支持自动修复，请人工排查。"
        output["fix_result"] = {
            "action": "none", "success": False, "executed": False, "rejected": True,
            "steps": ["分析结论 auto_fixable=%r：本工具不代为改动文件系统或环境，仅给出策略建议"
                      % (_af,)],
        }
    elif category == "missing_module" and key_info.get("missing_module"):
        # **原样传入**而非 as_str 摊平：闸门对非字符串的裁决就是「拒绝」（16o 锁），
        # 摊成 "123" / "['a', 'b']" 反而把脏数据洗成了看起来合法的包名。
        output["fix_result"] = fix_missing_module(key_info["missing_module"],
                                                  args.dry_run, confirmed=args.yes)
    elif category == "missing_file" and key_info.get("file"):
        # 建父目录刻意不套 --yes：它是可逆、低风险的动作，且作用范围已被
        # safe_create_dir_target 限定在 --root（缺省=cwd）之内——见函数 docstring。
        # 本次真正补的是上面那条：声明了 auto_fixable=false 就不该走到这里。
        output["fix_result"] = fix_missing_file(key_info["file"], args.dry_run, root=root)
    else:
        output["suggestion"] = analysis.get("strategy", "无法自动修复，请手动排查。")
        output["fix_result"] = {
            "action": "none", "success": False, "executed": False,
            "steps": ["该错误类型不支持自动修复，需手动处理（如需安装依赖请显式 --yes 确认）"],
        }

    # S2（第二十六轮探针实锤）：唯一打印出口整体过严格化，不在构造处逐字段猜形状。
    # 刻意放在**回显**这一步而不是分派之前 —— `key_info["missing_module"]=Infinity` 要靠
    # 「它不是字符串」被包名闸门拒掉；提前换成 "inf" 反倒成了合法形状的包名。
    print(json.dumps(common.strict_json_payload(output), ensure_ascii=False, indent=2))


def main():
    force_utf8_output()
    parser = JsonArgumentParser(description="自动修复执行器")
    sub = parser.add_subparsers(dest="action")

    p_fix = sub.add_parser("fix", help="分析错误并执行自动修复")
    p_fix.add_argument("--message", default="", help="错误信息")
    p_fix.add_argument("--analyze-json", default="", help="直接传入 error_analyzer 的 JSON 输出")
    p_fix.add_argument("--dry-run", action="store_true", help="预览模式，不实际执行")
    p_fix.add_argument("--yes", action="store_true", help="确认执行环境变更（如 pip install）")
    p_fix.add_argument("--root", default="",
                       help="允许创建目录的根位置，默认当前工作目录；写到别处必须显式指定")

    args = parser.parse_args()
    if args.action == "fix":
        if not args.message and not args.analyze_json:
            print(json.dumps({"ok": False, "error": "必须提供 --message 或 --analyze-json"}, ensure_ascii=False))
            return
        cmd_fix(args)
    else:
        # v1.6.5（探针 P-A10）：同上，裸调用走 JSON 契约出口。
        bare_invocation("auto_fix.py", sub)


if __name__ == "__main__":
    main_guard(main, "auto_fix.py")
