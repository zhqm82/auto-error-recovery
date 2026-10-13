# -*- coding: utf-8 -*-
"""版本号梳理（补漏）：RELEASE.md 的「版本政策」与「迁移指引/清单」里的陈旧 1.0.0（CRLF）。

原则：
  · **历史叙述**（记录 `1.0.0` 定版事件）→ 保留（它是准确的历史）；
  · **现状声明 / 操作指令 / 验收清单** → 必须正确（改成**版本无关**表述，不再点名某个号）。
"""
import io

P = "auto-error-recovery/RELEASE.md"
with io.open(P, "rb") as f:
    raw = f.read()
assert raw.count(b"\r\n") > 0 and (raw.count(b"\n") - raw.count(b"\r\n")) == 0
s = raw.decode("utf-8").replace("\r\n", "\n")
before = len(s)


def rep(old, new, label, expect=1):
    global s
    n = s.count(old)
    assert n == expect, "[%s] 命中 %d（应 %d）" % (label, n, expect)
    s = s.replace(old, new, 1)


# ① 文件开头对本章内容的描述
rep("> 注意事项，以及**测试版 → 1.0.0 的差异对照与迁移指引**。",
    "> 注意事项，以及**测试版 → 正式版的差异对照与迁移指引**。",
    "intro")

# ② 版本政策：原文声称「固定 1.0.0、不递增」——**该政策早在 v1.0.1 就已撤销**
#    （CHANGELOG v1.0.1 段原文：「版本号自本版起正常递增（此前为『固定 1.0.0、不递增』）」）。
rep("> 另：`1.0.0` 为**固定版本号**，不随迭代自动递增；后续修订仍以 `1.0.0` 发布，变更记入\n"
    "> `CHANGELOG.md` 的 `## v1.0.0 〔正式版〕` 节。",
    "> 另：版本号**随迭代正常递增**（新增功能递增 minor、修复递增 patch），**不再冻结**；\n"
    "> 每次发布的变更记入 `CHANGELOG.md` 对应版本的小节。",
    "policy")

# ③ 第五章标题 + 说明（本章记录的是 1.0.0 定版时的对照，属历史）
rep("## 五、测试版 → 1.0.0 对照（Test vs. Release）\n",
    "## 五、测试版 → 正式版 对照（Test vs. Release）\n"
    "\n"
    "> 本章记录 **`1.0.0` 定版**时的对照（`1.0.0` 是首个正式发布版；**当前正式版见本文件顶部版本声明**）。\n",
    "sec5-title")

# ④ 第六章标题（操作章）
rep("## 六、迁移指引（测试版 → 1.0.0）\n",
    "## 六、迁移指引（测试版 → 正式版）\n",
    "sec6-title")

# ⑤ 迁移步骤（操作指令）
rep("    - SKILL.md            → 用 1.0.0 版覆盖（版本号 1.0.0 + 上架区）",
    "    - SKILL.md            → 用**正式发布版**覆盖（版本号见 frontmatter + 上架区）",
    "step-skill")
rep("    - CHANGELOG.md        → 用 1.0.0 版覆盖（含测试版标注）",
    "    - CHANGELOG.md        → 用**正式发布版**覆盖（含测试版标注）",
    "step-changelog")
rep("    - scripts/            → **必须**用 1.0.0 版覆盖（含 6 项审查修复 + 6 项就绪度评估修复；保留旧版即保留缺陷）",
    "    - scripts/            → **必须**用**正式发布版**覆盖（含 6 项审查修复 + 6 项就绪度评估修复；保留旧版即保留缺陷）",
    "step-scripts")

# ⑥ 验收清单（会失败的一项：要求 version 为 1.0.0）
rep("      `scripts/` 是否真的用 1.0.0 版覆盖，而非保留了旧文件）",
    "      `scripts/` 是否真的用**正式发布版**覆盖，而非保留了旧文件）",
    "chk-scripts")
rep("- [ ] `SKILL.md` frontmatter `version` 为 `1.0.0`（SemVer 2.0.0 三段式；平台解析要求）",
    "- [ ] `SKILL.md` frontmatter `version` 为**正式发布版号**（SemVer 三段式；平台解析要求）",
    "chk-version")

# ⑦ 回滚（操作说明）
rep("`1.0.0` 未修改任何数据格式，回滚只需用备份覆盖回原技能文件即可，\n"
    "历史数据可被任意测试版与 `1.0.0` 双向读取。",
    "**正式发布版**未修改任何数据格式，回滚只需用备份覆盖回原技能文件即可，\n"
    "历史数据可被任意测试版与正式发布版双向读取。",
    "rollback")

after = len(s)
delta = after - before
assert 0 < delta < 1500, "净变化越界：%d" % delta
with io.open(P, "wb") as f:
    f.write(s.replace("\n", "\r\n").encode("utf-8"))

b = open(P, "rb").read()
c = b.count(b"\r\n"); l = b.count(b"\n") - c
print("RELEASE.md: %d -> %d (%+d)  CRLF=%d LFonly=%d %s"
      % (before, after, delta, c, l, "OK" if c > 0 and l == 0 else "MIXED"))
print("✅ RELEASE.md 的陈旧版本引用已修")
