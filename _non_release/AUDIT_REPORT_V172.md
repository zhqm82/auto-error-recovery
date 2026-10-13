# 上架前审计报告 · 第二轮（v1.7.2）

> 审计方法：`pre-listing-audit` 技能（逐行精读 / 双向断言 / 反向证明 / 短探针）
> 审计日期：2026-09-25 ｜ 审计对象：v1.7.1 的修复本身
> 产物：`auto-error-recovery` v1.7.2

---

## 一、审计范围

### 为什么审计「修复」而不是「新代码」

v1.7.1 已按同一套方法论对 v1.1.0 → v1.7.0 的增量做过一轮逐行精读，修复 7 项缺陷。
本轮**不重复**那项工作。理由来自该技能自己的案例研究：

> **「修复自身也会是新缺陷源」** —— 上一轮 3 处修复里有 2 处，第一版修复引入了新缺陷。
> **「只修一个入口 = 同一缺陷类复发」**。

故本轮目标是：**审计 v1.7.1 的 7 项修复是否彻底、是否引入新缺陷、是否漏掉同类的其它入口。**

### 文件清单与规模

| 文件 | 行数 | 本轮关注点 |
|---|---|---|
| `scripts/common.py` | 1291 | `as_str` / `read_records` / `compute_metrics` / 脱敏规则表 |
| `scripts/self_review.py` | 1394 | `_guardrail_drafts` / `_report_data` / 渲染器 |
| `scripts/error_analyzer.py` | 398 | `all_patterns` / 叠加层 |
| `scripts/error_logger.py` | 1381 | `_read_records` 委托 |
| `scripts/knowledge_base.py` | 1066 | `tokenize_for_match` |
| `templates/report.html` | 92 | 转义与自包含 |
| `test/run_all.py` | 3674 | 断言判别力 |

### 套件基线

| 项 | 值 |
|---|---|
| 审计前 | **347 / 347**，退出码 0 |
| 审计后 | **354 / 354**，退出码 0 |

---

## 二、缺陷清单（按严重度排序）

### 缺陷 1 — 一行非 UTF-8 字节击穿 6 个命令

| 项 | 内容 |
|---|---|
| **定级** | **availability** |
| **现象** | `errors.jsonl` 中出现非 UTF-8 字节后，`query` / `stats` / `metrics` / `report` / `trend` / `guardrails` **6 个命令全部崩溃**（`UnicodeDecodeError`），仅 `blind-spots` 因不读记录而幸存 |
| **根因** | `common.read_records` 用 `except OSError` 包住文本模式读循环。**`UnicodeDecodeError` 继承自 `ValueError`，不是 `OSError`** —— 该 except 接不住，异常直接穿透 |
| **可达性** | 高。① 用户用 GBK/GB18030 编辑器保存过 `errors.jsonl`（中文 Windows 极常见）；② 进程被杀时留下半个多字节序列；③ 文件被外部工具改写 |
| **最小复现** | 向 `errors.jsonl` 追加一行 `{"message": "\xd6\xd0\xce\xc4"}`（GBK 编码的「中文」），然后跑 `error_logger.py stats` |
| **修复** | 改为**二进制逐行读取 + 逐行解码**；坏行与「JSON 解析失败」同等对待——隔离留证后跳过，**好行照常读取** |
| **反向证明** | 短探针：`PROBE_RAISED UnicodeDecodeError` ✓ ｜ 断言：`31f` `31g` 转红 ✓ |
| **影响** | 与 v1.7.1 缺陷 1 是**同一缺陷类**（「一行坏数据击穿整条读路径」）。上轮修了「非对象行」，本轮补上「非 UTF-8 行」 |

### 缺陷 2 — 字段级归一漏了 2 个入口（50 条崩溃路径）

| 项 | 内容 |
|---|---|
| **定级** | **robustness** |
| **现象** | 共 **50 条**崩溃路径，覆盖 4 个入口（`compute_metrics` / `_report_data` / `_guardrail_drafts` / 两个渲染器） |
| **根因** | v1.7.1 把 `_as_str` 加在 `_report_data` 里，但**同一缺陷类的另两个入口未覆盖**：<br>· `compute_metrics`：`(r.get("fingerprint") or "").strip()` → `{"fingerprint": 123}` 抛 `AttributeError`；`METRIC_SEVERITY_WEIGHTS.get(r.get("severity"))` → `{"severity": ["high"]}` 抛 `TypeError: unhashable`<br>· `_guardrail_drafts`：`fingerprint` / `message` / `root_cause` 三处裸取 |
| **可达性** | 高。`errors.jsonl` 是明文 JSONL，文档鼓励人工查阅；手工编辑一个字段类型即可触发 |
| **最小复现** | `common.compute_metrics([{"fingerprint": 123}])` → `AttributeError` |
| **修复** | 字段归一 `as_str` 由 `self_review` 提到 **`common`**（口径集中），三处共用；`self_review._as_str` 保留为别名。取「**转 str 而非丢弃**」 |
| **反向证明** | 4 例注入全部转红：指纹（`31a`）、severity（`31a`）、message（`31b`）、fingerprint（`31b`）、root_cause（`31b`） |
| **影响** | 这是 v1.7.1 缺陷 4/5 的**不彻底修复**。同类的字段级归一已存在于 `_report_data`，但未推广到兄弟函数 |

