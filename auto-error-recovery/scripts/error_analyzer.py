#!/usr/bin/env python3
"""
错误分析器（auto-error-recovery 1.15.0 · error_analyzer 模块）- 对错误信息进行分类、
提取关键信息，并给出初步修复策略建议。

注：本文件 docstring 曾以 v0.2.0 标注，那是该模块最近一次功能变更的小版本；
包版本为 1.15.0，历史小版本演进见 CHANGELOG.md。

用法:
  python error_analyzer.py analyze --message "<error msg>" [--tool <tool>] [--output json|text]
  python error_analyzer.py classify --message "<error msg>"
"""
import json
import os
import re

from common import (data_dir, atomic_write_json, force_utf8_output, main_guard,
                    clean_package_name, backup_file, bare_invocation, JsonArgumentParser,
                    note_read_failure,   # 读侧静默的唯一记入点（v1.7.7 T1 同类扩散）
                    read_failure_flags,  # 读侧静默的唯一出口（干净时一个键都不出）
                    FILE_TEXT_ENCODING,  # 读文本的单一编码出口（v1.7.9，带 BOM 的叠加层）
                    extract_file_path)   # 本地路径提取的唯一判据（v1.7.8 F1，与 hotspots 同源）


# 常见错误模式与修复策略（内置基础规则，知识库补充更具体的方案）
ERROR_PATTERNS = [
    {
        "regex": r"(?i)(permission denied|access denied|EPERM|EACCES|PermissionError|权限不足|没有权限|拒绝访问)",
        "category": "permission",
        "priority": 1,
        "strategy": "检查文件/目录权限；尝试以管理员身份运行；修改目标路径为用户可写目录；确认文件未被其他进程占用。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(file not found|no such file|ENOENT|FileNotFoundError|找不到文件|系统找不到指定的文件)",
        "category": "missing_file",
        "priority": 1,
        "strategy": "确认文件路径是否正确（注意相对路径基准）；检查文件是否存在；必要时先创建目录或下载依赖文件。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(command not found|不是内部或外部命令|'[^']+' 不是|is not recognized)",
        "category": "missing_command",
        "priority": 1,
        "strategy": "确认命令是否已安装并在 PATH 中；使用完整路径；检查拼写；必要时安装缺失工具。",
        "auto_fixable": False,
    },
    {
        "regex": r"(?i)(ModuleNotFoundError|ImportError|No module named|找不到模块)",
        "category": "missing_module",
        "priority": 1,
        "strategy": "安装缺失的 Python 包（pip install <module>）；检查虚拟环境是否激活；确认包名拼写。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(SyntaxError|IndentationError|语法错误|invalid syntax)",
        "category": "syntax",
        "priority": 1,
        "strategy": "检查报错行及附近的语法：括号匹配、引号闭合、缩进一致性、冒号遗漏、逗号缺失。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(TypeError|KeyError|IndexError|ValueError|AttributeError|NameError)",
        "category": "runtime",
        "priority": 5,
        "strategy": "检查变量类型与预期是否一致；确认字典键/列表索引存在；对象是否拥有被调用的属性；变量是否已定义。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(timeout|timed out|ETIMEDOUT|连接超时|请求超时)",
        "category": "timeout",
        "priority": 2,
        "strategy": "增加超时时间；检查网络连接；确认目标服务是否可用；考虑重试机制（指数退避）。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(connection refused|ConnectionResetError|连接被重置|无法连接)",
        "category": "connection",
        "priority": 2,
        "strategy": "确认目标服务/端口是否启动；检查防火墙；验证 URL/地址；网络是否可达。",
        "auto_fixable": False,
    },
    {
        "regex": r"(?i)(JSONDecodeError|json\.decoder|Expecting value|无效的 JSON)",
        "category": "json_parse",
        "priority": 1,
        "strategy": "检查 JSON 格式：引号是否配对、逗号是否正确、是否有尾随逗号；确认输入不是空或 HTML 错误页。",
        "auto_fixable": True,
    },
    {
        # v1.7.0：原正则含裸 (?i)gbk|utf-8，任何提到 "utf-8" 的消息（例如 JSON 解析报错里
        # 常带的 "Ensure encoding='utf-8'"）都会被误判为编码问题。改为要求 codec 上下文。
        "regex": r"(?i)(Unicode(?:En|De)codeError|codec can't (?:encode|decode)|illegal multibyte|编码错误|编解码失败)",
        "category": "encoding",
        "priority": 1,
        "strategy": "显式指定 encoding='utf-8'；设置环境变量 PYTHONIOENCODING=utf-8；避免在 Windows 控制台输出非 ASCII 字符。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(disk full|No space left|磁盘已满|存储空间不足)",
        "category": "disk_full",
        "priority": 1,
        "strategy": "清理临时文件和缓存；删除不必要的大文件；确认目标磁盘有足够空间。",
        "auto_fixable": False,
    },
    {
        "regex": r"(?i)(exit code [1-9]|exited with code|返回非零|非零退出码)",
        "category": "nonzero_exit",
        "priority": 4,
        "strategy": "查看命令的完整 stderr 输出；确认参数正确性；检查依赖和环境变量；逐步调试。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(RecursionError|递归深度|maximum recursion depth)",
        "category": "runtime",
        "priority": 3,
        "strategy": "检查递归终止条件是否正确；增加 sys.setrecursionlimit；考虑改用迭代实现。",
        "auto_fixable": True,
    },
    {
        # E5（v1.8.5 第二十六轮探针实锤）：`Killed` 要**分流**，不能一律当内存不足。
        # 裸 `Killed`（`bash: line 1: 12345 Killed ./heavy.out`）是内核 OOM killer 的
        # 现场签名，判内存类是正解（这条反向锁实测保留）；但明文写了**施动者**的
        # `process killed by user` / `Killed by admin after 30s` 说的是人为终止，
        # 回一句「检查内存泄漏、改用生成器」是答非所问。
        # 于是：`Killed` 后紧跟 by/on + 施动者时不算内存（`by oom`/`by kernel`/
        # `by system` 例外——那三种写法本身就点明了内存压力），其余形态照旧命中。
        "regex": r"(?i)(MemoryError|内存不足|out of memory"
                 r"|Killed(?![ \t]+(?:by|on)[ \t]+(?!(?:oom|kernel|system)\b)\S+))",
        "category": "runtime",
        "priority": 3,
        "strategy": "检查是否有内存泄漏（大列表/字典未释放）；使用生成器替代列表；分批处理大数据。",
        "auto_fixable": False,
    },
    {
        "regex": r"(?i)(ZeroDivisionError|除零|division by zero)",
        "category": "runtime",
        "priority": 3,
        "strategy": "检查除数是否可能为0，添加零值判断或默认值。",
        "auto_fixable": True,
    },
    {
        "regex": r"(?i)(FileExistsError|文件已存在|already exists)",
        "category": "file_exists",
        "priority": 1,
        "strategy": "检查文件是否已存在；使用 exist_ok=True 或先删除再创建；确认是否需要覆盖。",
        "auto_fixable": True,
    },
]


