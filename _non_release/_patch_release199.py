import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "RELEASE.md")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

OLD = """> 这两处都是「**显式给的值被静默替换**」这一类问题的残留修复。
> 本技能对参数的口径是：**显式给的值必须被尊重；
> 非法值必须显式拒绝，不静默替换成别的值。**

### 已知限制"""

NEW = """> 这两处都是「**显式给的值被静默替换**」这一类问题的残留修复。
> 本技能对参数的口径是：**显式给的值必须被尊重；
> 非法值必须显式拒绝，不静默替换成别的值。**

### 参数口径变更与账面变更（v1.9.9）

1. **`query --limit <负数>` 现在返回 rc=2**（此前 rc=0）。
   同时补上 `error_type: "usage_error"`，与 `--limit abc` 以及
   `--top` / `--days` / `--n` / `--keep` / `--min-hits` 等全部数值参数**同一种出口**。
   > 为什么改：**同一个参数**的两种非法取值曾给出**两种 rc** ——
   > 按 rc 判成败的调用方会把「参数被拒」读成「成功」。
   > `--limit 0` 的语义**不变**（显式 0 = 空集，rc=0）。
2. **`verify --timeout <负数>` 与 `aer_wrap --timeout <负数>` 现在被拒绝（rc=2）**。
   此前负数被放行，原样交给 `subprocess.run(timeout=-1)` → 立刻超时。
3. **`archive` 的 `archived_total` 现在与 `stats` 同一口径**。
   若归档文件**损坏**（首行不可解析），两者都会报 **`-1`**（「不可信」哨兵），
   而 `archive` 此前会把坏行**也算成有效记录**并报出一个正常数字。
4. **错误指纹更细**：含 `denied` 的**普通文本**不再塌缩进同一个指纹
   （此前 4 条互不相关的消息全部落到 `code_error:denied`）。
   `Permission denied` / `Access denied` 等**真实短语**仍照常识别。

> 另有两处**崩溃修复**（不改变契约，只是不再崩）：
> `verify` 在记录的 `cwd` 字段为列表/对象时、`resolve` 在 `suggested_kb_ids` 字段
> 为整数时，此前都会抛裸栈（违反「stdout 恒为带 `ok` 的 JSON」），现已按
> 「脏字段归一」处理。

### 已知限制"""

assert s.count(OLD) == 1, "release anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("RELEASE.md 已更新（crlf=%s）" % crlf)
