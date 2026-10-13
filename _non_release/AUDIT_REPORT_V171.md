# 上架前逐行审计报告 · v1.7.1

> 审计对象：`auto-error-recovery` 技能包 ｜ 审计日期 2026-09-24
> 方法论：`pre-listing-audit`（逐行精读，不抽样；每项修复配双向断言 + 反向证明）
> 审计范围：**v1.1.0 → v1.7.0 期间新增的代码**（此前从未被独立通读，只被各自的增量断言验证过）

---

## 一、审计范围

| 文件 | 总行数 | 本次重点 |
|---|---|---|
| `scripts/common.py` | 1250 | 脱敏规则表、同义词归一化、`compute_metrics`、`read_records` |
| `scripts/error_analyzer.py` | 399 | 自定义判据叠加层（`all_patterns` / `load_custom_patterns`） |
| `scripts/error_logger.py` | 1360 | `cmd_metrics`、`--no-redact` 链路、`_read_records` |
| `scripts/self_review.py` | 1400 | `_report_data` 三格式渲染、`guardrails` 全链路、`session-start` |
| `templates/report.html` | 93 | 占位符完整性、转义 |

**套件基线（审计前）**：`335/335 checks passed`，退出码 0
**审计后**：`347/347 checks passed`，退出码 0

---

## 二、缺陷清单（按严重度排序）

### 缺陷 1 · 一行非 dict 记录击穿 6 个命令 ｜ **availability**

**现象**：`errors.jsonl` 中出现一行合法 JSON 但非对象的记录（`"abc"` / `42` / `[1,2]`）后，
`report` / `trend` / `review` / `improvement-plan` / `session-start` / `guardrails`
**全部崩溃**（`AttributeError: 'str' object has no attribute 'get'`）。

**根因**：`error_logger._read_records` 会过滤并隔离「合法 JSON 但非对象」的行，
而 `self_review.load_errors` **自写了一份读循环且没有该过滤** —— 两个读路径口径不一致。

**复现**：
```bash
echo '"not-a-dict"' >> "$AER_DATA_DIR/errors.jsonl"
python scripts/self_review.py report --days 7     # AttributeError
python scripts/error_logger.py query              # 正常
```

**修复**：**口径集中** —— 新增 `common.read_records()` 作为记录读取的单一出口，
两侧双双委托。两处实现必然漂移，这正是本次缺陷的成因。

**反向证明**：把 `load_errors` 改回自写读循环 → 短探针 `P1=CRASH:AttributeError` ✓

**影响**：一条手写/半写入/导入产生的脏行，即可让整份错误库的**全部回顾与报告能力失效**。

---

### 缺陷 2 · 连接串口令含 `@` 时部分明文泄漏 ｜ **security**

**现象**：`postgres://u:p@ss@h:5432/db` → 只掩码 `p`，口令尾段 `ss` **明文落盘**。

**根因**：口令组写作 `[^@/\s]+`，在口令内的第一个 `@` 处截断。

**复现**：
```python
common.redact_text("postgres://u:p@ss@h:5432/db")
# 修复前 -> ('postgres://u:*@ss@h:5432/db', ['conn_string'])
```

**修复**：口令组改为 `[^/\s?#]+`（允许 `@` 与 `:` 在内），上界取「路径/查询/片段」三类
分隔符，避免贪婪匹配跨出 URL 的 authority 段。

**反向证明**：退回 `[^@/\s]+` → 短探针 `A=False` ✓

**未覆盖**：口令含**字面** `/`（如 `u:ab/cd@h`）仍不脱敏 —— 这与路径分隔符本质歧义，
无法在不破坏 URL 解析的前提下区分。RFC 3986 要求此处必须百分号编码（`%2F`），
**该合法形式已覆盖**。已作为已知限制记入代码注释。

---

### 缺陷 3 · `_report_data` 有 8 条脏字段崩溃路径 ｜ **robustness**

**现象**：以下任一种脏值都让 `report` 全线崩溃：