# --- 自定义规则叠加层（v1.6.0）------------------------------------------------
# 为什么需要：`guardrails` 能产出预防规则**草稿**，但此前只能人工去改本文件的源码才能生效。
# 现提供「数据目录叠加层」：采纳的规则写进 `<数据目录>/error_patterns.custom.json`，
# 本模块在**调用时**把它并进判据。
#
# ⚠️ 为什么在**调用时**并、而不是在 import 时并：
#    在 import 时并会让规则在「首次 import 那一刻」固化——之后新增规则或切换
#    AER_DATA_DIR 都不再生效。这正是 15c 断言所守的「import 时固化」陷阱。
#
# ⚠️ 为什么写数据目录而不是改本文件源码：
#    技能代码应当是不可变的；自我改写源码风险高（并发写坏、升级时被覆盖）。
#    叠加层是显式的、可审计的、可单独删除的数据。
CUSTOM_PATTERNS_FILE = "error_patterns.custom.json"


def custom_patterns_path():
    """自定义规则文件路径（每次现算，跟随当前 AER_DATA_DIR——不在 import 时固化）。"""
    return os.path.join(data_dir(), CUSTOM_PATTERNS_FILE)


def load_custom_patterns_raw():
    """叠加层文件的**原始列表**——写回专用的单一出口（v1.6.3）。

    guardrails --accept/--revoke 的读-改-写必须以原始列表为底：
    load_custom_patterns 是「判据视图」，会过滤缺字段/坏正则的规则——若拿它当写回
    基线，一次采纳就会把视图外的存量规则**静默抹掉**（规则丢失，探针外的代码走查实锤）。
    缺失 / 损坏 / 非列表 → 返回空列表（写方据此重建）。
    后两类**必须点名**（v1.7.7 第十六轮同类扩散，探针 `_p16probe` X5 实锤）：叠加层
    被同名目录占住或写成半个 JSON 时，旧实现静默当它是空的，于是 `classify_error`
    照样只报内置规则、`guardrails --accept` 一次写回把用户已采纳的判据整体覆盖掉，
    而账面一句「没有自定义规则」。与读侧同一纪律：读不出来不许等于「确实没有」。
    """
    path = custom_patterns_path()
    try:
        # v1.7.9（移植轮探针 P3r 实锤，主张 B1）：编码走单一出口
        # common.FILE_TEXT_ENCODING（utf-8-sig）而不是裸 "utf-8"。用户手改的叠加层
        # 只要用记事本「UTF-8(带 BOM)」或 PowerShell 5.1 的 `Out-File -Encoding utf8`
        # 存过，文件头就带 3 字节 BOM：裸 utf-8 把 BOM 留在 `{`/`[` 前面，
        # `json.load` 当场失败 → 判据视图当它是空 → classify 报 primary=unknown，
        # 而紧接着的一次 `guardrails --accept` 会按「原本没有规则」写回，
        # 用户已采纳的判据只留下一份 `.corrupt` 现场（实测 custom_count 2 → 1）。
        # 「读不出来」被伪装成「确实没有」正是本函数 docstring 立誓要拦的那件事。
        # 与断言 220（知识库带 BOM 必须逐条读出）同一口径，见 v1.7.9 版本说明。
        with open(path, "r", encoding=FILE_TEXT_ENCODING) as f:
            data = json.load(f)
    except FileNotFoundError:
        return []      # 诚实的零：叠加层还没建起来，首次使用前本就没有自定义规则
    except (OSError, ValueError) as _exc:
        note_read_failure(path, _exc)
        return []
    if not isinstance(data, list):
        note_read_failure(path, "顶层不是列表（不是叠加层文件格式）")
        return []
    return data


