# Auto Error Recovery

**自我进化引擎 · 自动错误恢复**，当前版本 **1.15.0**。

它是一个给 AI 助手用的 Skill（技能包）：出错时先记下来，再分析原因、查询以前的修复经验、验证修复结果，最后把经验留下来。它只依赖 Python 标准库，不需要 API 密钥，也不会主动联网。

适合需要连续处理很多任务、希望“同一个错误不要反复犯”的开发和自动化场景。

## 仓库里有什么

| 位置 | 用途 |
|---|---|
| [`auto-error-recovery/`](auto-error-recovery/) | 正式技能源码；入口是 [`SKILL.md`](auto-error-recovery/SKILL.md) |
| [`auto-error-recovery/RELEASE.md`](auto-error-recovery/RELEASE.md) | 完整安装说明、命令速查、安全边界和发布记录 |
| [`auto-error-recovery/test/`](auto-error-recovery/test/) | 主回归、恢复检查和并发测试 |
| [`auto-error-recovery/tools/`](auto-error-recovery/tools/) | 发布证明恢复检查工具，只在源码包中提供 |
| [`dist/`](dist/) | 已打好的两个发布 ZIP |
| [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | Windows 自动测试流程 |

## 安装

### 只想使用技能

从 [Releases](https://github.com/zhqm82/auto-error-recovery/releases) 下载：

- `auto-error-recovery-1.15.0-market.zip`：**市场包**，只含运行技能需要的文件。
- `auto-error-recovery-1.15.0.zip`：**源码包**，额外包含文档、测试和恢复工具。

解压后，把其中的 `auto-error-recovery` 整个目录放进 Qoder 的技能目录：

```text
<用户目录>\.qoder-cn\skills\auto-error-recovery\
```

放好后，该目录里应能直接看到 `SKILL.md`、`scripts`、`references` 和 `templates`。不要多套一层目录，也不要漏掉 `templates`。

这是手动安装方式；是否支持从市场页面一键安装，以你使用的平台为准。

### 想修改源码或运行测试

需要 **Python 3.8+** 和 **Git**。当前版本在 Windows + Python 3.14.7 上验证。

```bash
git clone https://github.com/zhqm82/auto-error-recovery.git
cd auto-error-recovery/auto-error-recovery
```

不需要执行 `pip install`。

## 快速开始

以下命令都在 `auto-error-recovery` 目录里运行。

### 1. 任务开始前检查

```bash
python scripts/self_review.py session-start --task-type code --keywords "本次任务关键词"
```

它会汇总相关经验、知识盲区和未解决的高风险提醒。这一步只读经验库，不会替你改代码。

### 2. 出错时记录

```bash
python scripts/error_logger.py log \
  --type tool_error \
  --message "错误信息摘要" \
  --context "当时在做什么" \
  --tool bash \
  --auto-cause
```

也可以用包装器运行可能失败的命令；命令失败时会自动记录，并原样返回退出码：

```bash
python scripts/aer_wrap.py --type code_error --tool bash -- python build.py
```

预期之内的失败可加 `--no-log`，避免污染错误库。

### 3. 查询经验并完成自检

```bash
python scripts/knowledge_base.py query --message "错误关键词"
python scripts/self_review.py checklist --task-type code
```

更多命令和安全说明见 [`RELEASE.md`](auto-error-recovery/RELEASE.md#三使用说明usage) 和 [`SKILL.md`](auto-error-recovery/SKILL.md)。

## 数据存在哪里

默认保存在：

```text
<用户目录>\auto-error-recovery\
```

想换位置，设置环境变量 `AER_DATA_DIR`。例如在 PowerShell 中：

```powershell
$env:AER_DATA_DIR = "$HOME\.aer-data"
```

记录会包含错误信息、上下文和命令文本。虽然常见密钥会在写入前脱敏，但**分享整个数据目录前仍要按含明文资料处理**。

## 运行测试

```bash
python -B -u test/run_all.py
python -B -u test/release_restore.py
python -B -u test/stress_concurrency.py --quick
```

当前预期结果：

- 主回归：**987/987**
- 恢复检查：**64/64**
- 快速并发压测：通过

测试使用临时目录和隔离数据路径，不应写入你的真实经验库。提交到 GitHub 后，[Windows CI](.github/workflows/ci.yml) 会自动运行这三项测试，并检查两个发布 ZIP 的完整性。

## 安全边界

- 技能负责记录、归因、检查和沉淀经验，**不能替代你对根因和修复方案的判断**。
- `error_logger.py verify` 会在通过安全检查后重跑已记录的命令；破坏性命令默认会被拒绝。
- `auto_fix.py` 会执行修复命令，必须显式加 `--yes`。先看清它将做什么。
- `delete` / `purge` 会删除记录，默认只预览；真正删除必须加 `--yes`，且删除不可恢复。
- 证明整理、差异检查、真实性核验、过期体检和资产索引不会执行证明中记录的命令，也不会擅自覆盖旧证明。
- 恢复检查工具**不是沙箱**；只对可信源码、Python、Git 和证明材料使用。

## 许可证

[MIT](auto-error-recovery/LICENSE.txt)。
