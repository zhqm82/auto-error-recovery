# qoder 分叉技能分析报告（2026-10-08）

> **分析对象**：`C:\Users\steven\Desktop\qoder auto-error-recovery`（**v1.7.8**）
> **分析方式**：**只读**（约定例外 2）。未执行对方任何脚本、未向对方目录写入任何内容。
> **零改动验证**：基线 **1358 文件 / 46,282,385 字节**（taken_at 2026-10-08T08:06:49）
> → 复核见本报告末尾。
> **本报告只落在我们工作目录内**（`_non_release/`）。
>
> **上次分析**：2026-10-03（对方 v1.7.5）→ `QODER_SKILL_ANALYSIS_2026-10-03.md`。
> 5 天内对方走了**三轮**（v1.7.6 / v1.7.7 / v1.7.8），而我们同期从 v1.9.0 推进到 **v1.9.3**。

---

## 0. 一句话结论

对方这三轮里有**两轮是直接冲我们来的**：**v1.7.7 是对照「上游 WorkBuddy v1.9.1–v1.9.3」（即我们的版本）的移植轮**，
**v1.7.8 是接续其透镜的自有审计**。本轮分析**实证确认了我们代码里的 4 条真缺陷**
（其中 1 条是**我在 v1.9.3 引入的**），并拿到 1 份**可直接复用的设计**（`JsonArgumentParser`）。

---

## 1. 对方现状概览

| 维度 | 对方（v1.7.8） | 我们（v1.9.3） |
|---|---|---|
| 交付包文件数 | 19 | **20** |
| 断言基线 | **728** | **430** |
| 版本控制 | git（含 `_archive/` 272 文件） | 无 |
| 打包脚本 | **不常驻**（用完即删） | **常驻** |
| `.workbuddy-ai/` | `.gitignore` **排除** | **项目资产** |
| 行尾 | 全 LF（`.gitattributes` 钉死） | CRLF×3 + LF 其余 |
| 旁路载体回收 | **有 `error_logger.py reclaim`** | **无**（仅文档声明） |
| 读侧静默点名接线 | **26 处 payload / 19 组合**（结构登记表 352 看守） | **仅 stderr**（payload 未接） |

### 近三轮主题

| 轮次 | 版本 | 主题 |
|---|---|---|
| 第 14 轮 | v1.7.6 | 临时产物与**回收面**（`reclaim` 命令 + 数据目录账面 + 外发义务） |
| 第 15 轮 | — | **裁决轮**：对照上游 WorkBuddy v1.9.1–v1.9.3（**即我们**），只出四分类表不动代码 |
| **第 16 轮** | **v1.7.7** | **移植落地轮**：把那张表落进代码（②×2 移植、③×3 转断言、①×9 不搬、④×1 分歧） |
| **第 17 轮** | **v1.7.8** | 自有审计：**读侧静默家族的「另一半」** + 「同一语义两处实现」的残留 |

---

## 2. ⭐ 实证确认：我们代码里的 4 条真缺陷

> 方法：读对方 docstring/CHANGELOG 的主张 → **在我们自己的代码上确定性构造复现**。
> 核查脚本：`_non_release/_xcheck_qoder_178.py`（可复跑）。

### 缺陷 ①〔correctness〕**同一事实两个答案** —— 路径提取判据有两份实现

**对方 F1**：`error_analyzer` 与 `error_logger` 各有一份提取正则 → 同一条报错在两个命令里落到不同名字。

**我们实测**（同一条 `--message`）：

| 命令 | 输出 |
|---|---|
| `error_analyzer.py analyze` | `key_info.file = **'/main.py'**` ← **在空格处截断，错** |
| `error_logger.py hotspots` | `top_files[0].key = **'/home/user/my project/main.py'**` ← 正确 |

```
--message "FileNotFoundError: [Errno 2] No such file or directory: '/home/user/my project/main.py'"
```

**根因**：`error_analyzer.extract_key_info` 用的是**朴素正则**
`([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)`；而 `error_logger._extract_file` 有**引号优先 + URL 剥离 + 前缀回退**
三件套——那是 **v1.0.0 的 P1-2 修复**，但**只落在 `error_logger` 一家**。