def _norm_custom_pattern(p):
    """判据视图里规则的字段归一化（v1.6.3，单一出口）。

    下游 cmd_analyze / _build_suggestion / auto_fix 都在用 `pattern["auto_fixable"]`、
    `pattern["strategy"]`、`p.get("priority", 9)` 直接取值/排序——一条缺 strategy
    或 priority 写成 "1" 的脏规则，曾让 analyze 在**取值处** KeyError / 在 sort 处
    TypeError（探针 C04/C05 实锤）。归一化只发生在判据视图（不改磁盘原文，
    写回基线仍走 load_custom_patterns_raw），把「脏数据不得崩」钉在装载点：
      · priority：非 int（含 bool/str）尽力 int() 转换，转不动回落 9（最不具体）；
      · strategy：缺失/空白/非串 → 明确标注「未提供、需人工排查」的占位文案；
      · auto_fixable：缺省 False；只有真 True 才算可自动修复（脏值不伪造能力）。
    """
    q = dict(p)
    pr = q.get("priority", 9)
    if isinstance(pr, bool) or not isinstance(pr, int):
        try:
            pr = int(pr)
        except (TypeError, ValueError):
            pr = 9
    q["priority"] = pr
    st = q.get("strategy")
    if not isinstance(st, str) or not st.strip():
        q["strategy"] = "该自定义规则未提供修复策略，需人工排查（可按 source 字段追溯规则来源）。"
    q["auto_fixable"] = q.get("auto_fixable") is True
    return q


