#!/usr/bin/env python3
"""
错误分析器（auto-error-recovery 1.11.3 · error_analyzer 模块）- 对错误信息进行分类、
提取关键信息，并给出初步修复策略建议。

注：本文件 docstring 曾以 v0.2.0 标注，那是该模块最近一次功能变更的小版本；
包版本以本文件首行的 `auto-error-recovery <版本>` 标注为准，历史小版本演进见 CHANGELOG.md。

用法:
  python error_analyzer.py analyze --message "<error msg>" [--tool <tool>] [--output json|text]
  python error_analyzer.py classify --message "<error msg>"
"""
import json
import os
import re
import sys

from common import (data_dir, atomic_write_json, safe_package_name,
                    JsonArgumentParser,   # 用法错误也守 JSON 契约（v1.9.4）
                    extract_file_path,    # 路径提取单一出口（v1.9.4）
                    FILE_TEXT_ENCODING)   # 读文本一律走该口径（utf-8-sig，能剥 BOM）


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
        # v1.10.7 修复（功能性缺陷 · 误导性建议）：旧正则在 IGNORECASE 下把**裸 `Killed`**
        # 当作内存不足，于是：实测 "container killed by user" / "build job killed" 都被判成
        # 内存不足（category=runtime），策略建议「检查内存泄漏、分批处理大数据」——**完全误导**。
        # 且本规则 priority=3（数值越小越优先）压过 nonzero_exit 的 4，
        # "Command exited with code 137 (killed by user)" 的退出码信息被一并遮蔽。
        # 修法：裸 Killed 改为**要求同句出现内存/OOM 语境**（前瞻），使
        #   "killed by OOM"  → runtime（内存不足，判对）
        #   "killed by user"  → 不命中本规则 → 落 nonzero_exit（判对）
        # priority 不动：收紧正则后，两种场景本就分得开，无需再动排序权重。
        "regex": r"(?i)(MemoryError|内存不足|out of memory|\bKilled\b(?=[^\n]*(?:oom|memory)))",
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


