# auto-error-recovery

**自我进化引擎 · 自动错误恢复** —— 给 AI 助手用的 Skill（技能包）：出错时先记下来，
再归因、查以前的修复经验、验证修复结果，最后把经验沉淀下来。只依赖 Python 标准库，
不需要 API 密钥，不主动联网。

---

## ⚠️ 两条分支（先看这个）

本仓库有**两条互不相干的分支**，历史无共同祖先、功能方向也不同：

| 分支 | 内容 | 版本 | 断言基线 | 说明 |
|---|---|---|---|---|
| **`main`** | **qoder 线**（公开产品版） | `1.15.0` | 987 | 另含「证明链」能力：`scripts/proof_assembly.py`、`scripts/regression_proof.py`、`tools/release_restore.py` |
| **`workbuddy`** | **WorkBuddy 线**（当前开发线） | `1.11.3` | 597 | 即本文档主要描述的对象；含完整开发留痕（`_non_release/`、`.workbuddy-ai/`） |

- 两条线在 ~`1.10.x` 分叉，**不能互相 fast-forward**。
- ⚠️ **不要对 `main` 做 force push** —— 会丢掉 `1.15.x` 的提交与 `v1.15.0` 标签。
- 本地工作副本的映射：`master` → `origin/workbuddy`（已设 upstream，直接 `git push` 即推到 `workbuddy`）。

---

## 仓库里有什么

| 位置 | 用途 |
|---|---|
| [`auto-error-recovery/`](auto-error-recovery/) | 正式技能源码；入口是 [`SKILL.md`](auto-error-recovery/SKILL.md) |
| [`auto-error-recovery/scripts/`](auto-error-recovery/scripts/) | 7 个可执行脚本（`error_logger` / `knowledge_base` / `self_review` / `error_analyzer` / `auto_fix` / `aer_wrap` / `common`） |
| [`auto-error-recovery/references/`](auto-error-recovery/references/) | 方法论文档与版本说明 |
| [`auto-error-recovery/test/`](auto-error-recovery/test/) | 确定性验证套件（597 项）+ 冒烟 + A/B 装置 + 并发压测 |
| [`auto-error-recovery/CHANGELOG.md`](auto-error-recovery/CHANGELOG.md) | 版本演进（唯一权威） |
| [`auto-error-recovery/RELEASE.md`](auto-error-recovery/RELEASE.md) | 安装说明、命令速查、安全边界 |
| `_non_release/` | 开发留痕与验证装置（差分、反向证明、审计报告）—— **不进市场包** |
| `.workbuddy-ai/` | 项目记忆（跨会话约定、逐日日志）—— 项目资产 |
| `auto-error-recovery.zip` | 市场包（14 个文件的最小集） |
| `dist/` | 各版本的全源归档 ZIP（差分装置的基线来源） |

---

## 安装

### 只想使用技能

取 `auto-error-recovery.zip`（市场包，仅含 `SKILL.md` + `references/` + `scripts/` + `templates/`），
解压后把 `auto-error-recovery/` 整个目录放进技能目录即可（该目录下应直接看到 `SKILL.md`、`scripts`、
`references`、`templates`，不要多套一层）。

### 想改源码 / 跑测试

需要 **Python 3.8+** 与 **Git**（实测环境：Windows + Python 3.13）。

```bash
git clone https://github.com/zhqm82/auto-error-recovery.git
cd auto-error-recovery
git checkout workbuddy          # 本线（1.11.3 / 597）
cd auto-error-recovery
python test/run_all.py          # 确定性验证套件，应 597/597 全绿
```

不需要 `pip install`（技能零第三方依赖）。

---

## 快速开始

以下命令都在 `auto-error-recovery/` 目录里运行。

```bash
# 会话开始：汇总相关经验 / 知识盲区 / 未解决提醒（只读）
python scripts/self_review.py session-start --task-type code --keywords "本次任务关键词"

# 出错时：先记录（第一铁律：记录优先）
python scripts/error_logger.py log --type tool_error --message "错误摘要" --context "当时在做什么"

# 查经验库
python scripts/knowledge_base.py query --message "错误摘要" --top 5

# 交付前自检
python scripts/self_review.py checklist --task-type code
```

完整命令见 [`RELEASE.md`](auto-error-recovery/RELEASE.md) 与 [`SKILL.md`](auto-error-recovery/SKILL.md)。

---

## 验证

| 装置 | 命令 | 说明 |
|---|---|---|
| 主套件 | `python test/run_all.py` | **597 项**确定性断言（契约锁） |
| 冒烟 | `python test/smoke.py` | 约 3 秒，关键路径（**不是**交付闸门） |
| 差分 | `python -B _non_release/_diff_check.py` | 上一个发布版 vs 当前，41 条 CLI 逐字节比对 |
| 打包合规 | `python _pack_skill.py && python _verify_zip.py` | 市场包 25 项合规 |

---

## 许可证

[MIT](auto-error-recovery/LICENSE.txt)
