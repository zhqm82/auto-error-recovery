import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "RELEASE.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = """> 另有两处**崩溃修复**（不改变契约，只是不再崩）：
> `verify` 在记录的 `cwd` 字段为列表/对象时、`resolve` 在 `suggested_kb_ids` 字段
> 为整数时，此前都会抛裸栈（违反「stdout 恒为带 `ok` 的 JSON」），现已按
> 「脏字段归一」处理。

### 已知限制"""

NEW = """> 另有两处**崩溃修复**（不改变契约，只是不再崩）：
> `verify` 在记录的 `cwd` 字段为列表/对象时、`resolve` 在 `suggested_kb_ids` 字段
> 为整数时，此前都会抛裸栈（违反「stdout 恒为带 `ok` 的 JSON」），现已按
> 「脏字段归一」处理。

### 崩溃修复（v1.9.10，无契约变更）

**记录是手工可编辑的明文 JSONL**，任何字段都可能是错的类型。以下路径此前会抛裸栈
（违反「stdout 恒为带 `ok` 的 JSON」），现已按「脏字段归一」处理：

1. **`timestamp` 非字符串 → 5 个命令崩**（rc=1 + 裸栈）：
   `archive --before` / `purge --before` / `query --since` / `stats --since` / `metrics --since`。
   > 这一条尤其值得注意：它此前**没被任何普查覆盖到** —— 不是因为字段没扫，
   > 而是因为探针**从不给这些命令传时间过滤参数**，于是那段代码从未被执行。
2. **`fingerprint` 非字符串 → `guardrails --accept` 崩**（需先有 `static_rule` 草稿）。
3. 另同族加固三处「单一出口内部未自保」：`reflection_quality` / `_tokenize_cached` /
   `safe_package_name`（当前调用方都已归一，但出口自身不该依赖调用方守规矩）。

> 修复后 `_ts_ok` 的**语义一字未改**：6 组对照用例（含两组**混时区**、一组「不可解析
> → 保守不删」）全部一致。这类修复只把「崩」变成「按既定口径处理」，不改变任何判断结果。

### 已知限制"""

assert s.count(OLD) == 1, "release anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("RELEASE.md 已更新（crlf=%s）" % crlf)
