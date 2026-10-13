# 上架前逐行审计报告

**审计目标**：`auto-error-recovery v1.9.18`

> 📌 **归档说明（版本状态）**：本轮审计对象 `v1.9.18` 属**测试版**（非上架版本）。
> 其结论已被后续 `v1.9.19` 与**正式发布版 `1.0`** 的审查覆盖，请勿当作终版依据。
> 版本状态划分详见技能包内 `CHANGELOG.md` 的「版本状态说明」与 `RELEASE.md`。

## 审计范围

- 文件数：10
- 总行数：6328
- 断言基线：213 → 224

| 文件 |
|---|
| `SKILL.md` |
| `CHANGELOG.md` |
| `scripts/aer_wrap.py` |
| `scripts/auto_fix.py` |
| `scripts/common.py` |
| `scripts/error_analyzer.py` |
| `scripts/error_logger.py` |
| `scripts/knowledge_base.py` |
| `scripts/self_review.py` |
| `test/run_all.py` |

## 反向证明覆盖

- 已修复：5 条
- 已反向证明：5 条

> ✅ 全部修复均已反向证明。

## 缺陷清单

### 1. verify 破坏性命令护栏可被引号旁路（安全，高）

状态：已修复 ｜ 已反向证明

- 现象：捕获命令 sh -c "rm -rf /tmp/x" 被判为安全，cmd_verify 会真的重跑它。
- 根因：_strip_quoted 去掉引号内容后才做破坏性匹配，而实际执行的是 shell 二次解析后的脚本。
- 复现：error_logger.py log --message '...' --cmd 'sh -c "rm -rf /tmp/x"' 后 verify，被判定可安全重跑。
- 修复：新增 _shell_reexec_reason()，检测 shell + 内联标志组合即拒绝；并保留 python -c 放行。
- 影响：确认真实缺陷可导致任意命令执行。

### 2. merge 导入静默重置 stale 状态（数据完整性，高）

状态：已修复 ｜ 已反向证明

- 现象：导入不含 status 的旧快照后，库中 stale 条目被重置为 active，stale_reason 被清空。
- 根因：_norm_entry 补齐默认值使 'k in e' 恒为真，判据问的是「键在不在」而非「导入方给没给」。
- 复现：导入无 status 字段的快照，比对导入前后 stale 条目状态。
- 修复：_norm_entry 额外返回 _provided 集合，下游改用 'k in provided' 判断是否覆盖。
- 影响：过时标记与原因被静默清除，知识库可靠性受损。

### 4. 崩溃进程遗留的锁阻塞全部写入 120 秒（可用性，高）

状态：已修复 ｜ 已反向证明

- 现象：审计中实地踩到——中断的写入留下 .aer.lock，随后连续 3 次写操作全部 10s 超时失败。
- 根因：_break_if_stale 只看 mtime 年龄 > 120s，不看持有者是否存活；pid 已在锁文件中却只用于报错文案。
- 复现：写入 pid 为不存在进程的锁文件并回拨 mtime，随后执行任意写操作，等待满 timeout 后失败。
- 修复：新增 _pid_alive，把「持有者已不存在」作为加速判据；含 Windows EINVAL(22) 平台差异处理与 30s 宽限期保护。
- 影响：死锁抢占从 120s 降到 0.16s，避免「技能突然不能用」。

### 3. merge 导入新增条目未去重（数据完整性，中）

状态：已修复 ｜ 已反向证明

- 现象：同一份导出快照重复导入，条目数逐次翻倍。
- 根因：cmd_add 有内容相似度去重，而 cmd_import 的 merge 分支只按 id 判重；id 缺失时判重完全失效。
- 复现：连续两次 import 同一无 id 快照，观察条目数量。
- 修复：merge 新增路径同样调用 find_duplicate()（阈值 0.7），命中则合并；空 id 用 next_id 补。
- 影响：知识库膨胀，检索结果被重复条目污染。

### 5. 宽限期判据零覆盖 + _env_float 让配置 0 静默失效（可测性，中）

状态：已修复 ｜ 已反向证明

- 现象：为缺陷 4 写的断言在注入缺陷后仍全绿——判据与要守对象错位；同时 AER_LOCK_GRACE_SECONDS=0 不生效。
- 根因：断言用活进程 pid，而活进程在任何实现下都不被抢占；且 RECENT_LOCK_GRACE_SECONDS 硬编码不可配。_env_float 的 'v if v > 0 else default' 把合法的 0 当非法值。
- 复现：把 age <= _lock_grace() 改成 age <= 0，套件仍全绿；设 AER_LOCK_GRACE_SECONDS=0 观察行为与默认一致。
- 修复：新增 _lock_grace() 使宽限期可配置；修正 _env_float 为 v >= 0；新增 16aa 双向断言（宽限期内不得抢占 / 过期必须抢占）。
- 影响：消除零覆盖护栏；避免配置被静默忽略导致的误判。

## 未验证项（必须诚实列出）

- 跨平台：仅在 Windows + Python 3.13.12 验证；Linux / macOS 未测（os.kill 的 errno 语义已按 POSIX 实现但未实测）。
- 并发压测：本轮未执行（历史数据为 4/8/16 并发 × 10 轮，未随包提供脚本）。
- 文档一致性断言：版本号严格倒序、被引用 references 文件是否存在——v1.9.17 提出，本轮仍未补。

## 遗留待办

- 补一组「文档一致性」断言：CHANGELOG 版本号严格倒序、SKILL.md 引用的 references 文件确实存在。
- 补 Linux/macOS 上的最小验证（至少覆盖 os.kill errno 分支与软链穿越护栏）。
- 把并发压测脚本随包提供，使「并发正确性」可复现而非仅口头声明。