def load_custom_patterns():
    """读取叠加层规则。缺失 / 损坏 / 结构不对 / 正则编译不过 → 跳过（脏数据不得崩）。

    v1.8.5（第二十六轮 S7 实锤，「跳过 ≠ 静默」）：旧实现有四处裸 `continue`——
    缺 regex/category、regex 非串、category 非串、编译不过，一条都不点名。
    而同一个文件的读文件分支（`load_custom_patterns_raw` :200-205）从 v1.7.7 起
    必须走 `note_read_failure` 点名。**同一份数据、同一个「用不了」，一处喊、一处不喊**
    = 纪律自相矛盾，且恰好把「未能读取 ≠ 确实没有」这条承诺留了个破口：
    实测叠加层里 3 条规则被跳过，`analyze` 回 `primary=unknown`、custom 计数 0，
    用户读到的是「我采纳的规则没匹配上」，而不是「你采纳的 3 条规则我一条都用不了」。
    现在把逐条原因攒成**一次**点名（`note_read_failure` 按文件去重，所以必须带全清单），
    经 stderr + `read_failure_flags()` 进载荷；干净叠加层仍然一个键都不出。
    """
    out = []
    skipped = []
    for i, p in enumerate(load_custom_patterns_raw()):
        if not isinstance(p, dict):
            skipped.append("第 %d 条：不是对象（%s）" % (i + 1, type(p).__name__))
            continue
        if not p.get("regex") or not p.get("category"):
            skipped.append("第 %d 条：缺 regex 或 category" % (i + 1))
            continue
        if not isinstance(p["regex"], str):
            # v1.6.2：regex 给了 int/list 等非字符串时 re.compile 抛的是 TypeError（不是
            # re.error），旧兜底接不住——脏规则同样在装载点跳过。
            skipped.append("第 %d 条：regex 不是字符串（%s）" % (i + 1, type(p["regex"]).__name__))
            continue
        # v1.6.3：category 非字符串（如列表）会让下游 IMPROVEMENT_MAP.get(cat)
        # 在查询侧抛 unhashable——同样在装载点跳过：它是规则的身份，转 str 无意义。
        if not isinstance(p["category"], str):
            skipped.append("第 %d 条：category 不是字符串（%s）" % (i + 1, type(p["category"]).__name__))
            continue
        try:
            re.compile(p["regex"])
        except (re.error, TypeError) as _exc:
            skipped.append("第 %d 条：正则编译不过（%s）" % (i + 1, type(_exc).__name__))
            continue  # 编译不过＝脏规则：在装载点跳过，绝不让 classify_error 抛 re.error
        out.append(_norm_custom_pattern(p))
    if skipped:
        note_read_failure(custom_patterns_path(),
                          "叠加层 %d 条规则被跳过、不参与本次判据：%s"
                          % (len(skipped), "；".join(skipped)))
    return out


def all_patterns():
    """内置规则 + 自定义叠加层（**调用时现取**，理由见上方 ⚠️）。

    刻意读模块全局 `ERROR_PATTERNS` 而非缓存副本：自检断言（20k）会临时反转该列表
    来验证「分类结果与书写顺序无关」，缓存副本会让那条断言变成空转。
    """
    return list(ERROR_PATTERNS) + load_custom_patterns()


def save_custom_patterns(patterns):
    """原子写入叠加层（供 `guardrails --accept` 调用）。"""
    atomic_write_json(custom_patterns_path(), patterns)


def backup_custom_patterns(tag=None):
    """覆盖叠加层前把既有内容改名留证（v1.6.5），返回备份路径；无既存文件返回 ""。

    为什么要有：--accept / --revoke 都是「读原始列表 → 改 → 整体写回」。中间那步
    一旦坏在半路（磁盘满、进程被杀），或原始文件本就是解析不了的脏数据
    （load_custom_patterns_raw 会当空列表处理，于是下一次写回直接把它盖掉），
    用户已采纳的判据就再也找不回来了。写保守的纪律要求：整体覆盖之前必须先留证。

    备份名分两种，因为两种「上一次」的意义不同：
      · 既存文件读不出合法列表（GBK 编码、半个 JSON）→ `.corrupt`，
        与 backup_corrupt 同一命名口径——它是现场证据，不是可回滚的 good 版本；
      · 读得出 → `.replaced`，是一份随时可 rename 回来的完整旧集合。
    """
    path = custom_patterns_path()
    if not os.path.exists(path):
        return ""
    if tag is None:
        try:
            # v1.7.9（移植轮探针 P3r 的第二个落点）：判定「能不能读」用的解码必须与
            # load_custom_patterns_raw **同一份**（FILE_TEXT_ENCODING），否则两份判据
            # 会在这里分叉——写侧读得动带 BOM 的叠加层，备份命名却把它判成 corrupt，
            # 于是一份「随时可 rename 回来的完整旧集合」被贴上现场证据的标签。
            with open(path, "rb") as f:
                doc = json.loads(f.read().decode(FILE_TEXT_ENCODING, errors="strict"))
            tag = "replaced" if isinstance(doc, list) else "corrupt"
        except (OSError, ValueError):
            tag = "corrupt"
    return backup_file(path, tag)


