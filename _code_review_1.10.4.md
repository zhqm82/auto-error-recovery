# auto-error-recovery v1.10.4 · 逐文件逐行代码审查报告

> 审查日期：2026-10-13　｜　对象：`Desktop\auto-error-recovery\auto-error-recovery\`（v1.10.4〔正式版〕）
> 方法：运行时代码 **7,484 行全文精读**（无 Grep 抽查），全部 P0/P1 经**独立实跑复现**。
> 性质：只读审查，**未修改任何被审文件**。

---

## 0. 覆盖声明（先说读了多少）

| 文件 | 行数 | 覆盖 | 方式 |
|---|---|---|---|
| `scripts/common.py` | 2,129 | **100%** | Read 分两次全覆盖 |
| `scripts/error_logger.py` | 1,610 | **100%** | Read 分两次全覆盖 |
| `scripts/knowledge_base.py` | 1,204 | **100%** | Read 单次全覆盖 |
| `scripts/self_review.py` | 1,583 | **100%** | Read 单次全覆盖 |
| `scripts/error_analyzer.py` | 429 | **100%** | Read 单次全覆盖 |
| `scripts/auto_fix.py` | 275 | **100%** | Read 全覆盖 |
| `scripts/aer_wrap.py` | 159 | **100%** | Read 全覆盖 |
| `templates/report.html` | 95 | **100%** | Read 全覆盖 |
| **运行时代码合计** | **7,484** | **100%** | — |

**未覆盖范围（显式声明，不冒充覆盖率）**：`test/`（7,776 行测试代码）、`CHANGELOG.md`（3,439 行）、`RELEASE.md`、`SKILL.md`、`references/`（889 行）——本轮聚焦运行时代码的运行时缺陷，测试与文档未纳入本次逐行审查。

**发现统计**：共 **81 条** —— **P0 × 9 / P1 × 12 / P2 × 25 / P3 × 35**。

---

## 1. P0 —— 必须立刻修（9 条）

### 1.1 安全护栏被绕过（6 条，同一根因）

**我已用隔离数据目录对真实代码独立实测，全部确认 ALLOWED（即真的会被执行）。**

| # | 位置 | 绕过写法 | 实测 |
|---|---|---|---|
| P0-1a | `error_logger.py:822-827` | `rm -r -f /tmp/build` | **ALLOWED** ❌ |
| P0-1b | 同上 | `rm -fr /tmp/x` | **ALLOWED** ❌ |
| P0-2 | `error_logger.py:846` | `sh -lc "rm -rf /x"` | **ALLOWED** ❌ |
| P0-3 | `error_logger.py:839-842` | `tcsh -c "rm -rf /x"` / `ash -c` | **ALLOWED** ❌ |
| P0-4 | `error_logger.py:944-948` | `sudo sqlite3 db.sqlite "drop table t"` | **ALLOWED** ❌ |
| P0-5 | `error_logger.py:846` | `powershell -EncodedCommand <base64>` | **ALLOWED** ❌ |

对照组全部**正确拦截**（说明护栏本身在工作，只是漏了形态）：`rm -rf /` ✅ BLOCKED、`sh -c "rm -rf /x"` ✅ BLOCKED、`sqlite3 db.sqlite "drop table t"` ✅ BLOCKED；引号感知也正常：`git commit -m "rm -rf /"` ✅ ALLOWED（符合设计）。

**根因（这是本次审查最重要的结论）**：护栏用的是**「枚举已知危险写法」**，而不是**「识别危险能力」**。所以永远在打地鼠——
- v1.9.18 堵了裸 `sh -c` → 漏了 `-lc`/`-ic`（`P0-2`）
- v1.9.19 堵了裸 `sqlite3` 位置参数 → 漏了 `sudo`/`env` 前缀（`P0-4`）
- `git push --force` 写对了，但 `git push -f` 漏判；`dd if=` 匹配了，但真正写盘的 `dd of=` 没匹配

**修复建议**（不要继续加正则）：
```python
# 1) rm：改为「rm + 任意顺序的递归+强制」能力判定
r"\brm\b(?=[^\n]*\s-{1,2}(?:r\b|recursive))(?=[^\n]*\s-{1,2}(?:f\b|force))"
# 2) shell 内联开关：前缀语义而非全等（覆盖 -c/-lc/-ic）
r"^-[a-zA-Z]*c$"
#    并补 -e/-enc/-encodedcommand（Windows 主战场，base64 对护栏完全不可见）
# 3) shell 名：改为 prog.endswith("sh") 的否定式判定，停止白名单枚举
# 4) sudo/env 前缀：把 _shell_reexec_reason 已有的「剥前缀」提为共用函数，两处共用
```
**并补一组穷举断言**：本机 shell 家族 × 危险短选项组合，逐条实测「必须 BLOCKED」，而不是只测 `rm -rf` 一个正例。

### 1.2 知识库被静默清空（3 条）

**P0-6｜`import --mode replace` 遇空/异 schema 输入即清空整个知识库**（已实测确认）
- 位置：`knowledge_base.py:938-963`（判据 `:941`，落盘 `:958-960`）
- 实测：库中有 `kb_0001` → 导入 `{"kb_version":2,"note":"..."}`（**无 `entries` 键**）→ `doc.get("entries",[])` 静默回落 `[]` → 输出 `{"ok":true,"mode":"replace","count":0}` → **total_entries 归 0，无 `.corrupt` 备份、无 stderr 告警、rc=0**。仅含表头的 CSV 同理。
- 修复：`"entries" not in doc` 时显式报错；`clean` 为空且库非空时要求 `--force`；replace 前无条件 `backup_corrupt()`。

**P0-7｜`prune` 覆盖人工写入的 `stale_reason` / `stale_at`**
- 位置：`knowledge_base.py:671-680`（缺 `if entry.get("status")=="stale": continue` 守卫）
- 修复：循环内加该守卫，保留首次标记的历史。

**P0-8｜CSV merge 导入用「空单元格」冒充「提供了字段」，把人工标记 stale 的条目复活**
- 位置：`knowledge_base.py:865` + `:989-992`。`DictReader` 对空单元格给 `""`，而 `"" is not None` 为真 → `status` 被覆盖为空 → `load_kb` 规范化为 `"active"` → **条目复活**。
- 修复：`provided` 判定改为 `raw(k) not in (None, "")`（计数字段 `0` 需保留，故不能统一 falsy 判定）。

---

## 2. P1 —— 特定输入下未捕获异常 / 错误业务结果（12 条，摘要）

| # | 位置 | 问题 |
|---|---|---|
| P1-1 | `common.py:810-812` | `sanitize_unencodable` 替换字符实为 `?`（编码方向）而非 U+FFFD → 计数恒 0，**告警永不触发**，且文本被静默改写成语义歧义的 `?` |
| P1-2 | `common.py:1557` | `relpath` 遇**跨盘符绝对路径**抛未捕获 `ValueError`；`:1627` 专为该场景写的「跨盘符」文案永远执行不到 → **安全闸门自己变成崩溃点**（Windows 特有） |
| P1-3 | `common.py:626-627` | `Authorization: Basic <base64>` 只掩掉 `Basic` 一词，**base64 凭据原样落盘并会被 export/report 主动导出** |
| P1-4 | `error_logger.py:378` | `duplicate_of` 裸取 `dup["id"]` → 脏记录缺 `id` 时 `KeyError`，且崩溃发生在**写盘之前 → 这次错误根本没被记录** |
| P1-5 | `aer_wrap.py:128` ↔ `error_logger.py:1036` | `shlex.join` 与 `shlex.split(posix=False)` 约定不一致，**参数含单引号时 verify 重跑的是另一条命令** → exit 0 后自动 resolve 成假的「已修复」 |
| P1-6 | `error_logger.py:1139-1151` | `cmd_verify` 不检查 resolve 子进程 returncode，stderr 被 `capture_output` 吞掉；顶层仍打 `ok:true` |
| P1-7 | `knowledge_base.py:148` → `:74` | `entries` 为标量（如 `5`）时 `_normalize_entries` 抛 `TypeError` → **9 个命令全部崩溃**（缺 `isinstance(list)` 校验） |
| P1-8 | `error_analyzer.py:174-177` | 自定义规则 `regex` 为非字符串时抛 `TypeError`（`except` 只接 `re.error`）→ classify/analyze 崩溃 |
| P1-9 | `error_analyzer.py:164` | 规则文件为 GBK/BOM 时 `except (OSError,ValueError)` → `return []`，**用户全部自定义规则静默消失，零提示** |
| P1-10 | `self_review.py:684`→`:591` | `_validate_guardrail` 未归一 `samples`，脏 `message` → `TypeError` 裸栈，**stdout 为空，违反 JSON 契约** |
| P1-11 | `self_review.py:212` | `--days` 极大值 → `timedelta` 抛 `OverflowError` 裸栈，**5 个命令同时崩**（`nonneg_int` 只校验负数不校验上限） |
| P1-12 | `auto_fix.py:240`→`:127` | 透传脏 `key_info.file`（如 `123`）→ `os.path.dirname` 抛 `TypeError` 裸栈。讽刺的是 `safe_package_name`/`safe_create_dir_target` 内部都自保了，**唯独调用点裸取** |

---

## 3. P2 —— 边界异常行为（25 条，按主题归并）

**知识库（9 条）**：`preflight --min-score 0` 把零相关条目全计命中，**绕过「浏览不计命中」铁律**（`query` 侧已用 `counted = bool(min_score) and min_score>0` 堵住，`preflight` 侧漏了）｜`add --tags "disk,"` 产生空标签 → `"" in msg` 恒真 → **无条件 +0.1 分污染排序**｜`csv.DictReader(text.splitlines())` 静默吞掉字段内换行 → **CSV 往返丢数据**（含 `\x0b`/`\u2028` 还会凭空多条目）｜CSV 标签用 `|` 分隔不可逆｜`prune --min-hits` 实际是 `<=` 而 help 写「低于」｜`kb_orphan_NNNN` id 由列表位置决定，重排即漂移 → **`resolve` 回填会指向错误条目**｜`error_code` 正则在 IGNORECASE 下匹配任意 `e`+2字母词（`echo`/`evaluating`/`errno`），**真正的退出码被系统性遮蔽**｜`infer_root_cause` 的 `removed`/`no longer` 子串匹配排在最前，劫持分类｜`MemoryError` 规则的裸 `Killed` 过宽且 priority 3 压过 `nonzero_exit` 4。

**报告与自检（4 条）**：报告正文丢弃 `SEVERITY_ORDER` 之外的严重度 → **`blocker`/`info` 在 md/HTML 中彻底消失而 json 中还在，三格式不一致**｜`guardrails-*.md` 永不参与轮转 → `--keep` 账实不符、目录无界增长｜`improvement-plan` 空数据文案硬编码「近30天」与实际 `days` 矛盾｜`_load_kb_entries` 降级分支不补 `status`/`error_type` → **同一份库两条路径给出不同盲区**。

**锁与并发（4 条）**：原子写用**固定 `.tmp` 文件名** → 并发写会发布出损坏的目标文件｜`os.write` 失败留下**无人负责的孤儿锁** → 全目录写入阻塞 120 秒｜`touch_lock` 刷新的是「当前 `data_dir()` 算出的锁」而非实际持有的那把（改过 `AER_DATA_DIR` 即失效 → **互斥静默失效**）｜`_break_if_stale` 无条件按 mtime 抢占，正确性依赖每个调用点自觉插心跳。

**数据安全（3 条）**：`backup_corrupt` **先删旧现场再改名** → 改名失败时上一份损坏证据被永久销毁（应改 `os.replace` 一步覆盖）｜`success_rate` 单一出口不做归一 → 脏计数 `TypeError`｜`compute_metrics` 用**裸真值**读 `kb_adopted`（同文件已有 `as_bool` 却没用）→ `"false"` 被当真 → **杠杆结论反向**。

**CSV/编码（3 条）**：`add --tags` 空串｜sidecar 用裸 `utf-8` 读去重索引 → 带 BOM 时坏行**无限重复追加**｜`data_dir_evidence` 的「消失=诚实的零」档实际不可达 → 竞态删除被误报成「不是普通文件」。

**其他（2 条）**：`reclaim --category` 重复给出时前值被静默丢弃｜业务失败一律 `rc=0`，与文件自述的 rc 纪律不一致（`--limit -1` 已修，同缺陷在其余路径仍在）。

---

## 4. P3 —— 质量隐患（35 条，摘要）

`except Exception` 死代码｜`_env_float` 接受 `inf` 可把写锁变无限等待｜`commonpath` 返回值大小写敏感比较 → Windows 误拒合法目标｜`PACKAGE_NAME_RE` 用 `$` 而非 `\Z`（当前靠 `.strip()` 兜住）｜`_READ_FAILURE` 粘性且不区分文件 → 一次失败永久污染后续报告｜`ensure_dir()` 不建 `reports/` 子目录｜原子写 `except` 不覆盖 `KeyboardInterrupt` → Ctrl+C 留半成品｜`json.loads` 接受 `NaN` → **导出的是非标准 JSON，下游 Go/Rust/JS 解析直接报错**｜`redact_record` 对字符串型 `redact_rules` 静默丢弃｜`quarantine_corrupt_line` 未归一类型 → `TypeError` 击穿读路径｜`_archived_count` 注释宣称 O(1) 实为全文件读入｜`cmd_reclaim` 循环内反复构造 `set()` → O(n²)｜`aer_wrap --root-cause` 无 `choices` → 绕过受控枚举｜`fix_missing_file` 三条返回分支键集合不一致，且「父目录已存在」报 `success:True` 语义误导｜`fix_missing_module` 的 `except ImportError` 过窄｜`session-start` 无 `@locked` 却执行写库｜`all_matches` 会出现重复 category｜`auto_fixable` 字符串 `"false"` 被当真值｜自定义规则 `priority` 有 `isinstance` 校验而 `regex`/`auto_fixable` 没有（同一函数两套标准）。

**同时明确报告 2 项「无问题」**（主动核查后如实说明，不凑数）：
- `templates/report.html` 的 23 个占位符与填充代码**完全配对**，无缺失无多余。
- HTML 转义**有效**：`onerror=alert(1)` 命中是因为落在 `esc()` 后的文本节点内，`<`/`>` 已替换为实体，**不构成 XSS**。

---

## 5. 安全红线核查结论

| 红线 | 结论 |
|---|---|
| 未经确认执行破坏性/不可逆操作 | **未发现**。`--yes` 缺失时 `fix_missing_module` 只返回建议、`executed:False`，**不进入 `subprocess.run`**；`fix_missing_file` 仅 `makedirs`（可逆）且经 `safe_create_dir_target` 限定在 root 内 |
| `eval` / `exec` | **全库无** |
| 动态导入用户提供的模块名 | **存在但已论证**：`auto_fix.py:92` `importlib.import_module`，包名已过 `safe_package_name` 且需 `--yes`，文件内已列为已知取舍 L-1 —— 判定为**已披露的设计权衡**，但它是全项目风险最高的单点 |
| 字符串拼命令 | **未发现**。全部 argv 列表、无 `shell=True` |
| 路径遍历 | **已防护**，逐段 `readlink` 解软链 + `commonpath` 双重判定 |

⚠️ **但护栏本身有 6 个 P0 缺口**（第 1.1 节）—— 护栏的**设计意图**是安全的，**实现**漏了 6 种形态。

---

## 6. 修复优先级建议

| 顺序 | 内容 | 理由 |
|---|---|---|
| **第一批** | 6 个护栏 P0 + `backup_corrupt` 的 `os.replace` | 安全底线；且护栏是本技能的**核心卖点**，漏 6 种形态直接影响「优于裸模型」的立论 |
| **第二批** | 3 个数据丢失 P0（import replace / prune / CSV 空单元格） | 静默损坏有效数据，用户不可逆损失 |
| **第三批** | 12 个 P1 | 特定输入裸栈 + JSON 契约破裂 |
| **第四批** | `preflight --min-score` 与 `add --tags` 两个 P2 | 分别违反「浏览不计命中」铁律与污染排序，是**功能性**而非健壮性问题 |

**流程建议**：这批问题暴露出护栏测试只测了「正例」。建议在 `test/run_all.py` 增加一组**穷举断言矩阵**（shell 家族 × 短选项组合 × 前缀包装 × SQL 客户端），每条都必须 BLOCKED —— 否则修完这 6 个还会漏下一个。
