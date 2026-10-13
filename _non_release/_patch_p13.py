#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1-3：把「非字符串一律当空串」收成**单一出口**，`tokenize` 与 `tokenize_for_match` 都委托它。

缺陷（下游分支第十七轮的批评）：`tokenize_for_match` 在 v1.9.2 里**又抄了一遍** `isinstance` 守卫
——正是本仓库复发 7 次的「同一语义两处实现」。对方的裁决是「按裁决表是**委托**，
不是再抄一遍 `(text or "")` 守卫，并由**结构闸禁止它自带第二份守卫**」。

修法：新增 `_text_or_empty(v)` 作为该语义的**唯一定义处**，两个分词入口都委托它。
这样 `isinstance` 在整个分词族里**只出现一次**（由断言 `50b` 的结构闸看守）。
"""
import os

P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "auto-error-recovery", "scripts", "common.py")

# ---- ① 在 tokenize 之前插入单出口 ----
A_OLD = "def tokenize(text):\n"
A_NEW = (
    'def _text_or_empty(v):\n'
    '    """「非字符串一律当空串」——**这一条语义只在这里定义一次**（v1.9.5）。\n'
    '\n'
    '    为什么必须收成单出口：本语义此前**两处各写一遍**——`tokenize` 里一句\n'
    '    `if not isinstance(text, str): return set()`，`tokenize_for_match` 里又抄了一遍。\n'
    '    这正是本仓库复发过七次的缺陷类「同一语义两处实现、然后各自漂移」：\n'
    '    下游分支第十七轮明确指出，修法应当是**委托**而不是再抄一遍守卫。\n'
    '    现两个入口都委托本函数，`isinstance` 在分词族里**只此一处**\n'
    '    （由结构闸 `50b` 看守：`tokenize` 与 `tokenize_for_match` 的函数体内不得再出现它）。\n'
    '\n'
    '    返回空串而不是抛异常：调用方（相似度、指纹回退）要的是「保守地当没内容」，\n'
    '    而不是让一条脏数据把整条写路径带崩。\n'
    '    """\n'
    '    return v if isinstance(v, str) else ""\n'
    '\n'
    '\n'
    'def tokenize(text):\n'
)

# ---- ② tokenize 改为委托 ----
B_OLD = (
    '    if not isinstance(text, str):\n'
    '        return set()\n'
    '    return set(_tokenize_cached(text))'
)
B_NEW = (
    '    # 非字符串的守卫**委托给单出口**（v1.9.5）：本函数不再自带 `isinstance`——\n'
    '    # 「同一语义两处实现」是本仓库复发七次的缺陷类，结构闸 50b 会盯着这一点。\n'
    '    return set(_tokenize_cached(_text_or_empty(text)))'
)

# ---- ③ tokenize_for_match 改为委托 ----
C_OLD = (
    '    v1.9.2：非字符串**先挡在归一化之前**——`(text or "").lower()` 对 int / list 会抛\n'
    '    `AttributeError`，那一步在 tokenize 的守卫之前，故必须在入口处先判类型。\n'
    '    """\n'
    '    if not isinstance(text, str):\n'
    '        return set()\n'
    '    return tokenize(_apply_synonyms(text.lower()))'
)
C_NEW = (
    '    v1.9.5：**委托**给 `_text_or_empty` 单出口，本函数不再自带第二份守卫。\n'
    '    v1.9.2 时这里抄了一遍 `isinstance`——虽然行为正确，但正是「同一语义两处实现」，\n'
    '    下游分支第十七轮点名批评了这种修法（应为委托）。\n'
    '    注意顺序：归一化（`lower` + 同义词）必须发生在**非字符串已被摊平成空串之后**，\n'
    '    否则 `123.lower()` 会在到达 tokenize 之前就抛 `AttributeError`。\n'
    '    """\n'
    '    return tokenize(_apply_synonyms(_text_or_empty(text).lower()))'
)

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

for name, old, new in (("① 插入单出口", A_OLD, A_NEW),
                       ("② tokenize 委托", B_OLD, B_NEW),
                       ("③ tokenize_for_match 委托", C_OLD, C_NEW)):
    n = s.count(old)
    assert n == 1, "%s 锚点命中数应为 1，实为 %d" % (name, n)
    s = s.replace(old, new, 1)

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("P1-3 已落盘：%s" % os.path.basename(P))