这正是本仓库 MEMORY 里记的缺陷类「**同一语义两处实现、然后各自漂移**」——**第七次复发**。
对方的结构锁形态值得抄：判据本体只留 `common.py` 一份、两家改**薄委托**，
且结构锁**自己也要被证明不是空转**（名字表清空即红）。

### 缺陷 ②〔correctness〕**账面说谎**：`archive` 回滚失败仍报 `rolled_back: true`

**对方 F7**：「回滚失败却报 `rolled_back:true`，用户按账面下一步就是二次损坏」。

**我们的代码**（`error_logger.py`）：
```python
    except OSError as e:
        try:
            _atomic_write_lines(archive_log_path(), existing)   # 回滚
        except OSError:
            pass                                                # ← 回滚失败被吞
        print(json.dumps({"ok": False,
                          "error": f"收缩主日志失败，已回滚归档到原状：{e}",
                          "rolled_back": True, ...}))            # ← 无条件报 true
```

**实测**（mock 让归档回滚那一次也失败）：
```json
{"ok": false, "error": "收缩主日志失败，已回滚归档到原状：[Errno 28] No space left on device",
 "rolled_back": true}
```
**回滚并未成功，账面却说已回滚。** 对方的修法：失败分支必须带 `rollback_error`，
成功分支不许恒报错，**两侧分支各 monkey-patch 强制命中**。

### 缺陷 ③〔availability〕`rotate_reports` 的 `getmtime` 未捕获 → **整个轮转崩**

**对方 F4**：「这次读不到 mtime」被排成「这份最旧」→ 轮转删掉的正是最新那一份。
**我们比对方更糟**：

```python
files.sort(key=lambda f: os.path.getmtime(os.path.join(reports_dir(), f)), reverse=True)
```

**实测**（让其中一份的 `getmtime` 抛 `OSError(13)`）：**直接抛 `PermissionError`**，
整个 `report --keep` 崩掉——**不是删错，是崩**。

对方的三档分法值得抄：**消失（诚实的零）／非普通文件（点名形态）／读不了（点名错误名）**。

### 缺陷 ④〔correctness〕**argparse 用法错误落 0 字节 stdout** —— 我们从未修，且我 v1.9.3 又踩了一次

**对方的 v1.6.6 就修了这条**（`JsonArgumentParser`），**我们至今未修**。实测：

| 情形 | 我们的行为 | 评价 |
|---|---|---|
| `query --limit -1`（**既有先例**） | `rc=0` + stdout `{"ok":false,"error":"--limit 不能为负数","hint":...}` | ✅ 结构化 JSON |
| `query --limit abc`（**更早就有**） | `rc=2` + stdout **0 字节** | ❌ 破「stdout 只有 JSON」契约 |
| `query --top -1`（**我在 v1.9.3 引入**） | `rc=2` + stdout **0 字节** | ❌ 同上 |

**我 v1.9.3 的失误**：我用 `common.nonneg_int` 作 argparse 的 `type=` 校验器，
把负数拒在**解析期**（rc=2 + usage 走 stderr）。而本仓库既有的同类先例
（`--limit` 负数）走的是**结构化 JSON**。**同一类问题两种出口** —— 这正是我这一轮在修的那类毛病。

**对方 ④ 有意分歧（不采纳我们的做法）**，理由值得完整引用：

> 我方维持 v1.5.3 立下的「stdout 只有 JSON」硬契约，拒绝也返回 `{"ok": false, ...}`。
> 照上游改具体让谁不可用：按「读 stdout 的 JSON 判 `ok`」写逻辑的上层代理与脚本——
> 一个用户拼错的 `--top -1` 会从「参数被拒」放大成「集成侧解析失败」。

**这是对我们 v1.9.3 的实质性反对意见，我认同它。**

---

## 3. ⭐ 可直接复用：`JsonArgumentParser`（一份设计解决两个问题）

**对方的解法**（`common.py`）：覆写 argparse 的 `error()`——

```python
class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({
            "ok": False, "error_type": "usage_error", "error": message,
            "script": os.path.basename(sys.argv[0] or ""),
            "action": "参数用法见 --help；stdout 保持 JSON 形态，是为了调用方能无条件解析结果。",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)          # 仍 rc=2
```