### 未构成缺陷的疑点（已排除，诚实记录）

| 疑点 | 排查结论 |
|---|---|
| 连接串口令正则 `[^/\s?#]+` 贪婪匹配会否跨出 authority 段 | **否**。`postgres://u:p@ss@h/db` 在**最后一个** `@` 处截断（`p@ss` 被完整掩掉，`h` 视为 host），符合 URL 语义 |
| `http://host:8080/path`（有端口无口令）会否被误掩 | **否**。正则要求尾随 `@`，无 `@` 时整体不匹配 |
| 口令含字面 `/` 时是否漏脱敏 | **否**。URL 中 `/` 必须百分号编码，字面 `/` 表示口令已结束——不匹配是正确行为 |
| `long_secret` 排除纯十六进制/UUID 是否过度放宽 | **取舍已显式记录**（CHANGELOG v1.7.1）。带标签密钥已被其它规则覆盖；过度脱敏会让记录失去诊断价值，反而促使整体改用 `--no-redact` |
| `_metric_parse_ts` 遇非字符串时间戳 | **安全**。返回 `None`，调用方已判空 |
| 掩码等长性 | **成立**。`_mask` 长度严格不变，分组替换时前后缀原样保留 |

---

## 三、未验证项（诚实列出）

| 项 | 说明 |
|---|---|
| **跨平台** | 全部验证在 Windows + Python 3.13.12 上完成。`os.replace` / 文件锁 / 信号语义在 POSIX 上未实测 |
| **并发** | 未做多进程并发写压测。`@locked` 的互斥行为仅由既有断言覆盖，本轮未新增并发用例 |
| **超大文件** | `read_records` 改为二进制逐行读（仍是惰性迭代，未整体载入内存），但**未在 10 万行级文件上实测性能** |
| **非 UTF-8 的编码谱系** | 仅实测 GBK 单字节序列。UTF-16 / 带 BOM / 混合编码未覆盖 |
| **脏值的组合爆炸** | 探针覆盖「单字段脏 × 10 形态」与「全字段 int」，**未穷举多字段同时脏的任意组合** |
| **`guardrails --accept` 的判据影响** | 采纳自定义规则后对 `classify_error` 全局行为的影响未做回归压测（仅验证了单条生效） |
| **平台级上传校验** | 官方 `quick_validate.py` 通过 ≠ 平台接受。历史上版本号格式（SemVer 三段式）只在真实上传时暴露 |

---

## 四、遗留待办

1. **`_guardrail_drafts` 与 `_report_data` 的字段清单是手写的**，新增字段时容易再次漏归一。
   可考虑在 `common` 提供 `normalized_record(rec, fields)` 统一入口——但需评估是否过度设计。
2. **`error_logger._ts_ok` 与 `self_review.load_errors` 的窗口判断仍各写一份**（v1.7.1 遗留）。
   两者已同源（都走 `datetime_fromiso`），但仍是两处实现。
3. ~~**项目根 6 个历史脚本**（`_p1.py` `_p2.py` `_p3.py` `_p5.py` `_pf3.py` `_tw.py`）用途不明，
   待确认后清理。~~
   **【2026-09-26 已处置】** 用途已查明（09-18/19 的一次性补丁，改动早已应用）；已按方案 A 归档至
   `_archive/one-shot-scripts-20260918-19/`（逐字节原样保留，6/6 MD5 一致，含 README 与回滚命令）。
   归档原因：目标路径为 `~/.workbuddy/skills/`（陈旧副本 v1.5.0），而 live 是 `.workbuddy-ai`（v1.7.2）。
4. **`data2/` 与 `_archive/` 目录**未纳入本轮审计范围。

---

## 五、基线变化

| 项 | 审计前 | 审计后 |
|---|---|---|
| 断言总数 | 347 | **354**（+7） |
| 缺陷数 | — | 2 项（1 availability / 1 robustness） |
| 反向证明 | — | **7 / 7** 全部转红 |
| 版本 | 1.7.1 | **1.7.2**（patch：纯缺陷修复） |

### 本轮的元教训

**反向证明再次证伪了我自己的一条断言。**

`31b` 初版造 **2 条**同指纹记录，而 `_guardrail_drafts` 默认 `min_repeat=3` ——
2 条会直接 `continue` 跳过，**根本走不到字段读取那一行**。注入缺陷后套件**仍然全绿**，
即 `31b` 对 `message` 字段是**装饰品**。

修正为 3 条后，`31b` 对三个字段分别转红 7 / 7 / 2 条崩溃。

> 这正是技能清单里的那一条：**「它构造的测试数据，是否真的落在了那条判据上？」**
>
> 以及那句元纪律：**新断言通过 ≠ 新断言有判别力。**
