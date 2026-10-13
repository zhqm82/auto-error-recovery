import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

OLD = """### ⭐ 它实证指出我们 **4 条真缺陷** —— **已在 v1.9.4 全部修复** ✅
① 路径提取判据**两份实现** → 带空格路径下 `analyze` 与 `hotspots` 给不同文件名；
② `archive` 回滚失败仍报 `rolled_back: true`；③ `rotate_reports` 的 `getmtime` 未捕获 → 轮转崩；
④ argparse 用法错误 + 裸调用落 0 字节 stdout / rc=0。
→ 修法详见 `CHANGELOG.md` v1.9.4；路径判据结构锁 `47h`。

### ⭐ 对方对**我们的批评**（已采纳 → v1.9.4 改判）
**非法/负数参数的拒绝出口**：对方**不采纳**我们的 argparse `type=nonneg_int`，理由是
「按读 stdout JSON 判 `ok` 的上层代理，一个拼错的 `--top -1` 会从『参数被拒』放大成『集成侧解析失败』」。
→ **v1.9.4 采纳其口径**：`nonneg_int` 校验保留，但出口改为 stdout JSON + rc=2。

### 尚未借鉴（下一轮候选）
- **写侧脏记录普查**（P2-2）：我们 `44h` 只用 1 种形态；对方用 5 种 +
  「**被点名那条自己就是脏的**」。
- **数据目录盘点三档** + `reclaim` 命令（P3-1，minor 升版）。
- **（已落地）** `read_failure_note` 接线与 `report --output` 三格式正文自证、
  `tokenize_for_match` 改委托、留证器追加失败点名 —— **均已在 v1.9.5 完成**。

### 已收敛 / 维持不变
非 UTF-8 导入源**已收敛** ✅；`args.X or N` 禁形闸**独立收敛**（我们 `45e` / 对方 360）；
打包脚本**常驻**、`.workbuddy-ai/` 是**项目资产**、`python -S` **采纳**——**均维持我们**。"""

NEW = """### ⭐ 它实证指出我们 **4 条真缺陷** —— **已在 v1.9.4 全部修复** ✅
路径提取两份实现 / `archive` 回滚账面说谎 / `rotate_reports` 的 `getmtime` 未捕获 /
argparse 用法错误 + 裸调用落 0 字节 stdout。修法详见 `CHANGELOG.md` v1.9.4。

### ⭐ 对方对**我们的批评**（已采纳 → v1.9.4 改判）
**非法/负数参数的拒绝出口**：对方**不采纳**我们的 argparse `type=nonneg_int` ——
「按读 stdout JSON 判 `ok` 的上层代理，一个拼错的 `--top -1` 会从『参数被拒』
放大成『集成侧解析失败』」。→ **采纳其口径**：校验保留，出口改为 stdout JSON + rc=2。

### 尚未借鉴（下一轮候选）
**写侧脏记录普查**（P2-2，我们 `44h` 只用 1 种形态，对方 5 种 + 「被点名那条自己就是脏的」）｜
**数据目录盘点三档** + `reclaim` 命令（P3-1，minor 升版）。

### 已收敛 / 维持不变
非 UTF-8 导入源**已收敛** ✅；`args.X or N` 禁形闸**独立收敛**（我们 `45e` / 对方 360）；
打包脚本**常驻**、`.workbuddy-ai/` 是**项目资产**、`python -S` **采纳**——**均维持我们**。"""

assert s.count(OLD) == 1, "qoder anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
