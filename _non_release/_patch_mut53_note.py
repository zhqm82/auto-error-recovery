import os

P = os.path.join("auto-error-recovery", "CHANGELOG.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = """3. **`53g` 夹具初版不敏感**：有样本时旧算式与新出口同值。→ 改**全零样本**。
"""

NEW = """3. **`53g` 夹具初版不敏感**：有样本时旧算式与新出口同值（`ts+tf>0` 时两者都是 `0.0`）
   —— 变异 `M61` **照不出差别**。→ 改**全零样本**（判据真正分歧的那一点）。
   又一次「**夹具必须落在判据真正分歧的那一点上**」。
4. **`M56` 首轮是「套件崩溃」而不是「点亮锁」**：初版无条件 `raise LockTimeout(...)`，
   使**所有** `self_review` 子进程都失败 → 套件在某处 `json.loads(stdout)` 上抛异常
   **整个崩掉**（输出里既无 `[FAIL]` 也无 `====`）。那样得到的不是证据，而是一场中断。
   → 改为**外科式**（只在 `guardrails` 时抛）。**与 v1.9.5 的 `M36` 同一类**：
   **变异必须只破坏它那一点**——「它红了」≠「这把锁红了」。
"""

assert s.count(OLD) == 1, "accounting anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("CHANGELOG 诚实记账已补（crlf=%s）" % crlf)
