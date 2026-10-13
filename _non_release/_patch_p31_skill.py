import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "SKILL.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = """> ⚠️ **目前没有回收这些旁路载体的命令**（`purge` / `delete` / `archive` 都只动主文件）。
> 清理须手工删除上表 ② 中的文件；`errors.archive.jsonl` 想彻底清掉也只能手工删。
> 这是已知的缺口，已登记为后续工作。"""

NEW = """> ✅ **旁路载体有专门的回收命令**（`error_logger.py reclaim`）：
> **默认只盘点**（一个文件都不动）；删除须 `--yes` **且**点名类别
> （`--category quarantine|scene|tmp|lock-probe|archive`，可写多个）。
> 它的载荷**只有文件名与字节数、永不读内容** —— 这些文件的内容就是原文证据，
> 打印出去等于新开一条外流面。
> ⚠️ **活锁 `.aer.lock` 与主数据文件永不列入回收范围**（删活锁会破坏互斥、导致并发写静默丢记录）；
> 新鲜度在 60 秒内的 `*.tmp` 视为「可能是并发写入的中间态」，只点名、不删除
> （宽限期可用 `AER_RECLAIM_TMP_GRACE_SECONDS` 覆盖）。
> `purge` / `delete` / `archive` 仍然**只动主文件**——收旁路载体请用 `reclaim`。"""

assert s.count(OLD) == 1, "skill anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("SKILL.md 已更新（crlf=%s）" % crlf)