| 脏值 | 异常 |
|---|---|
| 非 dict 记录 | `AttributeError: 'str' object has no attribute 'get'` |
| `kind` 不可哈希 | `TypeError: unhashable type: 'list'` |
| `type` 不可哈希 | `TypeError: unhashable type: 'dict'` |
| `root_cause` 不可哈希 | `TypeError: unhashable type: 'list'` |
| `severity` 不可哈希 | `TypeError: unhashable type: 'list'` |
| `reflection` 非字符串 | `AttributeError: 'int' object has no attribute 'strip'` |
| `message` 非字符串 | `TypeError: 'int' object is not subscriptable` |
| `timestamp` 非字符串 | `TypeError: 'int' object is not subscriptable` |

**根因**：直接假定字段类型，且把值当 dict 键使用。

**修复**：新增 `_as_str()` 字段级闸门，**非字符串转 str 而非丢弃**
（丢弃会让统计数字变小，把「脏」伪装成「没有」）；并在函数入口过滤非对象。

**反向证明**：`_as_str` 退化为直取 → 短探针 `P2=CRASH:TypeError` ✓

---

### 缺陷 4 · `compute_metrics` 假定入参全是 dict ｜ **robustness**

**现象**：`compute_metrics(["abc"])` → `AttributeError`。而 `_report_data` 正是把
原始列表直接传给它的。

**修复**：函数入口过滤非对象，且 `total` 按有效记录计（避免把非记录算进分母）。

**说明**：这是缺陷 3 的连带暴露点 —— 修了 `_report_data` 的循环却漏了它调用的下游。

---

### 缺陷 5 · 脏 `redact_rules` → `TypeError` 崩溃 ｜ **robustness**

**现象**：`{"redact_rules": [[1,2]]}` → `set([[1,2]])` → `TypeError: unhashable type: 'list'`。
本函数被 `cmd_resolve` 在**读库路径**上调用，违反「脏数据不得崩」硬纪律。

**修复**：只收字符串元素。

**反向证明**：退回 `set(rec.get("redact_rules") or [])` → 短探针 `C=CRASH:TypeError` ✓

---

### 缺陷 6 · UUID / 十六进制摘要被过度脱敏 ｜ **correctness**

**现象**：`request 550e8400-e29b-41d4-a716-446655440000 failed` →
`request 550e****************************0000 failed`。
git SHA（40 位）与 MD5（32 位）同样被掩码。

**根因**：`long_secret` 兜底规则 `\b[A-Za-z0-9_\-]{32,}\b` 吞掉了可诊断标识符。

**为何这是缺陷**：掩掉 UUID/SHA 会让记录**失去与日志关联的能力**；而
「脱敏让记录变没用」会促使使用者整体改用 `--no-redact`，**反而削弱安全性**。

**修复**：两个负向前瞻排除纯十六进制（≥32）与 UUID 形状。

**代价（显式记录）**：「无标签 + 纯十六进制」的长密钥会漏脱敏。理由：带标签的密钥已被
`Bearer` / `password=` / `sk-` / `AKIA` / `ghp_` 等规则覆盖，该组合极少见。

**反向证明（双向）**：去掉前瞻 → 探针 `B=False` ✓；同时断言无标签混合大小写长密钥
**仍须**被掩码（防「为不误伤标识符而删掉兜底规则」）。

---

### 缺陷 7 · 退化反向锁空过安全闸门 ｜ **correctness**

**现象**：`guardrails --accept <fp> --reverse-lock "   "` → **被接受**。
原实现只判 `if not reverse_lock:`，而 `"   "` 是真值 —— 一个空白样例就能空过整道闸门，
拿到「已校验通过」的采纳结果，而它其实什么都没证明。

**修复**：先 `strip()` 再判空。

**反向证明**：`if not reverse_lock:` 改回不判空 → 短探针 `P3=False` ✓

---

## 三、未验证项（诚实列出）