def load_custom_patterns():
    """读取叠加层规则。缺失 / 损坏 / 结构不对 / 正则编译不过 → 跳过（脏数据不得崩）。"""
    # v1.10.6 修复（P1 · 静默丢数据）：旧写法 `open(path, "r", encoding="utf-8")` 有两处问题：
    #   ① **BOM**：与本项目第 164 行自己立的 common.FILE_TEXT_ENCODING("utf-8-sig") 口径相悖，
    #      带 BOM 的文件首字符变成 U+FEFF，json.load 直接失败；
    #   ② **非 UTF-8**（中文 Windows 上用记事本/Excel 另存为 GBK 是家常便饭）：
    #      UnicodeDecodeError 是 ValueError 子类，被下面 `except (OSError, ValueError)`
    #      接住后 `return []` —— 用户精心添加的规则**全部消失且零提示**，
    #      analyze 照常返回 {"ok":true,...}，使用者只会看到「我配的规则怎么不生效」。
    #      同一缺陷类在本项目的 knowledge_base._decode_import_bytes 已处理得很完整
    #      （FILE_TEXT_ENCODING + errors="replace" + lossy_import_note 点名），
    #      此处是漏网，且比导入路径更危险（导入失败至少会点名，这里是纯静默）。
    # 改为二进制读 + 与 _decode_import_bytes 同款的容错解码，并在失败时**点名**。
    try:
        with open(custom_patterns_path(), "rb") as f:
            _raw = f.read()
    except OSError:
        return []
    try:
        _text = _raw.decode(FILE_TEXT_ENCODING, errors="replace")
    except Exception:
        return []
    # v1.10.6：**点名有损解码**（沿用本项目「能写的照写、写不了的必须点名」纪律）。
    # 只做容错解码是不够的：GBK/GB18030 文件（记事本另存为默认编码，中文 Windows 家常便饭）
    # 的字节对 UTF-8 而言是非法序列 → 全部落成 U+FFFD → JSON 结构仍合法、**能解析成功**，
    # 于是规则被「加载」了，但每条正则都成了乱码，**永远不会匹配**。
    # 从使用者视角这仍是静默失效（「我配的规则怎么不生效」）——所以必须在解码处就点名，
    # 而不是只在 json 解析失败时说话（那只是本条的一半）。
    _lossy_n = _text.count("�")
    if _lossy_n:
        sys.stderr.write("[analyze] 自定义规则文件含 %d 个无法按 UTF-8 解码的字符，"
                         "已容错替换；**内容可能已变形，规则可能不匹配**。"
                         "请把文件另存为 UTF-8（带 BOM 亦可）：%s\n"
                         % (_lossy_n, custom_patterns_path()))
    try:
        data = json.loads(_text)
    except ValueError:
        # 解码后仍不是合法 JSON（真损坏）：**点名**后返回空，不静默。
        # 本模块此前对 sys.stderr 的使用次数为 0，正是「规则不生效却零提示」的成因。
        sys.stderr.write("[analyze] 自定义规则文件无法解析为 JSON，规则未加载：%s\n"
                         % custom_patterns_path())
        return []
    if not isinstance(data, list):
        return []
    out = []
    _skipped = 0
    for p in data:
        if not isinstance(p, dict) or not p.get("regex") or not p.get("category"):
            continue
        # v1.10.6 修复（P1 · TypeError 裸栈）：`not p.get("regex")` 只挡 falsy，
        # 挡不住**truthy 的非字符串**——`{"regex": 123}` 会让 `re.compile(123)` 抛
        # TypeError: first argument must be string or compiled pattern，
        # 而 except 只接 re.error → TypeError 穿透 load_custom_patterns → classify_error
        # → rc=1 + stdout 0 字节，JSON 契约破裂。
        # 与下一行 priority 的 isinstance 校验对齐（同一函数内原本两套标准）。
        if not isinstance(p.get("regex"), str):
            _skipped += 1
            continue
        try:
            re.compile(p["regex"])
        except re.error:
            _skipped += 1
            continue  # 编译不过的规则直接跳过，不让它拖垮整条分类路径
        # 补齐下游必需的键（v1.7.3 修复）。
        # 缺陷背景：本函数原只校验 regex + category 就放行，但下游按**内置规则的完整
        # schema** 取键——`cmd_analyze` 取 `auto_fixable` / `strategy`，`auto_fix` 同理，
        # `classify_error` 的排序取 `priority`。于是用户按文档手写一条只含 regex+category
        # 的规则（文档也只要求这两个键），一旦命中即 KeyError 崩栈（实测
        # `KeyError: 'auto_fixable'`）。
        # 取值与内置规则形态对齐：
        #   strategy     —— 缺省给一句可读说明（下游会直接展示给用户）
        #   auto_fixable —— 缺省 False（**保守**：自定义规则默认不自动执行）
        #   priority     —— 非 int 一律回落 9（最次）；否则排序时 str 与 int 比较会抛 TypeError
        p = dict(p)
        p.setdefault("strategy", "自定义规则：请人工确认处理方式")
        # v1.10.9 修复（脏真值 → 下游误判「可自动执行」）：
        # `setdefault` 只在**键缺失**时生效，对「键存在但值是脏的」毫无作用。
        # 规则文件是用户手写的 JSON，写成 `"auto_fixable": "false"` 是极常见的笔误，
        # 而 `bool("false")` 为真 → analyze 输出 "auto_fixable": "false"，
        # 任何 `if auto_fixable:` 的下游都会认为这条**可以自动执行**。
        # 方向是「宁可漏判可自动修复」（漏 → 走建议路径，安全），
        # 不能是「误判可自动修复」（误 → 自动执行未经确认的动作，危险）。
        # 与紧邻下一行 priority 的 isinstance 校验对齐（同一函数内原本两套标准）。
        if not isinstance(p.get("auto_fixable"), bool):
            p["auto_fixable"] = False
        if not isinstance(p.get("priority"), int) or isinstance(p.get("priority"), bool):
            p["priority"] = 9
        out.append(p)
    # 跳过的规则**点名**：docstring 承诺「脏数据不得崩」，但崩与静默是两个极端——
    # 用户配了 10 条规则、其中 3 条被跳过却毫无提示，只会看到「我配的规则怎么不生效」。
    if _skipped:
        sys.stderr.write("[analyze] 自定义规则中有 %d 条被跳过（regex 非字符串或正则编译不过），"
                         "有效规则 %d 条\n" % (_skipped, len(out)))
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


