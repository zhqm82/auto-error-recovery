import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD = """> ⚠️ **注意号段重叠**：**正式版**序列（见本文件顶部索引）**也使用 `1.9.x`**。
> 截至 v1.9.9，两处**同号**的已有 `v1.9.7` / `v1.9.8` / `v1.9.9` 三个
> （正式版分别是「逐行精读 `knowledge_base.py`」「`self_review.py`」「`error_logger.py`」，
> 而测试版的 `v1.9.8` 无独立条目、`v1.9.9` 是「命令包装器 `aer_wrap`」）。
> 两处**同号不同线**："""

NEW = """> ⚠️ **注意号段重叠**：**正式版**序列（见本文件顶部索引）**也使用 `1.9.x`**。
> 截至 v1.9.10，两处**同号**的已有 `v1.9.7` ~ `v1.9.10` 四个
> （正式版分别是「逐行精读 `knowledge_base.py` / `self_review.py` / `error_logger.py`」
> 与「写侧脏记录类级普查」；而测试版的 `v1.9.8` 无独立条目、
> `v1.9.9` 是「命令包装器 `aer_wrap`」、`v1.9.10` 是「CSV 往返丢字段 + 损坏行留证」）。
> 两处**同号不同线**："""

assert s.count(OLD) == 1, "overlap anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("号段重叠说明已更新")