**为什么这是正解**：
- **同时满足两条契约**：stdout 恒为带 `ok` 的合法 JSON（v1.5.3）**且** rc≠0（shell/CI 能捕获）；
- **子解析器经 `parser_class = type(self)` 自动继承** —— **一处覆写、全部子命令生效**，
  不需要在 9 个命令里各写一遍；
- `--help` 不受影响（人类可读出口仍走 argparse 原样 + rc 0）。

**对我们意味着**：这**一次性解决缺陷 ④ 的两半**——
既修掉我们从未修的老缺陷（`--limit abc` 零字节），又让我的 `type=nonneg_int` 落回自家口径。
**建议直接复用（改造为我们的字段风格）**，并保留 `nonneg_int` 的负数校验（它本身是对的）。

---

## 4. 需改造后借鉴

| # | 对方做法 | 我们的改造点 |
|---|---|---|
| **M1** | **读侧静默的完整接线**：`note_read_failure` / `read_failure_flags` 一对单一出口，**26 处 payload 调用点、19 个 (脚本, 命令) 组合**，由结构登记表逐名看守 | 这正是我们 v1.9.3 明确登记为「未完成」的那一项。对方给出了现成设计。**但要注意他们的 F10**：点名只进 stdout 不够——`report --output` 落的 **md/html/json 三份要发出去的文件也必须自证**，否则读报告的人会据「总记录：0」下「今天没有错误」的结论 |
| **M2** | **写侧脏记录类级普查**：5 种脏日志现场（junk 行 / JSON 数组 / 字段缺失 / GBK 字节 / **一条 18 个字段全填错类型**的记录）× 8 条会改日志的命令 | 我们的 `44h` 只用了**1 种**形态（部分脏）。且他们指出一个我们没覆盖的形态：**「被命令点名的那一条自己就是脏的」**（`resolve --id` 找到的第一条就是它） |
| **M3** | **`tokenize_for_match` 收口 = 委托，不是再抄一遍守卫**；并由**结构闸禁止它自带第二份守卫** | **这直接批评我们的 v1.9.2 修法**：我们给 `tokenize_for_match` **又加了一遍** `isinstance` 守卫——正是「同一语义两处实现」。应改为委托（把 `lower()` 挪到受守卫的位置），并加结构闸 |
| **M4** | **留证器自己不许静默丢证据**：读不出 → 退回无条件追加；**追加失败 → 逐项点名并报数** | 我们 v1.9.2 只修了**「读失败」那一半**；`quarantine_corrupt_line` 的**追加失败仍是 `except OSError: pass`**。这一半要补 |
| **M5** | **数据目录盘点分档**：消失（诚实的零）／非普通文件（点名形态）／读不了（点名错误名）；且**命名范围闸放在判形态之前**（否则每次盘点都把 `reports/` 目录自己报成告警——「每次都有的告警」等于没有告警） | 我们若要建 `reclaim`，这是现成的分档口径 |
| **M6** | **归档计数 `-1` 一名两义**（「确实没有」与「这次不能当真」）→ 0 与键缺席分开 | 检查我们的 `stats.archived_total` 是否有同类语义折叠 |

---

## 5. 维持不变（我们的裁决）

| 项 | 对方 | 我们 | 裁决 |
|---|---|---|---|
| **打包脚本** | 用完即删 | **常驻** | **维持我们**（对方「市场包结构未定义 `tools/`」的理由不成立——项目根文件本来就不进包） |
| **`.workbuddy-ai/`** | gitignore 排除 | **项目资产** | **维持我们** |
| **`python -S`** | 拒绝移植（−1.2%） | **采纳**（−57.6% / −37.5% 实测） | **维持我们**（已实测证伪对方结论） |
| **非 UTF-8 导入源** | 容错 + 点名 | 容错 + 点名 | **已收敛** ✅ |
| **`args.X or N` 禁形闸** | 360/360r | `45e` | **独立收敛**（同一轮各自加上，此前都「已修但没有闸」） |

### ⚠️ 一条我们应**改判**的（对方 ④）

**非法/负数参数的拒绝出口**：我们 v1.9.3 用 argparse `type=`（rc=2 + 0 字节 stdout），
对方维持「stdout 只有 JSON」。**本轮实证支持对方**——我们自己更早的 `--limit` 先例就是结构化 JSON，
我的做法制造了同类问题的两种出口。**建议改判：采纳 `JsonArgumentParser`，保留 `nonneg_int` 的校验。**