| 项 | 状态 |
|---|---|
| **跨平台** | 未测。本技能大量使用 `os.replace` / `os.kill(pid, 0)` / 路径分隔符，仅在 Windows 实测 |
| **并发** | 未测。`read_records` 的过滤逻辑未在「写入进行中读取」的竞态下验证 |
| **超大日志** | 未测。`read_records` 全量读入内存，未验证 10 万行量级的表现 |
| **`long_secret` 的负向前瞻性能** | 未测。两个前瞻在超长无空白文本上的回溯代价未量化 |
| **同义词表的召回效果** | 仅用 5 组构造样例评估，**未在真实语料上验证** |
| **`guardrails` 草稿质量** | 正则草稿的实用率未统计（只有判别性筛选的机制性验证） |
| **`--no-redact` 的合规含义** | 未评估：使用者长期开它是否符合其组织的数据治理要求 |

---

## 四、遗留待办

1. **`load_errors` 的窗口过滤仍有重复语义**：`error_logger._ts_ok` 与 `load_errors`
   内的窗口判断各写一份。本次只集中了「读循环」，窗口判断未集中。
2. **`error_logger` 与 `self_review` 的「命令包装」仍各自实现**（`_json` / `run` 之类的
   调用约定），未集中。
3. **`_svg_bar_chart` 在 200 条数据时 bar 宽被强制为 2.0 会重叠**（纯观感，未修）。
4. **同义词表只有约 30 条**，未做真实语料召回评估。
5. 项目根残留 8 个工具脚本（`_p1.py` / `_p2.py` / `_p3.py` / `_p5.py` / `_pf3.py` / `_tw.py`
   / `_pack_skill.py` / `_verify_zip.py`），其中前 6 个用途不明，疑为历史遗留 —— 待确认后清理。

   > **【2026-09-26 处置】** 前 6 个已查明用途：均为 09-18/19 那轮的**一次性补丁**（路径函数式化 / `make_record` 收敛 / 版本历史迁移等），改动早已应用。
   > 已按 `PROJECT_ROOT_HYGIENE.md` 方案 A **归档**至 `_archive/one-shot-scripts-20260918-19/`（逐字节原样保留，6/6 MD5 一致）。
   > 归档原因：它们写死的目标路径是 `~/.workbuddy/skills/`（**陈旧副本 v1.5.0**），而 live 安装是 `~/.workbuddy-ai/skills/`（v1.7.2）——误运行会改错目录。

---

## 五、基线变化

| 指标 | 审计前 | 审计后 |
|---|---|---|
| 断言数 | 335 | **347**（+12） |
| 套件结果 | 335/335 | **347/347** |
| 版本 | `1.7.0` | **`1.7.1`** |
| 反向证明 | — | **6/6 通过**（短探针） |

**新增断言分布**：缺陷 2/6/5 → `29a`–`29f`；缺陷 1/3/4/7 → `30a`–`30f`。

---

## 六、方法论备注

本次审计再次印证了 `pre-listing-audit` 的核心命题：**「测试通过」只证明「测试恰好没覆盖到缺陷」。**

7 项缺陷全部出自**已有断言覆盖的代码**，且全部**通过了审计前的 335 条断言**。原因是那批断言
只覆盖了各自增量的正向路径，未覆盖：

- 边界字符集（缺陷 2 的 `@`）
- 反向锁的**过度收紧侧**（缺陷 6 的标识符误伤）
- 脏数据的**成片影响面**（缺陷 1/3/4/5）

其中缺陷 1 与 3 是**系统性**的（分别影响 6 个命令、8 条路径），单条断言无法发现 ——
只有逐行读 + 按「同一语义是否两处实现」追问才能发现。

**另一条自我警示**：本轮我在写 docstring 时踩中了自己在项目记忆里**已记录**的陷阱
（bash 双引号内的反引号被命令替换）。**记录过的教训不等于不再犯错** —— 纪律要落到操作习惯上
（含反引号的内容一律写脚本文件，不用 `python -c`）。
