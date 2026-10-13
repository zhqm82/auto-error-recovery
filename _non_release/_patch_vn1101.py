# -*- coding: utf-8 -*-
"""version_notes.md 第 9 节：补一行「读文件编码」的单一出口（LF）。"""
import io

P = "auto-error-recovery/references/version_notes.md"
with io.open(P, "r", encoding="utf-8", newline="") as f:
    s = f.read()
assert "\r\n" not in s
before = len(s.encode("utf-8"))

ANCHOR = ("| 路径解析 | `common.error_log_path()` 等 | `LOG_DIR = data_dir()` 模块级固化，"
          "让「先设 `AER_DATA_DIR` 还是先 import」变成隐式依赖 |\n")
NEW = ANCHOR + ("| 读文件的文本编码 | `common.FILE_TEXT_ENCODING` | 5 处「读文件字节 → 解析」各写 `utf-8`，"
                "带 BOM 的文件（Windows 记事本另存为的默认）被当成损坏 → **知识库整库不可见 / "
                "日志首行被隔离**（A-1 实证，v1.10.1 收敛；元守卫 `57d` 禁止再用裸 `utf-8`） |\n")

n = s.count(ANCHOR)
assert n == 1, "锚点命中 %d（应 1）" % n
s = s.replace(ANCHOR, NEW, 1)

with io.open(P, "w", encoding="utf-8", newline="") as f:
    f.write(s)
after = len(s.encode("utf-8"))
print("version_notes.md: %d -> %d (%+d)" % (before, after, after - before))
assert 0 < after - before < 800
print("✅ 已补编码出口行")
