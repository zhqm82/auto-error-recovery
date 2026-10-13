"""v1.10.0：压 MEMORY.md 的「口径集中台账」（顺带修正 15/16/18/17 的乱序）与「反证纪律」。"""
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


swap("## 口径集中台账", """## 口径集中台账（`common.py` 单一出口）
**语义类**：`reflection_quality` ｜ `ERROR_TYPES`/`ROOT_CAUSES` ｜ `stale_verdict` ｜
`datetime_fromiso`/`ts_sort_key` ｜ `make_record` ｜ `now_iso` ｜ `quarantine_corrupt_line` ｜
`error_log_path()` 系 ｜ `age_exceeds`/`age_in_days` ｜ `tokenize`/`tokenize_for_match` ｜
`compute_metrics` ｜ `read_records` ｜ `redact_text`/`redact_record` ｜ `SEVERITIES`/`SEVERITY_ORDER` ｜
`as_str`（字段级脏值归一）｜ **`as_bool`**（v1.9.9 脏布尔归一，起因：`kb_outcome` 的
**字符串 `"false"` 是 truthy** → 回退方向反了）｜ `success_rate`（v1.9.8 三处口径收敛）｜
`extract_file_path`（v1.9.4 路径判据）｜ `nonneg_int`/`JsonArgumentParser`/`bare_invocation`（v1.9.3/1.9.4）。

**体检与点名类**（**干净时不出键**，n==0 → `{}`）：
`REPLACEMENT_CHAR` + `count_lossy_records`/`count_lossy_kb_entries` + `lossy_*_note`（v1.8.0 有损解码探雷器）｜
`sanitize_unencodable` → `(安全文本, 替换数)` + `unencodable_note`（v1.8.1 写出消毒）｜
`read_failure_note`（v1.9.3 读失败点名）。

**旁路载体盘点/回收**（v1.10.0）：`RECLAIM_CATEGORIES` / `RECLAIM_LOSS` / `data_dir_evidence()` /
`remove_data_dir_evidence()` / `_reclaim_classify`（**命名范围闸**）。
三条闸门：默认只盘点 / 删除须 `--yes`+点名类别 / 载荷永不读内容。
⚠️ **活锁 `.aer.lock` 与主数据文件永不列入**（删活锁 → 并发写静默丢记录）。
""", "口径集中台账")

swap("## 反证纪律", """## 反证纪律
**① 反证脚本自报的「还原成功」不足以作为证据**：每次反证后必须额外对镜像跑 `diff -r --brief`，
确认只改动了预期文件（v1.2.0 / v1.6.0 各踩中一次未还原）。v1.7.0 起已内置。

**② 锚点没命中 = 变异没生效 = 「全绿」是无效证据**（v1.9.0）：注入靠字符串替换，
实测两次踩中（heredoc 把 `\\d` 吞成 `d`；目标 CRLF 而模式写 `\\n`）。
→ 替换前 `assert count(old)==N`，替换后 `assert md5 变了`。

**③ 「变异没生效」还有第二种形态：改到了代码，但语义没变**（v1.10.0 实测）：
`M86` 初版把 `if not wanted:` 分支里的 `wanted` 填满，而那个分支**末尾就是 `return`**
→ 行为一点没变，断言照绿。**只看「md5 变了」只能挡住第一种。**
→ 断言「改完必须**看它是否真的转红**」。

**④ 变异的爆炸半径必须有界**（v1.9.10）：用「去掉单一读出口的非对象行过滤」作变异，
本应点亮 `55a`，结果**套件自身**两次在断言中途抛异常、**整个中断**（连汇总行都不打印），
读数**完全不可用**。→ 换成外科式的。**一个让套件「中断」的变异，得到的是一场中断，不是证据。**

**⑤ 套件必须能「报告」失败，而不是「中断」**（v1.9.10）：④ 的中断暴露套件自身 2 处
「对读出口元素裸调 `.get()`」→ 已加固。

**⑥ 新写的扫描器/元守卫，必须先用一次注入证明它会红**（v1.9.10）：实测规则 A 初版写成
`inner.op is ast.Or`（**实例 is 类**，恒为假）→ 规则**永不触发**（零覆盖判据）。
**只跑「干净树 → 绿」永远看不出问题。**
""", "反证纪律")

open(P, "w", encoding="utf-8", newline="").write(s)
print("MEMORY.md: %d -> %d (%+d)" % (before, len(s.encode("utf-8")), len(s.encode("utf-8")) - before))