---

## 6. 潜在冲突

| # | 冲突 | 状态 |
|---|---|---|
| 1 | **拒绝出口形态**（JSON vs usage） | **本轮新增**，见 §5 改判建议 |
| 2 | 载体表 vs 整条递归扫描 | 未变（待裁决）。对方 v1.7.8 仍在往「收成单一出口 + 结构锁」方向走，**与我们的路线同向** |
| 3 | 行尾 / 打包脚本 / `.workbuddy-ai/` | 未变，各自自洽 |
| 4 | `reclaim` 命令 | 对方有、我们无（我们只在文档里声明「无回收命令」） |

---

## 7. 可落地建议（按优先级）

### P0 —— 真缺陷，已实证
1. **引入 `JsonArgumentParser`**（复用对方设计）：修掉 argparse 用法错误落 0 字节 stdout，
   同时把我 v1.9.3 的负数拒绝落回「stdout 只有 JSON」口径。
   **配双向锁**：正向（`--top -1` / `--limit abc` 必须 stdout 有带 `ok` 的 JSON）；
   反向（`--help` 仍走 argparse 原样 + rc 0）。
2. **`archive` 回滚失败必须带 `rollback_error`，成功分支不许恒报错**（对方 F7）。
   两侧分支**各 monkey-patch 强制命中**。
3. **`rotate_reports` 的 mtime 读不到必须分档**（消失／非普通文件／读不了），不得让整个轮转崩。

### P1 —— 结构性
4. **路径提取判据收进 `common.py` 一份**，`error_analyzer` 与 `error_logger` 改薄委托；
   结构锁**自己也要被证明不是空转**（名字表清空即红）。
5. **`quarantine_corrupt_line` 的追加失败逐项点名**（补 v1.9.2 未修的那一半）。
6. **`read_failure_note()` 接线**：参照对方的 `note_read_failure` / `read_failure_flags` +
   结构登记表；**并注意 F10——要同时进 `report --output` 的正文**。
7. **`tokenize_for_match` 改为委托**，加结构闸禁止第二份守卫。

### P2 —— 工程
8. 写侧脏记录普查扩到 5 种形态 + 「被点名那条自己就是脏的」形态（扩 `44h`）。
9. `reclaim` 命令（对方 v1.7.6 有完整设计可参照）。

---

## 8. 未验证项（诚实登记）

| 项 | 状态 |
|---|---|
| 对方 728 断言是否全绿 | **未运行**（约定：只读、不执行对方脚本） |
| 对方 v1.7.8 的 8 条实锤逐条复核 | **未做**（本轮聚焦「与我们重叠」的部分） |
| 对方 `reclaim` 命令的行为 | **未实测**（只读了它的 CHANGELOG 描述） |
| 对方变异电池 23/23 的自陈 | **未复核** |
| 我们其余「同一语义两处实现」候选 | **已扫**（见下方补充）：跨文件重复的正则字面量**恰好只有缺陷 ① 那一条**；跨文件重复的数值阈值 **0 处** |

### 补充：同类扫描结果（本轮新做）

对 `scripts/*.py` 做了两项机械扫描：

- **跨文件重复的正则字面量（长度 ≥12）**：命中 **1 条** ——
  `([A-Za-z]:[\\/][^\s:]+\.\w+|/[^\s:]+\.\w+)`，出现在 `error_analyzer.py` 与 `error_logger.py`。
  **就是缺陷 ① 本身**，且是唯一一条 → 修复范围可界定、风险可控。
- **跨文件重复的数值阈值**：**0 处**（`STALE_DAYS` / `LOCK_*` / `RECENT_LOCK_GRACE_SECONDS` / `DECAY_HALF_LIFE_DAYS`
  全在 `common.py`；`aer_wrap.py` 的 `DEFAULT_TIMEOUT` / `MAX_MSG_LEN` 是该模块自有语义，不构成漂移）。

> 结论：对方 F1 所提示的「同一语义两处实现」在我们这里**只剩 1 个实例**，且机械扫描能把它扫出来——说明这一类已接近收敛。
