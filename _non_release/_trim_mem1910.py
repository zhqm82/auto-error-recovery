"""v1.9.10：压缩 MEMORY.md 的「设计纪律」段（4356 → 目标 ~2800）。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))

a = s.index("## 设计纪律（改动前必读）")
b = s.index("\n## ", a + 5)

NEW = """## 设计纪律（改动前必读）
- **口径集中**：任何语义只有一个出口，全在 `common.py`。改边界/阈值前先 grep 全库。
  **出口自身要自保**，不依赖调用方守规矩（v1.9.10：`reflection_quality` / `_tokenize_cached` /
  `safe_package_name` 三处「调用方已归一、出口裸取」→ 全部加固）。
- **脏数据不得崩**：所有读路径容忍缺字段 / 非法类型 / 非 dict 行。
- **失败返回结构化 JSON 而非栈**：`{"ok":false,"error_type":...}`。
- **原子写**：`path + ".tmp"` → `os.replace`；tmp 必须与**目标同目录**。
- **`.days` 截断是缺陷类**：时间窗一律走 `common.age_exceeds` / `age_in_days`。
- 输入不可信：`safe_package_name` + `safe_create_dir_target`（逐段 `readlink`，**不用 `realpath`**）；
  校验失败时**既不产出命令也不产出建议文本**。
- **stdout 契约「恒为带 ok 的 JSON」的破口**（v1.9.4 收口）：argparse 用法错误与**裸调用**
  曾分别落 **0 字节** / **rc=0 + 帮助文本**。修法 = `common.JsonArgumentParser` +
  `bare_invocation()`（**子解析器经 `parser_class` 自动继承**）。元守卫 `47a`–`47c`。
  ⚠️ **收敛时必须连 rc 一起统一**：v1.9.9 才发现 `--limit` 负数仍是 rc=0 而 `--limit abc` 是 rc=2。
- **「同一语义两处实现」（已复发 9 次）**：两处实现必然漂移。第 8 次（v1.9.6）有损判据按
  **载体表**点名，而 `make_record(**extra)` 允许**任意键**、嵌套**任意深度** → 9 条有损**只报 1 条**。
  **「表 + 逐项点亮 + 元守卫」只保证『表与测试不漂移』，不保证『表本身完整』** →
  只读计数**宁可不依赖名单**；**写操作（脱敏）必须留表**。第 9 次（v1.9.8）成功率三处口径。
  元守卫 `51a`/`39b`+`39c`/`51e`/`52d`/`53g`。
- ⚠️ **验收装置自己的清单也会不完整**（v1.9.9）：v1.9.2 探针用手抄 19 项字段表，实际 **29 项**
  （`make_record` 18 固定键 + 调用方 `rec.update(extra)` 11 键）→ 漏的 9 项里**两项在写路径上**
  （`cwd`/`suggested_kb_ids`）。**这是 v1.9.6 教训在探针层的重演。**
  → **字段表两源合并**：源码**推导** ∪ extra 键**硬写**（extra 键推导不出来）。断言 `54a`/`54b`。
- ⚠️ **「字段扫过了」≠「那一行被执行过」**（v1.9.10）：v1.9.2 探针按「命令 × 字段 × 形态」扫，
  却**从不传时间过滤参数** → `if args.before and ...` 一短路，`_ts_ok` **根本没被调用**。
  按「**脏现场 × 带过滤参数的写命令**」重扫，立刻扫出 `_ts_ok`（5 命令）与 `guardrails --accept`。
  → 普查按**「到达被测那一行的参数组合」**设计，不是按「命令名」。
- ⚠️ **写侧普查每条命令前必须重新铺现场**（v1.9.10）：实测 `purge --status open --yes`
  会把脏记录**删掉**，后续命令便在**空库**上「通过」——典型假绿。
  **写命令会改夹具，不复位就是「上一条的余烬」。**
- ⚠️ **「看起来更保守」≠「更正确」**（v1.9.9）：`kb_outcome` 脏值初版修法「一律当 None」被
  **对照实验证伪**（「上次为 success、脏值是真值」时不回退 = 同样虚高）。只有**归一**对。
  **对照实验是唯一裁判**。
- **元守卫自身也有盲区**（v1.9.8）：`45e` 找 `BoolOp(Or)` 时**只认 `Attribute`、看不见 `Call`**
  （`getattr(args,...) or N`）→ `cmd_guardrails` 在建守卫那轮就落在盲区里。已扩展 `45e` + 加 `53a`。
  **不能假设「有了元守卫就不会再犯」**：边界须**逐行核对**。
- **「导入但未在 AST 里作为 `Name` 出现」≠ 死导入**（v1.9.7）：`tokenize` / `datetime_fromiso`
  本文件零引用，但**被套件以模块属性访问**（`20h` 用 `_kb20.tokenize(...)`）—— 属**再导出**。
- **「显式 0 被当缺省」已复发 6 次**：`args.X or N` / `if not <数值>` / `v if v > 0 else default`
  都是**把合法的 0 当成「没给」**。元守卫 `45e`。**新增数值参数时先问「0 是什么意思」**。
- **清单类判据四条纪律**（v1.8.3–1.8.6，已收敛）：① 逐项点亮；② 清单**硬写**在测试里；
  ③ 夹具既能假绿也能假红；④ **判据必须落在它声称守护的路径上**。
"""

s = s[:a] + NEW + s[b + 1:]
open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
