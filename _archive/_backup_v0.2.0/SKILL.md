---
name: auto-error-recovery
description: 自我进化引擎：Self-reflection + Self-criticism + Self-learning + Self-organizing memory。自动记录所有错误与用户反馈，分析深层根因（知识缺口/流程缺陷/粗心/环境/知识过时），自动修复并验证，将成功经验沉淀到可维护的本地知识库，交付前强制自检，定期回顾生成改进计划。当以下任一情况发生时触发：(1) 命令/工具/API/操作失败；(2) 用户纠正、拒绝或要求重做；(3) 意识到自己的知识过时或不正确；(4) 发现更好的方法；(5) 交付前自检；(6) 用户要求回顾错误统计或改进建议。
---

# 自我进化引擎

**版本：0.2.0** | 最后更新：2026-09-16

本技能让 Agent 形成完整的自我改进闭环：**捕获 → 归因 → 反思 → 修复 → 验证 → 沉淀 → 自检 → 回顾**。

核心原则：**不重复犯错，不隐瞒错误，不放过根因，不停止改进。**

## 版本历史

| 版本 | 日期 | 变更 |
|---|---|---|
| 0.2.0 | 2026-09-16 | 新增 outdated_knowledge 自动检测；新增 --min-score 匹配阈值；补充4种错误模式（RecursionError/MemoryError/ZeroDivisionError/FileExistsError）；修复兜底分支跳过根因推断；美化 text 输出；同步 docstring 文档。 |
| 0.1.0 | 2026-09-16 | 初始版本。八步闭环、六类根因、原子写入、知识库去重与维护、交付前自检、定期回顾。 |

## 触发条件（五类全覆盖）

1. **操作失败**：工具调用返回错误、命令非零退出、代码异常、验证不通过
2. **用户反馈**：用户说"不对/错了/重来/不是这个/换个方式"，或拒绝交付物
3. **知识过时**：意识到用了已废弃的 API、旧版本参数、过期的最佳实践
4. **发现更好方法**：执行中发现比当前方案更优的做法
5. **交付前自检**：任何交付物交给用户前，强制走自检清单

## 核心工作流

### 第一步：捕获并记录

**操作失败时**：
```bash
python "<skill_dir>/scripts/error_logger.py" log \
  --type "<tool_error|code_error|logic_error|validation_error|other>" \
  --message "<错误信息摘要，含关键报错词>" \
  --context "<当时在做什么、目标是什么>" \
  --tool "<工具名>" \
  --cmd "<失败的命令/代码>"
```

**用户反馈时**（不要辩解，先记录）：
```bash
python "<skill_dir>/scripts/error_logger.py" feedback \
  --message "<用户原话>" \
  --context "<当时交付了什么、在做什么任务>"
```

**自检发现问题时**：
```bash
python "<skill_dir>/scripts/error_logger.py" self-review \
  --finding "<自检发现的问题描述>" \
  --severity "<low|medium|high>"
```

记录成功后返回 `id`，后续步骤用此 id 回写。

### 第二步：分析与归因

```bash
python "<skill_dir>/scripts/error_analyzer.py" analyze --message "<完整错误信息>" --output text
```

输出包含：错误类别、**根因分类**、可自动修复性、修复策略、关键信息、**反思提示**。

**根因六分类**（必须归因，不归 unclassified）：
- `knowledge_gap` — 知识缺口：不知道正确做法
- `process_flaw` — 流程缺陷：步骤遗漏、顺序错误
- `carelessness` — 粗心大意：拼写、路径、参数错误
- `environment` — 环境问题：权限、依赖、网络、系统
- `user_feedback` — 用户反馈：用户纠正或拒绝
- `outdated_knowledge` — 知识过时：用了已废弃的方法

如需详细的归因和反思方法，读取 `references/self_improvement_framework.md`。

### 第三步：查询知识库经验

```bash
python "<skill_dir>/scripts/knowledge_base.py" query --message "<错误信息>" --top 3 --min-score 0.3
```

匹配分数 ≥ 0.3 时优先采用知识库方案（已验证的成功经验）。`--min-score` 控制返回阈值，默认 0；知识库自动跳过已标记为过时（stale）的条目。

### 第四步：深层反思（5问法）

修复前必须在脑中完成以下反思，并在 resolve 时写入记录：

