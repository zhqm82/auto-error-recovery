"""v1.9.10：MEMORY.md 硬压 —— 设计纪律 / 审计史 / 环境陷阱 三段只留可操作要点。"""
import os

P = os.path.join(".workbuddy-ai", "memory", "MEMORY.md")
s = open(P, encoding="utf-8", newline="").read()
before = len(s.encode("utf-8"))


def swap(sec, new, label):
    global s
    a = s.index(sec)
    b = s.index("\n## ", a + 5)
    s = s[:a] + new + s[b + 1:]
    print("  %s 已替换" % label)


swap("## 设计纪律（改动前必读）", """## 设计纪律（改动前必读）
- **口径集中**：任何语义只有一个出口，全在 `common.py`。改边界/阈值前先 grep 全库。
  **出口自身要自保**，不依赖调用方守规矩（v1.9.10 加固 `reflection_quality` /
  `_tokenize_cached` / `safe_package_name` 三处「调用方已归一、出口裸取」）。
- **脏数据不得崩**：所有读路径容忍缺字段 / 非法类型 / 非 dict 行。
- **失败返回结构化 JSON 而非栈**：`{"ok":false,"error_type":...}`。
- **原子写**：`path + ".tmp"` → `os.replace`；tmp 必须与**目标同目录**。
- **`.days` 截断是缺陷类**：时间窗一律走 `common.age_exceeds` / `age_in_days`。
- 输入不可信：`safe_package_name` + `safe_create_dir_target`（逐段 `readlink`，**不用 `realpath`**）；
  校验失败时**既不产出命令也不产出建议文本**。
- **stdout 契约「恒为带 ok 的 JSON」的破口**（v1.9.4 收口）：argparse 用法错误与**裸调用**
  曾分别落 **0 字节** / **rc=0 + 帮助文本**。修法 = `JsonArgumentParser` + `bare_invocation()`。
  ⚠️ **收敛时必须连 rc 一起统一**（v1.9.9：`--limit` 负数 rc=0 而 `--limit abc` rc=2）。元守卫 `47a`–`47c`。
- **「同一语义两处实现」（已复发 9 次）**：两处实现必然漂移。第 8 次（v1.9.6）有损判据按
  **载体表**点名，而 `make_record(**extra)` 允许**任意键**、嵌套**任意深度** → 9 条有损**只报 1 条**。
  **「表 + 逐项点亮 + 元守卫」只保证『表与测试不漂移』，不保证『表本身完整』** →
  只读计数**宁可不依赖名单**；**写操作（脱敏）必须留表**。元守卫 `51a`/`39b`+`39c`/`51e`/`52d`/`53g`。
- ⚠️ **验收装置自己的清单也会不完整**（v1.9.9）：探针手抄 19 项字段表，实际 **29 项**
  （`make_record` 18 固定键 + `rec.update(extra)` 11 键）→ 漏的 9 项里**两项在写路径上**。
  → **字段表两源合并**：源码**推导** ∪ extra 键**硬写**。`54a`/`54b`。
- ⚠️ **「字段扫过了」≠「那一行被执行过」**（v1.9.10）：v1.9.2 探针按「命令 × 字段 × 形态」扫，
  却**从不传时间过滤参数** → `if args.before and ...` 一短路，`_ts_ok` **根本没被调用**。
  按「**脏现场 × 带过滤参数的写命令**」重扫，立刻扫出 `_ts_ok`（5 命令）与 `guardrails --accept`。
  → 普查按**「到达被测那一行的参数组合」**设计；**写命令会改夹具，每条前必须重新铺现场**
  （v1.9.10 实测：`purge --status open --yes` 删掉脏记录 → 后续在**空库**上「通过」= 假绿）。
- ⚠️ **「看起来更保守」≠「更正确」**（v1.9.9）：`kb_outcome` 脏值初版修法「一律当 None」被
  **对照实验证伪**（「上次为 success、脏值是真值」时不回退 = 同样虚高）。只有**归一**对。
  **对照实验是唯一裁判。**
- **元守卫自身也有盲区**（v1.9.8）：`45e` 找 `BoolOp(Or)` 时**只认 `Attribute`、看不见 `Call`**
  （`getattr(args,...) or N`）→ 已扩展 `45e` + 加 `53a`。
  **不能假设「有了元守卫就不会再犯」**：边界须**逐行核对**。
- **「显式 0 被当缺省」已复发 6 次**：`args.X or N` / `if not <数值>` / `v if v > 0 else default`
  都是**把合法的 0 当成「没给」**。元守卫 `45e`。**新增数值参数时先问「0 是什么意思」**。
- **清单类判据四条纪律**（v1.8.3–1.8.6，已收敛）：① 逐项点亮；② 清单**硬写**在测试里；
  ③ 夹具既能假绿也能假红；④ **判据必须落在它声称守护的路径上**。
""", "设计纪律")

swap("## 全项目逐行审计史（四轮）", """## 全项目逐行审计史（四轮）
报告均在 `_non_release/`：`AUDIT_REPORT_V171.md`（7 项）｜`_V172.md`（审计「修复」本身，2 项）｜
`_FULL_2026-09-27.md`（35 条 / 6 high）｜**`_V192.md`（4 条真缺陷，2 条击穿第一铁律）**。
方法已沉淀进 `verification-discipline`（v1.1.8）：**两层矩阵探针**——库层报 101 条，
**CLI 层判定可达性后只剩 2 条**；**不做 CLI 层会把「防御纵深不足」误报成「缺陷」**。
覆盖盲区：套件 `32d` 只扫 20/31 命令，**两条真缺陷恰好长在没扫的那批**（已由 `44h` 补上）。
""", "审计史")

swap("## 环境陷阱（会反复遇到，务必先看这里）", """## 环境陷阱（会反复遇到，务必先看这里）
- **CRLF 陷阱**：`test/run_all.py` / `SKILL.md` / `RELEASE.md` 是 CRLF，其余 LF。
  脚本读时**必须 `newline=""` + 归一化**再匹配 `\\n` 锚点，写回时还原——否则锚点**静默不命中**。
  ⚠️ 批量插入还须对**插入点形态**预检：`from common import (` 后**不一定**有换行，
  插进去会把后续名字落进注释里（**语法通过但 NameError**，v1.9.4 踩中）。
- **⚠️ heredoc 会把替换文本里的 `\\n` 破坏成字面 `/n`**（v1.9.5 两次踩中）：**语法检查未必拦得住**，
  运行时才炸 → 凡含转义换行的批量补丁**一律写成文件再执行**（`_non_release/_patch_*.py`）。
- **`py_compile.compile` 把 .pyc 写进 `<scripts>/__pycache__`**（`PYTHONDONTWRITEBYTECODE` 对
  显式编译 API 无效）；v1.2.0 已把 `cfile` 指向套件临时目录（断言 `23` 锁住）。
- **写「全库搜索」类验证脚本时，第一件事是排除脚本自身**（已复发 5 次）——用 **AST**，别扫全文。
- **临时区残留**：套件与压测收尾走 `test/_cleanup.py`（`rmtree_named`），删不掉**逐项点名**但不改退出码。
""", "环境陷阱")

# 相关技能版本
s = s.replace("## 相关技能：`verification-discipline`（v1.1.7，用户级）",
              "## 相关技能：`verification-discipline`（v1.1.8，用户级）")
s = s.replace("④ 确定性产物 ⑤ 装置与夹具的时效性。",
              "④ 确定性产物 ⑤ 装置与夹具的时效性。")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