def extract_key_info(message):
    """从错误信息中提取关键信息。"""
    info = {}
    # 路径提取走**单一出口**（v1.9.4）：本函数曾自带一套朴素正则，与
    # error_logger._extract_file 的「引号优先 + URL 剥离 + 前缀回退」不一致，
    # 于是同一条报错在 `analyze` 与 `hotspots` 里给出**不同的文件名**
    # （带空格路径下前者给 `/main.py`、后者给全路径）。
    _fpath = extract_file_path(message)
    if _fpath:
        info["file"] = _fpath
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
    # v1.10.7 修复（功能性缺陷 · 真正的错误码被系统性遮蔽）：
    # 旧正则在整体 `re.IGNORECASE` 下让 `[A-Z]{2,}` **同时匹配小写**，于是任何
    # 「e + ≥2 个字母」的英文词都命中第一个分支。实测：
    #   "Command 'echo' returned non-zero exit status 1" → error_code="echo"（而非 1）
    #   "error while evaluating expression"             → error_code="evaluating"
    #   "failed with errno 2"                            → error_code="errno"
    #   "No such file or directory: 'exit'"              → error_code="exit"
    # 而第一组一旦命中，下面的 `next(...)` 就**永远看不到**第二组（数字码）——
    # 恰是本函数**最有价值**的那个值被遮蔽。
    # 修法：拆成两次 search，**先试数字码**（更具体、更有用），
    # errno 风格码单独用 `(?-i:...)` 关掉 IGNORECASE，不再被小写词污染。
    _code_val = None
    _m_num = re.search(r"(?:error|exit code|exit status)\s*[:=]?\s*(\d+)", message, re.IGNORECASE)
    if _m_num:
        _code_val = _m_num.group(1)
    else:
        _m_en = re.search(r"(?-i:\bE(?!rror\b)[A-Z]{2,}\b)", message)
        if _m_en:
            _code_val = _m_en.group(0)
    # 取不到就**不写这个键**（沿用原纪律）：「键存在」与「提取到错误码」必须是一回事，
    # 否则下游用 `"error_code" in key_info` 判存在性会得到错误的 True。
    if _code_val:
        info["error_code"] = _code_val
    return info


def infer_root_cause(category, key_info, message):
    """根据错误类别和信息推断根因分类。"""
    msg_lower = message.lower()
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
    # 知识过时：v1.10.7 **降级为兜底**。
    #
    # 缺陷背景：此前该检查排在**所有 category 分支之前**且用**子串匹配**，于是它会劫持
    # 分类信息。实测三条（均被误判为 outdated_knowledge，实际根因分别是 environment /
    # knowledge_gap / carelessness）：
    #   "PermissionError: [Errno 13] Permission denied: 'removed.txt'"
    #       ↑ 子串 `removed` 命中的是**文件名**
    #   "ModuleNotFoundError: No module named 'x' (no longer available)"
    #       ↑ 子串 `no longer` 命中的是**描述性文字**
    #   "TypeError: obsolete_api() takes 0 args"
    #       ↑ 子串 `obsolete` 命中的是**函数名**
    # 函数收了 `category` 参数却在该分支完全不用它 —— 这正是「顺序 + 裸子串」的典型危害。
    # 修法两步：① 降到所有 category 分支**之后**（只有 category 给不出结论时才生效）；
    #          ② 删掉 `removed` / `no longer` 两个过宽的词（前者匹配文件名、后者匹配描述），
    #             保留信号明确的 deprecated / deprecation / 已废弃 / 不再支持 / obsolete。
    # 代价（诚实记录）：一条**既**命中已知 category **又**提到 deprecated 的消息，
    # 现在按 category 归因而非 outdated_knowledge。这是有意的取舍——
    # 「先按错误类别归因，类别说不动时再看是否过时」，比「一个词就改写整条归因」可靠。
    if any(k in msg_lower for k in ["deprecated", "deprecation", "已废弃", "不再支持", "obsolete"]):
        return "outdated_knowledge"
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
        print(json.dumps(result, ensure_ascii=False, indent=2))


def _build_suggestion(pattern, key_info, tool):
    """根据错误类别和关键信息生成具体建议。"""
    cat = pattern["category"]
    if cat == "missing_module" and "missing_module" in key_info:
        # ⚠️ 包名取自错误信息，属**不可信输入**，必须与 auto_fix 走**同一道**白名单闸门。
        # 此前本函数直接拼 `f"pip install {key_info['missing_module']}"`，**绕过了**
        # common.safe_package_name —— 实测 `No module named '-r'` 会产出
        # 「尝试运行: pip install -r」（`-r` 在 pip 里意为「读需求文件」），
        # 而**人会复制粘贴**这条命令。守卫只加在 auto_fix 一个入口 = 同缺陷类复发。
        # 校验不过时**连建议文本都不产出命令**（与 auto_fix 同一纪律）。
        _ok, _reason = safe_package_name(key_info["missing_module"])
        if not _ok:
            return ("检测到缺失模块，但包名未通过安全校验（%s）。"
                    "请人工确认包名后手动安装。" % _reason)
        return f"尝试运行: pip install {key_info['missing_module']}，然后重试。"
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
        print(json.dumps({
            "ok": True,
            "categories": [p["category"] for p in patterns],
            "primary": patterns[0]["category"],
        }, ensure_ascii=False))
    else:
        print(json.dumps({"ok": True, "categories": [], "primary": "unknown"}, ensure_ascii=False))


def main():
    parser = JsonArgumentParser(description="错误分析器")
    sub = parser.add_subparsers(dest="command", required=True)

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


if __name__ == "__main__":
    main()
