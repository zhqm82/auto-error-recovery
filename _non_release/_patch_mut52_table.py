# -*- coding: utf-8 -*-
"""v1.9.7 收尾：填 CHANGELOG 反向证明表实测结果。"""
import os

P = os.path.join("auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD = """| \u53d8\u5f02 | \u9884\u671f\u8f6c\u7ea2 | \u5b9e\u6d4b |
|---|---|---|
| `M48` import merge \u4e0d\u4f20 `include_stale` | `52a` | \u89c1 `_non_release/_mut52_results.txt` |
| `M49` `_success_rate` \u96f6\u6837\u672c\u56de 0.0 | `52c` / `52d` | \u540c\u4e0a |
| `M50` `cmd_stats` \u96f6\u6837\u672c\u56de 0.0 | `52d` | \u540c\u4e0a |
| `M51` `_success_rate` \u4e00\u5f8b `None` | `52e` | \u540c\u4e0a |
| `M52` `--min-hits` \u56de\u5230 `type=int` | `52f` | \u540c\u4e0a |
| `M53` `consult` \u56de\u5230\u9759\u9ed8 | `52g` | \u540c\u4e0a |
| `M54` `consult` \u65e0\u6761\u4ef6\u70b9\u540d | `52h` | \u540c\u4e0a |"""

NEW = """| \u53d8\u5f02 | \u9884\u671f\u8f6c\u7ea2 | \u5b9e\u6d4b\uff08\u542b**\u94fe\u5e26\u7ea2**\uff09 |
|---|---|---|
| `M48` import merge \u4e0d\u4f20 `include_stale` | `52a` | \u2705 `52a`\uff08added=1 merged=0 total=2\uff09+ `52b` \u94fe\u5e26\u7ea2 |
| `M49` `_success_rate` \u96f6\u6837\u672c\u56de 0.0 | `52c` / `52d` | \u2705 `52c` + `52d`\uff08stats=None top=0.0\uff09+ `52e` |
| `M50` `cmd_stats` \u96f6\u6837\u672c\u56de 0.0 | `52d` | \u2705 **\u53ea\u70b9\u4eae `52d`**\uff08stats=0.0 top=None\uff09\u2014\u2014 \u7cbe\u786e |
| `M51` `_success_rate` \u4e00\u5f8b `None` | `52e` | \u2705 **\u53ea\u70b9\u4eae `52e`** \u2014\u2014 \u7cbe\u786e |
| `M52` `--min-hits` \u56de\u5230 `type=int` | `52f` | \u2705 `52f`\uff08rc=0 stdout=80B\uff0c\u8d1f\u6570\u88ab\u653e\u884c\uff09 |
| `M53` `consult` \u56de\u5230\u9759\u9ed8 | `52g` | \u2705 `52g`\uff08stderr='' \u9759\u9ed8\uff09 |
| `M54` `consult` \u65e0\u6761\u4ef6\u70b9\u540d | `52h` | \u2705 `52h`\uff08stderr \u51fa\u544a\u8b66\uff09 |

**\u94fe\u5e26\u7ea2\u4e0e\u7cbe\u786e\u70b9\u4eae\uff08\u8bda\u5b9e\u8bb0\u8d26\uff09**\uff1a
`M48` \u989d\u5916\u70b9\u4eae `52b`\uff08`52a` \u591a\u51fa\u4e00\u6761\u4f7f\u5e93\u72b6\u6001\u53d8\u5316\uff0c`52b` \u7684 total \u671f\u671b\u9519\u4f4d\uff09\uff1b
`M49` \u989d\u5916\u70b9\u4eae `52e`\uff08\u96f6\u6837\u672c\u56de 0.0 \u540e `kb_0003` \u4e5f\u53d8 0.0\uff09\u3002
\u800c **`M50` / `M51` \u53ea\u70b9\u4eae\u4e00\u628a\u9501** \u2014\u2014 \u8bf4\u660e `52d`\uff08\u4ea4\u53c9\u4e00\u81f4\u6027\uff09\u4e0e `52e`\uff08\u53cd\u5411\uff09
**\u5206\u5de5\u6e05\u6670\u3001\u4e92\u4e0d\u906e\u853d**\uff1a\u6539\u4efb\u4e00\u4fa7\u7684\u96f6\u6837\u672c\u884c\u4e3a\u53ea\u4f1a\u51fb\u4e2d\u5b83\u8be5\u51fb\u4e2d\u7684\u90a3\u4e00\u6761\u3002"""

assert s.count(OLD) == 1, "table anchor = %d" % s.count(OLD)
s = s.replace(OLD, NEW, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG \u53cd\u5411\u8bc1\u660e\u8868\u5df2\u586b\u5b9e\u6d4b")