def classify_error(message):
    """对错误信息进行分类，返回按『特异度』降序排列的模式列表。

    v1.7.0：此前直接按 ERROR_PATTERNS 的书写顺序返回，primary=matches[0] 实际由
    「该条规则恰好写在第几行」决定，属隐性顺序依赖——调整列表顺序就会静默改变分类结果。

    v1.0.0（M-2）：排序主键改为每条规则显式的 `priority`（小者优先），
    正则长度退为次级键。**此前只以长度代理特异度，这是不可靠的代理**：
    `ValueError: No module named 'x'` 会同时命中「宽泛的 runtime」与「具体的
    missing_module」，而 runtime 那条正则恰好更长，具体类别反而被压掉 ——
    下游 auto_fix 因此走不到「装包」分支，表现为「建议不相关」。
    长度只反映**写法长短**，不反映**语义特异度**，故特异度必须由人显式声明：
    具体信号为 1，次具体（timeout / connection）为 2，特定 runtime 子类为 3，
    nonzero_exit 为 4，宽泛的 runtime 兜底为 5。

    v1.6.0：判据来源由 `ERROR_PATTERNS` 改为 `all_patterns()`（内置 + 自定义叠加层）。
    """
    matches = [p for p in all_patterns() if re.search(p["regex"], message)]
    matches.sort(key=lambda p: (p.get("priority", 9), -len(p["regex"])))
    return matches


# 错误码提取的两条判据（v1.8.5 第二十六轮 E3 探针实锤：拆成两条，各自决定大小写政策）。
# 上一版是**一条**正则 `(E(?!rror\b)[A-Z]{2,})|(?:error|exit code)\s*(\d+)` 配
# `re.IGNORECASE`。一个 IGNORECASE 同时管着两种语言学假设完全不同的分支，于是互相遮蔽：
#   • 大写缩写分支本意是抓 `EPERM` / `EACCES` 这类**全大写错误常量**；带上 IGNORECASE
#     后它连小写英文词一起咬——`exited`、`exit` 都是 `E` + `[A-Za-z]{2,}`；
#   • `re.search` 取**最左**匹配，而英文里 "exited with code 1" 的 `exited` 恰好排在
#     数字之前，于是数字分支永远轮不上。实测 `error_code='exited'`、`'exit'`
#     ——退出码**系统性丢失**，写进 key_info 与反思文本的是一个英文单词。
# 现在：缩写分支不忽略大小写（它要的就是大写），数字分支照旧忽略（`Error 500` 也要吃），
# 两边各搜一次、按**起始位置最左者**取胜（保持原实现的「最左优先」直觉，不改语义只修遮蔽）。
# 平局时取缩写：`E13` 这种既像大写缩写又能被数字分支读到的形态，错误常量比数字更有身份。
_ERR_CODE_ABBR = re.compile(r"\b(E(?!rror\b)[A-Z]{2,})\b")
# `exited with code 1` / `returned code 7` 是本仓 nonzero_exit 规则明写的形态，
# 提取侧必须同样认它们——否则「分类说是非零退出、key_info 里却没有码」又是一处两个口径。
# v1.8.5（第二十六轮步骤 4 探针实锤，E3 同类扩散）：中文支**不带 `\b`**。
# 上一版写成 `\b错误码|\b退出码`，而 `\b` 要求边界一侧是非词字符——
# `命令退出码: 7` 里「退」前面是「令」，两侧都是 \w，边界不成立，于是中文错误码
# 只要前面跟着任何一个汉字就整条不认（实测 extract_key_info("命令退出码: 7") 里没有
# error_code 键，而 "退出码: 7" 有）。中文没有英文式的词边界，硬造边界只会漏判——
# 这与本文件 E4 对「知识过时」关键词确立的不对称原则同源：英文讲词边界、中文讲子串。
# 漏判的代价不是「少一个键」：key_info 缺 error_code 会让 nonzero_exit 类记录的
# 关键信息为空，反思与复盘都拿不到「到底是几号退出码」。
_ERR_CODE_NUM = re.compile(
    r"(?i)(?:\berror\b|\bexit\s*(?:code|status)\b|\bexited\s+with\s+code\b"
    r"|\breturn(?:ed)?\s+(?:code|status)\b|错误码|退出码)\s*[:=]?\s*(\d{1,5})")


