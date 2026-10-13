import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)


rep("""| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M80` 命名闸放宽到也认 `.lock` | `56b` | 见 `_non_release/_mut56_results.txt` |
| `M81` 去掉「`--yes` 必须带 `--category`」 | `56c` | 同上 |
| `M82` 载荷带上文件内容 | `56d` | 同上 |
| `M83` 去掉 `.tmp` 宽限期 | `56f` | 同上 |
| `M84` 去掉「非普通文件」这一档 | `56g` | 同上 |
| `M85` `quarantine` 正则丢掉 `-lines` 锚点 | `56e` | 同上 |
| `M86` 默认（无 `--category`）也照删 | `56c` | 同上 |""",
    """| 变异 | 期望转红 | 实测 |
|---|---|---|
| `M80` 命名闸放宽到也认 `.lock` | `56b` | ✅ `forbidden listed: ['.aer.lock']`（+`56e` 链带红） |
| `M81` 去掉「`--yes` 必须带 `--category`」 | `56c` | ✅ `yes=None` |
| `M82` 载荷带上文件内容 | `56d` | ✅ `canary leaked=True` |
| `M83` 去掉 `.tmp` 宽限期 | `56f` | ✅ `deferred=[] fresh_exists=False`（新鲜 tmp 被误删） |
| `M84` 去掉「非普通文件」这一档 | `56g` | ✅ `unreadable=None` |
| `M85` `quarantine` 正则丢掉 `-lines` 锚点 | `56e` | ✅ `('errors.jsonl.corrupt','quarantine','scene')`（+`56a` 链带红） |
| `M86` 两道闸门一起拆 | `56c` | ✅ 见 `_non_release/_mut56_m86_rerun.txt`（**首轮未生效，返工后转红**） |

**还原后三个文件 md5 逐字节回基线** ✅""",
    "mut table")

rep("""### 文档同步""",
    """### ⚠️ 诚实记账：`M86` 首轮**变异没生效**，且它顺带暴露 `56c` 的**覆盖缺口**

**① 变异没生效**：`M86` 初版把 `if not wanted:` 分支里的 `wanted` 填满 ——
但那个分支**末尾就是 `return`**，于是行为**一点没变**，`56c` 照绿。
锚点命中了、代码也改了，**性质却没被破坏** ——
这是「锚点必须校验命中数」之外的**第二种无效证据**：
> **「变异没生效」有两种形态** —— ① 锚点没命中（没改到代码）；
> ② **改到了代码，但语义没变**（本次）。断言「改完必须看它是否真的转红」两者都能挡住，
> 而只看「md5 变了」只能挡住第一种。

**② 顺带暴露 `56c` 的覆盖缺口**：「默认（无 `--category`）只盘点」这条性质实际由
**两道独立闸门**共同保护（无类别 → 盘点分支；无 `--yes` → 预览分支）。
`56c` 初版只锁了「默认只盘点」与「`--yes` 无 `--category` 被拒」，
**漏了「`--category` 无 `--yes` 只预览」这一半** —— 而它正是「不加 `--yes` 就不该删」的直接兑现。
→ 已补上第 ③ 半；`M86` 也随之改为**两道闸门一起拆**（只拆一道不足以破坏这条性质）。

### 文档同步""",
    "accounting")

open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG 变异表与记账已更新")