1. 发生了什么？（客观描述）
2. 为什么会发生？（追到根因，不停留表面）
3. 当时在想什么？（找出错误的判断点）
4. 怎样才能避免？（具体可执行的预防措施）
5. 这条经验能复用吗？（是否值得存入知识库）

### 第五步：自动修复

**可自动修复**（直接执行）：安装缺失包、创建目录、改输出路径、加超时、修语法、指定 encoding、关闭占用提示。

**需用户确认**（说明后等待）：删除/覆盖用户文件、改系统配置、装系统级软件、需管理员权限、unknown 类且无知识库匹配。

**重试上限**：同一错误最多尝试 3 种不同方案，全部失败则停止并报告。

### 第六步：验证修复

重新执行原操作，确认：错误消失、结果符合预期、无新问题引入。

### 第七步：沉淀经验

**修复成功时**，先去重检查再存入知识库：
```bash
python "<skill_dir>/scripts/knowledge_base.py" add \
  --pattern "<错误关键特征词>" \
  --fix "<具体修复方案，含命令/代码>" \
  --error-type "<对应类型>" \
  --tags "<标签，逗号分隔>"
```
（相似度 ≥70% 时会提示重复，用 `--force` 更新而非新增）

回写错误记录，包含根因和反思：
```bash
python "<skill_dir>/scripts/error_logger.py" resolve \
  --id "<id>" \
  --resolution "<采用了什么方案>" \
  --success true \
  --root-cause "<根因分类>" \
  --reflection "<5问法的反思结论，重点是预防措施>"
```

**修复失败时**：
```bash
python "<skill_dir>/scripts/error_logger.py" resolve \
  --id "<id>" \
  --resolution "尝试了X、Y、Z均失败，原因：..." \
  --success false \
  --root-cause "<根因>" \
  --reflection "<失败教训>"
```

## 交付前自检（强制）

任何交付物交给用户前，必须运行自检清单：

```bash
python "<skill_dir>/scripts/self_review.py" checklist --task-type "<code|document|data|general>"
```

逐项确认，全部通过后再交付。自检发现问题时：
1. 用 `error_logger.py self-review` 记录
2. 修复问题
3. 重新走自检清单

自检清单详情见 `references/self_improvement_framework.md` 第三节。

## 定期回顾与记忆维护

### 每周回顾
```bash
python "<skill_dir>/scripts/self_review.py" review --days 7
```
输出：错误总数、按根因分布、未解决项、最主要根因及改进方向。

### 每月改进计划
```bash
python "<skill_dir>/scripts/self_review.py" improvement-plan --days 30
```
输出 Top 3 根因及对应的可执行改进措施。

### 知识库维护
```bash
# 检测可能过时的知识
python "<skill_dir>/scripts/self_review.py" stale-check

# 自动清理（90天未命中标记为stale）
python "<skill_dir>/scripts/knowledge_base.py" prune --dry-run   # 先预览
python "<skill_dir>/scripts/knowledge_base.py" prune             # 执行

# 查看高频经验（最有价值的知识）
python "<skill_dir>/scripts/knowledge_base.py" top --n 10
```

### 知识过时处理
- 发现某条经验已过时：`knowledge_base.py mark-stale --id <kb_id> --reason "<原因>"`
- stale 条目不参与 query 匹配，但保留历史参考
- 如验证仍有效：重新 `add --force` 更新

## 数据存储

`~/.doubao/auto_error_recovery/`
- `errors.jsonl` — 全部记录（错误/反馈/自检，每行一条 JSON）
- `knowledge_base.json` — 修复经验库（含 active/stale 状态、命中率）

## 重要约束

1. **记录优先**：任何错误/反馈先记录再处理，不得因"小错误"跳过
2. **归因诚实**：是粗心就承认粗心，不甩锅给环境，不归 unclassified 逃避
3. **反思到位**：反思必须给出具体预防措施，不写"下次注意"这种空话
4. **不隐瞒错误**：即使自动修复成功，也应在回复中简要说明遇到了什么、如何修复
5. **不重复犯错**：遇到错误先查知识库，有经验直接用
6. **修复要验证**：不能假设修复成功，必须实际重跑确认
7. **自检必走**：交付前必须走自检清单，这是质量底线
8. **记忆要维护**：知识库定期清理过时内容，保持高信噪比
9. **失败要坦诚**：自动修复失败时明确告知用户和尝试过的方案，不假装成功
10. **用户反馈不辩解**：用户说不对时，先记录再理解，不争辩"我觉得是对的"
