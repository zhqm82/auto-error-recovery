# -*- coding: utf-8 -*-
"""self_review.py / knowledge_base.py / error_logger.py：路径改函数式 + 损坏留证收敛。"""
import io
import os
import py_compile
import re

SCRIPTS = r"C:\Users\steven\.workbuddy\skills\auto-error-recovery\scripts"


def sub1(text, old, new, tag):
    n = text.count(old)
    if n != 1:
        raise SystemExit("ANCHOR FAIL [%s]: count=%d" % (tag, n))
    return text.replace(old, new, 1)


# ---------------- self_review.py ----------------
p = os.path.join(SCRIPTS, "self_review.py")
s = io.open(p, encoding="utf-8").read()
s = sub1(s, "    stale_verdict,\n    CST,\n",
         "    stale_verdict,\n    CST,\n    error_log_path,\n    kb_path,\n    reports_dir,\n",
         "sr_import")
s = sub1(s, "    data_dir,\n    ensure_dir,\n", "    ensure_dir,\n", "sr_drop_data_dir")
s = sub1(s,
         'DATA_DIR = data_dir()\nERROR_LOG = os.path.join(DATA_DIR, "errors.jsonl")\n'
         'KB_FILE = os.path.join(DATA_DIR, "knowledge_base.json")\n'
         'REPORTS_DIR = os.path.join(DATA_DIR, "reports")\n',
         "# 数据文件路径一律走 common 的函数式解析（error_log_path / kb_path / reports_dir），\n"
         "# 不在 import 时固化——固化会让「先设环境变量还是先 import」变成无人声明的隐式依赖。\n",
         "sr_drop_paths")
s = re.sub(r"\bERROR_LOG\b", "error_log_path()", s)
s = re.sub(r"\bKB_FILE\b", "kb_path()", s)
s = re.sub(r"\bREPORTS_DIR\b", "reports_dir()", s)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("OK self_review.py")

# ---------------- knowledge_base.py ----------------
p = os.path.join(SCRIPTS, "knowledge_base.py")
s = io.open(p, encoding="utf-8").read()
s = sub1(s,
         "from common import (data_dir, now_iso, CST, datetime_fromiso, ERROR_TYPES,\n"
         "                    atomic_write_json, stale_verdict, locked, LockTimeout)\n"
         "KB_DIR = data_dir()\nKB_FILE = os.path.join(KB_DIR, \"knowledge_base.json\")\n",
         "from common import (now_iso, CST, datetime_fromiso, ERROR_TYPES, kb_path,\n"
         "                    atomic_write_json, stale_verdict, locked, LockTimeout,\n"
         "                    backup_corrupt)\n"
         "# 知识库路径走 common.kb_path()（函数式，不固化）\n",
         "kb_import")
s = re.sub(r"\bKB_FILE\b", "kb_path()", s)
s = sub1(s,
         "    except (json.JSONDecodeError, OSError):\n"
         "        # 文件损坏时备份并返回空库，避免崩溃\n"
         "        backup = kb_path() + \".corrupt\"\n"
         "        try:\n"
         "            os.rename(kb_path(), backup)\n"
         "        except OSError:\n"
         "            pass\n"
         "        return {\"entries\": [], \"version\": 2, \"last_maintained\": \"\"}\n",
         "    except (json.JSONDecodeError, OSError):\n"
         "        # 文件损坏时先留证再返回空库：不留就被下一次写入静默覆盖，\n"
         "        # 损坏原因再无从追查。留证统一走 common.backup_corrupt 单一出口。\n"
         "        backup_corrupt(kb_path())\n"
         "        return {\"entries\": [], \"version\": 2, \"last_maintained\": \"\"}\n",
         "kb_backup")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("OK knowledge_base.py")

# ---------------- error_logger.py：移除已不再使用的 data_dir import ----------------
p = os.path.join(SCRIPTS, "error_logger.py")
s = io.open(p, encoding="utf-8").read()
if re.search(r"\bdata_dir\b", s.split("from common import", 1)[1].split(")", 1)[1] if
             "from common import" in s else s):
    print("  error_logger.py 正文仍使用 data_dir，保留 import")
else:
    s = sub1(s, "    data_dir,\n    ensure_dir,\n", "    ensure_dir,\n", "el_drop_data_dir")
    print("  error_logger.py 已移除未使用的 data_dir import")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)

# ---------------- 编译检查 ----------------
print("\n=== 编译检查 ===")
for f in ["common.py", "error_logger.py", "knowledge_base.py", "self_review.py",
          "auto_fix.py", "error_analyzer.py"]:
    fp = os.path.join(SCRIPTS, f)
    try:
        py_compile.compile(fp, doraise=True)
        print("  OK  ", f)
    except py_compile.PyCompileError as e:
        print("  FAIL", f, e)

# ---------------- 残留检查 ----------------
print("\n=== 模块级固化路径残留检查 ===")
for f in ["error_logger.py", "knowledge_base.py", "self_review.py"]:
    t = io.open(os.path.join(SCRIPTS, f), encoding="utf-8").read()
    for name in ["LOG_DIR", "ERROR_LOG", "ARCHIVE_LOG", "KB_DIR", "KB_FILE", "DATA_DIR", "REPORTS_DIR"]:
        hits = re.findall(r"\b%s\b" % name, t)
        if hits:
            print("  %-20s 残留 %s x%d" % (f, name, len(hits)))
print("  （无输出 = 全部清除）")
