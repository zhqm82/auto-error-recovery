# P5 评估：qoder 线的「证明链」要不要移植到本线？

日期：2026-12-28　对象：`qoder auto-error-recovery`（1.15.1）→ 本线 `auto-error-recovery`（1.11.3）
结论：**不整体移植**。只取两条思想，且都已在别处落地。

---

## 1. qoder 证明链由什么组成（实测）

| 文件 | 行数 | 作用 |
|---|---:|---|
| `scripts/proof_assembly.py` | 2,223 | 组装 / 差异 / 批量核验 / 只读索引修复证明（`assemble` / `diff` / `verify` / `audit` / `index`） |
| `scripts/regression_proof.py` | 856 | 修复证明**资格检查**（`check` / `capture`），40+ 条 refusal code |
| `tools/release_restore.py` | 934 | 发布包还原 |
| **合计** | **4,013** | 占 qoder 全部脚本 14,309 行的 **28%** |

配套：`SKILL.md` §47–§52 共 6 节说明；`test/run_all.py` 18,248 行 / 970 条断言，其中命名带 47–52 的约 18 条。

对照本线：脚本 8,202 行、`test/run_all.py` 8,186 行 / 597 条断言、市场包 535 KB
（qoder 全源包 1.04 MB）。

## 2. 为什么不移植

1. **定位不同。** 它面向**审计/合规级证据核验**：`proof.json` 要有 schema、
   补丁/夹具/产物的 sha256、hermetic 环境声明、pre/post/reverse 三段结果、
   40+ 个拒绝码。本线定位是日常开发流里的「错误捕获 → 归因 → 经验库 → 交付前自检」，
   用户要的是「这个修复真的被验证过」，不是「给别人签一份可核验的证据包」。
2. **成本压在已经最重的地方。** +4,013 行代码、+6 节文档、+十几条断言；
   本线套件已 90s / 370 次子进程，CI 70s，再叠一个 schema 校验子系统只会更慢。
3. **两线无共同祖先，`common.py` 已分叉**（qoder 多了 `sanitize_nonfinite` 等）。
   整体搬运不是复制文件，而是重做一次合并 + 重新做反向证明。
4. **思想层本线已有等价物**，见下节。

## 3. 已经取到的两条思想（不搬代码也能落地）

| qoder 的做法 | 本线的等价物 |
|---|---|
| 「修复证明」= 红→绿→反向再红，且要留下可核对的痕迹 | `verification-discipline` 的**反向证明纪律**（`negative_proof.py` 四步式、`mutation_battery.py` 变异电池、锚点命中数 + md5 独立比对）。本轮把最新踩到的四条盲区补进该技能（v1.2.0 → **v1.3.0**） |
| 「修复到底有没有效」要有量化指标（假修复率 / 知识库杠杆） | 本线 `error_logger.py metrics` 已有 `repeat_rate` / `regression_rate`（假修复率）/ `mttr_hours` / `kb_leverage`，`self_review.py trend` 有趋势对比 |

## 4. 如果将来确实需要「可核验证据」

**最小可行形态**（不要一次上全家桶）：只做一条**只读**命令 ——
`proof check --manifest <file.json>`：核对清单里声明的「红→绿→反向」三份证据文件
是否存在、sha256 是否匹配、时间顺序是否成立；不做 schema 家族、不做组装、不做索引。
先只服务一个场景（给某条 KB 条目挂一份修复证据），有第二个真实需求再扩展。

判据：**新命令必须自带断言 + 反向证明**，否则等于给自己加一个装饰品。

## 5. 复查方式

```bash
wc -l "C:/Users/steven/Desktop/qoder auto-error-recovery/auto-error-recovery/scripts/"{proof_assembly,regression_proof}.py
wc -l auto-error-recovery/scripts/*.py auto-error-recovery/test/run_all.py
grep -n "proof_assembly\|regression_proof" "C:/Users/steven/Desktop/qoder auto-error-recovery/auto-error-recovery/SKILL.md"
```
