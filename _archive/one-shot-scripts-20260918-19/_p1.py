# -*- coding: utf-8 -*-
"""error_logger.py：删除模块级固化路径，改走 common 的函数式解析。"""
import io
import re

P = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\scripts\error_logger.py"
src = io.open(P, encoding="utf-8").read()
orig = src


def sub1(text, old, new, tag):
    n = text.count(old)
    if n != 1:
        raise SystemExit("ANCHOR FAIL [%s]: count=%d" % (tag, n))
    return text.replace(old, new, 1)


# 1) import 增补
src = sub1(src,
           "    locked,\n    LockTimeout,\n)",
           "    locked,\n    LockTimeout,\n    error_log_path,\n    archive_log_path,\n)",
           "import")

# 2) 删除模块级固化定义（保留归档设计的说明注释）
src = sub1(src,
           'LOG_DIR = data_dir()\nERROR_LOG = os.path.join(LOG_DIR, "errors.jsonl")\n',
           '# 路径一律走 common.error_log_path() / common.archive_log_path()：\n'
           '# 函数式解析，不在 import 时固化（固化会让「先设环境变量还是先 import」\n'
           '# 变成无人声明的隐式依赖，测试隔离曾因此只能靠行序侥幸正确）。\n',
           "drop_err")

src = sub1(src, 'ARCHIVE_LOG = os.path.join(LOG_DIR, "errors.archive.jsonl")\n', "", "drop_arc")

# 3) 全局替换标识符引用
n_err = len(re.findall(r"\bERROR_LOG\b", src))
n_arc = len(re.findall(r"\bARCHIVE_LOG\b", src))
src = re.sub(r"\bERROR_LOG\b", "error_log_path()", src)
src = re.sub(r"\bARCHIVE_LOG\b", "archive_log_path()", src)
print("替换 ERROR_LOG %d 处, ARCHIVE_LOG %d 处" % (n_err, n_arc))

# 4) 自检：不得再有裸标识符残留
leftover = re.findall(r"\b(ERROR_LOG|ARCHIVE_LOG|LOG_DIR)\b", src)
if leftover:
    raise SystemExit("LEFTOVER: %s" % leftover)

if src == orig:
    raise SystemExit("NO CHANGE")
io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("OK error_logger.py")
