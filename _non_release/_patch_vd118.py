import os

P = os.path.join(os.path.expanduser("~"), ".workbuddy-ai", "skills",
                 "verification-discipline", "SKILL.md")
s = open(P, encoding="utf-8", newline="").read()

def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)

rep("version: 1.1.7", "version: 1.1.8", "version")

# ---- 教训一：硬写的清单也可能只覆盖一个来源 ----
rep("""> 一句话：**探雷器的作用域要由逐字段夹具守住，不能全指望「清单完整性」那一类元守卫。**""",
    """> 一句话：**探雷器的作用域要由逐字段夹具守住，不能全指望「清单完整性」那一类元守卫。**

### ⚠️ 硬写的清单**本身**也可能只覆盖了一个来源（v1.9.9 实测）

上面那条说「清单要硬写」。**但硬写还不够** —— 清单还得**穷尽所有来源**。

**实测**：一个项目的记录字段有**两个来源** ——
`make_record` 的固定键（18 个）+ 调用方 `rec.update(extra)` 传入的键（11 个）。
上一轮的探针**手抄了 19 项**，等于只照着一个来源抄 → 漏 9 项，
其中**两项恰在写路径上**（`cwd` / `suggested_kb_ids`），各造成一条真缺陷。

> 这不是「抄错了」，而是「**抄的源头本身就不全**」。
> 与「载体表三次漏字段」同源：**任何靠人枚举的清单都会漏**。

**修法：两源合并，且各自用各自的手段。**

```python
# ① 固定键：**从源码推导**（不手抄）—— 唯一真相在 make_record 里
src = open("common.py").read()
body = src[src.index("def make_record("):]
DERIVED = {line.split('"')[1] for line in body.splitlines()
           if line.strip().startswith('"') and '":' in line}
DERIVED |= {line.split('extra.pop("')[1].split('"')[0]
            for line in body.splitlines() if 'extra.pop("' in line}

# ② 调用方 extra 键：**硬写**（它们不在 make_record 内，推导不出来）
EXTRA = {"cwd", "suggested_kb_ids", "kb_outcome", ...}

UNIVERSE = DERIVED | EXTRA          # 两源合并才是完整字段集
```

**两条腿缺一不可**：只推导 → 漏掉调用方键；只硬写 → 回到「人枚举」的老路。

**并配一条元守卫**（防扫描器自己失明）：

```python
# 若推导逻辑悄悄退化成空集，逐字段夹具会退化成「遍历空集」而**照样绿**
CORE = {"id", "timestamp", "kind", "message", "command", "status"}
check("derivation non-empty and contains the stable core",
      len(DERIVED) >= 18 and CORE <= DERIVED)
```

> **元级教训**：**验收装置自己的清单也会不完整**。
> 上一轮这个教训落在**产品代码**（有损判据的载体表），这一轮它落在了**装置**上 ——
> 说明它不是某一处的 bug，而是一条**通用纪律**：
> **凡「靠枚举来保证覆盖」的地方，都要问一句「我枚举的是全部来源吗？」**

### ⚠️ 「看起来更保守」≠「更正确」——**对照实验是唯一裁判**（v1.9.9 实测）

**实测**：某字段的脏值（如 `"false"`）被 Python 真值语义当成 `True`，导致回退方向反了。
第一版修法很「保守」：**脏值一律视为未知（None）**。听起来比旧实现稳妥。
**对照实验证伪了它** —— 在「上次为 success、脏值是真值」时，不回退会让计数停在原地，
**与旧实现一样错**（同样是「成功率虚高」）。只有**归一**（把 `"false"` 映射回 `False`）给出正确结果。

| 处理方式 | 结果 |
|---|---|
| 旧实现（裸真值） | ❌ |
| 「一律当 None」（**看起来更保守**） | ❌ **同样错，且在另一个方向上更糟** |
| **归一**（只认无歧义形式，其余回落 default） | ✅ |

**纪律**：修法**不能靠「听起来更稳」来选**。任何「更保守 / 更安全」的改动，
**必须把两种实现放进同一个对照实验里跑**，用同一组输入比出差别 ——
与「变异必须只破坏它那一点」同源：**比较必须有对照**。

> 推论：**「保守」是一个关于**方向的直觉**，而正确性是一个**可测的量**。**
> 当两者冲突时，以测量为准。
""",
    "hardcoded-list-two-sources")

open(P, "w", encoding="utf-8", newline="").write(s)
print("verification-discipline 已升到 1.1.8")