def extract_key_info(message):
    """从错误信息中提取关键信息。"""
    info = {}
    # v1.7.8（第十七轮 F1，探针 `_p17probe` P1a 双向实锤）：这里曾自带一份
    # `([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)` 朴素正则，与 error_logger 的加固版
    # 是「同一语义两处实现」——同一句 URL 报错在这里被截成 `s://cdn…/install.py`
    # 这样的**假路径**写进 key_info（还会被 auto_fix 当成缺失文件的父目录），
    # 同一句带空格的真实路径又整个漏掉。判据本体在 common.extract_file_path，两家共用。
    _fp = extract_file_path(message)
    if _fp:
        info["file"] = _fp
    line_match = re.search(r"line\s+(\d+)|第\s*(\d+)\s*行|行\s*(\d+)", message, re.IGNORECASE)
    if line_match:
        # 防御：匹配成功但所有捕获组均为 falsy 时（如含可选空组），
        # 裸 next(gen) 会抛 StopIteration；用带默认值的写法安全降级。
        line_val = next((g for g in line_match.groups() if g), None)
        if line_val:
            info["line"] = line_val
    mod_match = re.search(r"No module named ['\"]([^'\"]+)['\"]|ModuleNotFoundError: No module named ['\"]([^'\"]+)['\"]", message)
    if mod_match:
        mod_val = next((g for g in mod_match.groups() if g), None)
        if mod_val:
            info["missing_module"] = mod_val
    _abbr = _ERR_CODE_ABBR.search(message)
    _num = _ERR_CODE_NUM.search(message)
    # 最左者取胜；平局取缩写（理由见上面两条常量的注释）。
    code_match = _abbr if _abbr and (_num is None or _abbr.start() <= _num.start()) else _num
    if code_match:
        _code_val = next((g for g in code_match.groups() if g), None)
        # 取不到就**不写这个键**。旧实现无条件赋 None，于是 key_info 里出现
        # `error_code: None`——「键存在」与「提取到错误码」变成两回事，
        # 下游若用 `"error_code" in key_info` 判断存在性会得到错误的 True。
        if _code_val:
            info["error_code"] = _code_val
    return info


# 「知识过时」关键词（v1.8.5 第二十六轮 E4 探针实锤：英文必须独立成词）。
# 上一版是 `any(k in msg_lower for k in [...])` ——**裸子串**判定，于是这些词一旦长在
# 一个**名字**里就劫持归因：`/var/log/removed.txt`（permission 类）被判「知识过时」，
# `No module named 'obsolete_api'`（缺依赖）也判过时。实测三条不同类别的记录
# 全落进同一个 outdated_knowledge，而它本意是「用了被废弃的 API」这种**语义**判断。
# 英文侧改成词边界判定：关键词两侧不得是 单词字符/路径分隔符/点/连字符/下划线
# （`_` 属于 `\w` 已覆盖），这样 `is deprecated,` `@deprecated` `removed in 2.0`
# 照旧命中，`deprecated-cache.internal`、`obsolete_api`、`removed.txt` 不再命中。
# 中文侧**保持子串**：中文没有词边界，`已废弃`/`不再支持` 本身也不是路径或标识符的
# 常见成分，硬造边界只会漏判——这是有意的不对称，不是漏改。
_OUTDATED_EN = ("deprecated", "deprecation", "removed", "obsolete", "no longer")
_OUTDATED_EN_RE = re.compile(r"(?i)(?<![\w./\\-])(?:%s)(?![\w./\\-])"
                             % "|".join(_OUTDATED_EN))
_OUTDATED_ZH = ("已废弃", "不再支持")


def is_outdated_knowledge_text(message):
    """「这条报错是在说知识过时吗」的唯一判据出口（供归因与自检共用）。"""
    return bool(_OUTDATED_EN_RE.search(message)) or any(k in message for k in _OUTDATED_ZH)


def infer_root_cause(category, key_info, message):
    """根据错误类别和信息推断根因分类。"""
    msg_lower = message.lower()
    # 知识过时：错误信息中包含废弃/不再支持等关键词（判据见上面那份出口）
    if is_outdated_knowledge_text(message):
        return "outdated_knowledge"
    # 环境类
    if category in ("permission", "disk_full", "connection", "timeout", "missing_command"):
        return "environment"
    # 缺失依赖：可能是知识缺口（不知道需要装）或环境问题
    if category == "missing_module":
        return "knowledge_gap"
    # 语法/编码/JSON解析：通常是粗心
    if category in ("syntax", "encoding", "json_parse"):
        return "carelessness"
    # 运行时错误：区分简单拼写 vs 复杂逻辑
    if category == "runtime":
        if any(k in msg_lower for k in ["nameerror", "attributeerror", "keyerror"]):
            return "carelessness"
        return "knowledge_gap"
    # 文件已存在：通常是流程缺陷（未检查就创建）
    if category == "file_exists":
        return "process_flaw"
    # 文件缺失：可能是粗心（路径错）或流程缺陷（忘了创建）
    if category == "missing_file":
        if "no such file" in msg_lower or "找不到" in message or "filenotfound" in msg_lower:
            return "carelessness"
        return "process_flaw"
    # 非零退出：需要上下文，默认流程缺陷
    if category == "nonzero_exit":
        return "process_flaw"
    return "unclassified"


def generate_reflection(category, root_cause, key_info):
    """生成反思提示，引导深层思考为什么会犯错。"""
    templates = {
        "knowledge_gap": "对该领域知识不足，需要补充学习：{topic}。下次遇到类似问题应先查证再动手。",
        "process_flaw": "执行流程存在漏洞：遗漏了{step}步骤。应建立检查清单，确保每步完成后再进入下一步。",
        "carelessness": "粗心导致的低级错误：{detail}。应在执行前复核参数、路径和拼写，交付前走自检清单。",
        "environment": "环境依赖问题：{detail}。应在任务开始前确认环境状态，或在方案中包含环境检查步骤。",
        "outdated_knowledge": "使用了过时的知识：{detail}。应定期更新知识，优先查阅最新官方文档。",
        "user_feedback": "用户反馈指出了问题：{detail}。应认真理解用户意图，在交付前确认是否符合预期。",
    }
    template = templates.get(root_cause, "需要进一步分析错误根因，避免重复发生。")
    detail = key_info.get("missing_module") or key_info.get("file") or key_info.get("error_code") or category
    return template.format(topic=detail, step=detail, detail=detail)


def cmd_analyze(args):
    message = args.message
    patterns = classify_error(message)
    key_info = extract_key_info(message)

    if patterns:
        primary = patterns[0]
        category = primary["category"]
        auto_fixable = primary["auto_fixable"]
        root_cause = infer_root_cause(primary["category"], key_info, message)
        reflection = generate_reflection(primary["category"], root_cause, key_info)
        strategy = primary["strategy"]
        all_matches = [p["category"] for p in patterns]
        suggestion = _build_suggestion(primary, key_info, args.tool)
    else:
        # 未匹配到已知模式时，仍检查是否为知识过时
        category = "unknown"
        auto_fixable = False
        all_matches = []
        fallback_root = infer_root_cause("unknown", key_info, message)
        if fallback_root == "outdated_knowledge":
            root_cause = "outdated_knowledge"
            reflection = generate_reflection("unknown", root_cause, key_info)
            strategy = "检测到可能使用了过时的知识或API。建议查阅最新官方文档，确认当前推荐的做法。"
            suggestion = "优先查阅最新官方文档，确认该API/方法是否已废弃，替换为当前推荐方案。"
        else:
            root_cause = "unclassified"
            reflection = "未匹配到已知错误模式，需要人工分析根因。建议记录完整上下文以便后续归类。"
            strategy = "未匹配到已知错误模式。建议：1) 仔细阅读完整错误信息；2) 搜索关键错误词；3) 逐步缩小复现范围；4) 记录该错误以便后续积累经验。"
            suggestion = "通用排查：检查输入参数、环境依赖、路径配置，并将此错误记录到知识库以便后续参考。"

    result = {
        "ok": True,
        "category": category,
        "auto_fixable": auto_fixable,
        "root_cause": root_cause,
        "reflection": reflection,
        "strategy": strategy,
        "all_matches": all_matches,
        "key_info": key_info,
        "suggestion": suggestion,
    }

    if args.output == "text":
        print(f"错误类别: {result['category']}")
        print(f"根因分类: {result['root_cause']}")
        print(f"可自动修复: {'是' if result['auto_fixable'] else '否'}")
        print(f"关键信息: {json.dumps(key_info, ensure_ascii=False)}")
        print(f"修复策略: {result['strategy']}")
        print(f"建议: {result['suggestion']}")
        print(f"反思提示: {result['reflection']}")
    else:
        result.update(read_failure_flags())
        print(json.dumps(result, ensure_ascii=False, indent=2))


def _build_suggestion(pattern, key_info, tool):
    """根据错误类别和关键信息生成具体建议。"""
    cat = pattern["category"]
    if cat == "missing_module" and "missing_module" in key_info:
        # v1.6.4 移植上游 v1.7.3（探针 P2 实锤）：missing_module 取自报错原文的
        # 引号内容，可以是 `-i https://evil/simple x` 这类参数形态——过去直接
        # 拼进「尝试运行: pip install …」，人会照抄执行，等于把建议文本变成
        # 注入载体。现在与 auto_fix 走**同一道**包名白名单闸门；
        # 非法时连命令形态都不给出，也不回显脏包名（避免二次复制粘贴）。
        # v1.6.5：改用 clean_package_name——建议文本里拼的是闸门**验过并规范化后**的那个串，
        # 不再是 key_info 的原始值（「校验对象 ≠ 使用对象」缺陷类）。
        ok_pkg, pkg, _why = clean_package_name(key_info["missing_module"])
        if ok_pkg:
            return f"尝试运行: pip install {pkg}，然后重试。"
        return ("报错中提取到的\"包名\"不是合法的包名形态（疑似含参数/URL 的脏数据），"
                "此处不生成可复制的安装命令；请人工核对报错原文，确认实际缺失的依赖后再安装。")
    if cat == "missing_file" and "file" in key_info:
        return f"确认文件 {key_info['file']} 是否存在，路径是否相对于正确的工作目录。"
    if cat == "permission":
        return "尝试更换输出目录到用户主目录下，或以管理员权限重新运行。"
    if cat == "encoding":
        return "在文件操作中显式指定 encoding='utf-8'，或设置环境变量 PYTHONIOENCODING=utf-8。"
    if cat == "timeout":
        return "增加超时参数，或添加重试逻辑（最多3次，指数退避）。"
    return pattern["strategy"]


def cmd_classify(args):
    patterns = classify_error(args.message)
    if patterns:
        # 去重但保序：同一类别被多条规则命中是常态（内置规则与采纳的自定义叠加层
        # 口径一致时尤其如此）。重复项没有信息量，却让下游「按类别计数」拿到虚高数字。
        # primary 仍取特异度排序后的第一条，不受去重影响。
        cats = list(dict.fromkeys(p["category"] for p in patterns))
        print(json.dumps({
            "ok": True,
            **read_failure_flags(),
            "categories": cats,
            "primary": patterns[0]["category"],
        }, ensure_ascii=False))
    else:
        print(json.dumps({"ok": True, "categories": [], "primary": "unknown",
                           **read_failure_flags()}, ensure_ascii=False))


def main():
    force_utf8_output()
    parser = JsonArgumentParser(description="错误分析器")
    # v1.6.5（探针 P-A10）：`required=True` 时裸调用由 argparse 把用法打到 **stderr** 并 rc 2，
    # stdout 是空的——调用方按「stdout 恒为一个带 ok 字段的 JSON」写解析，空 stdout 同样 parse 失败。
    # 五个 CLI 因此统一走 common.bare_invocation 这一个出口（子命令清单取自 subparsers.choices，
    # 不再另立一份容易漂移的列表）。
    sub = parser.add_subparsers(dest="command")

    p_analyze = sub.add_parser("analyze", help="分析错误并给出修复建议")
    p_analyze.add_argument("--message", required=True, help="错误信息")
    p_analyze.add_argument("--tool", default="", help="涉及的工具")
    p_analyze.add_argument("--output", choices=["json", "text"], default="json")

    p_classify = sub.add_parser("classify", help="仅分类错误")
    p_classify.add_argument("--message", required=True, help="错误信息")

    args = parser.parse_args()
    if args.command == "analyze":
        cmd_analyze(args)
    elif args.command == "classify":
        cmd_classify(args)
    else:
        bare_invocation("error_analyzer.py", sub)


if __name__ == "__main__":
    main_guard(main, "error_analyzer.py")
