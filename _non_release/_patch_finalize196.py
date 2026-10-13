# -*- coding: utf-8 -*-
"""C4 之三：应用 37d/37e 注释补丁 + 把反向证明实测结果（含链带红）写进 CHANGELOG。"""
import os
import subprocess

# ---------- ① 37d/37e 注释补丁 ----------
r = subprocess.run(["python", os.path.join("_non_release", "_patch_37de.py")],
                   capture_output=True, text=True, encoding="utf-8")
print(r.stdout.strip() or r.stderr.strip())

# ---------- ② CHANGELOG 反向证明表：填实测结果 ----------
P = os.path.join("auto-error-recovery", "CHANGELOG.md")
s = open(P, encoding="utf-8", newline="").read()

OLD_TBL = """| \u53d8\u5f02 | \u671f\u671b\u8f6c\u7ea2 | \u5b9e\u6d4b |
|---|---|---|
| `M41` \u8bb0\u5f55\u4fa7\u9000\u56de\u6309\u8868\u67e5 | `51a` / `39b` / `51f` | \u89c1 `_non_release/_mut51_results.txt` |
| `M42` \u4e0d\u626b\u5b57\u5178\u7684**\u952e** | `51a` | \u540c\u4e0a |
| `M43` \u4e0d\u5904\u7406 list / tuple | `51a` | \u540c\u4e0a |
| `M44` \u4e00\u5f8b\u8fd4\u56de 1\uff08\u8fc7\u5ea6\u6536\u7d27\uff09 | `51b` | \u540c\u4e0a |
| `M45` \u6df1\u5ea6\u4e0a\u9650\u8bbe 0 | `51d` | \u540c\u4e0a |
| `M46` KB \u4fa7\u9000\u56de\u6309\u8868\u67e5 | `51c` / `39c` | \u540c\u4e0a |
| `M47` \u8131\u654f\u8868\u88ab\u622a\u77ed | `51e` | \u540c\u4e0a |"""

NEW_TBL = """| \u53d8\u5f02 | \u9884\u671f\u8f6c\u7ea2 | \u5b9e\u6d4b\uff08\u542b**\u94fe\u5e26\u7ea2**\uff09 |
|---|---|---|
| `M41` \u8bb0\u5f55\u4fa7\u9000\u56de\u6309\u8868\u67e5 | `51a` / `39b` / `51f` | \u2705 `51a`\uff08\u5168 0\uff09+ `39b` + `51f`\uff08stats=None\uff09+ `51d` \u94fe\u5e26\u7ea2 |
| `M42` \u4e0d\u626b\u5b57\u5178\u7684**\u952e** | `51a` | \u2705 `51a` \u7cbe\u786e\u6307\u51fa**\u7b2c 7 \u4f4d**\uff08nested dict KEY\uff09= 0 + `51f`\uff08stats=7 want=8\uff09 |
| `M43` \u4e0d\u5904\u7406 list / tuple | `51a` | \u2705 `51a` \u7cbe\u786e\u6307\u51fa**\u7b2c 8 \u4f4d**\uff08nested list\uff09= 0 + `51c` + `37d` + `51f` |
| `M44` \u4e00\u5f8b\u8fd4\u56de 1\uff08\u8fc7\u5ea6\u6536\u7d27\uff09 | `51b` | \u2705 `51b`\uff08chars=1\uff09+ `37a`/`37b`/`37c`/`37e` \u94fe\u5e26\u7ea2\uff08\u5e72\u51c0\u65f6\u4e5f\u76d6\u7ae0\uff09 |
| `M45` \u6df1\u5ea6\u4e0a\u9650\u8bbe 0 | `51d` | \u2705 `51d`\uff08chars=0\uff09+ `51a`/`51c`/`51f` + `37b`\u2013`37e` \u94fe\u5e26\u7ea2 |
| `M46` KB \u4fa7\u9000\u56de\u6309\u8868\u67e5 | `51c` / `39c` | \u2705 \u4e24\u8005\u5168\u7ea2\uff08`39c` \u62a5\u51fa `{'common.py': True}`\uff09 |
| `M47` \u8131\u654f\u8868\u88ab\u622a\u77ed | `51e` | \u2705 `51e`\uff08`_REDACT_FIELDS=('message','command')`\uff09+ `39d` \u94fe\u5e26\u7ea2 |

**\u94fe\u5e26\u7ea2\uff08\u8bda\u5b9e\u8bb0\u8d26\uff09**\uff1a`M44`/`M45` \u989d\u5916\u70b9\u4eae\u4e86 `37a`\u2013`37e` \u4e94\u6761\u3002
\u8fd9**\u4e0d\u662f\u95ee\u9898**\uff0c\u53cd\u800c\u8bf4\u660e\u4e24\u7ec4\u65ad\u8a00**\u4e92\u8865**\uff1a
`37a`\u2013`37e` \u662f**\u7aef\u5230\u7aef**\u65ad\u8a00\uff08\u771f\u8dd1 `stats` / `report` / `export` \u547d\u4ee4\uff09\uff0c
\u5bf9\u5224\u636e\u7684**\u4efb\u4f55\u9000\u5316**\u90fd\u654f\u611f\uff1b\u800c `51a`/`51c` \u662f**\u7cbe\u786e\u5b9a\u4f4d**\u65ad\u8a00 \u2014\u2014
\u770b `M42`/`M43` \u7684\u8f93\u51fa\uff1a\u5b83\u4eec**\u76f4\u63a5\u8bf4\u51fa\u662f\u54ea\u4e00\u4e2a\u4f4d\u7f6e**\u6f0f\u4e86\uff08\u7b2c 7 \u4f4d / \u7b2c 8 \u4f4d\uff09\uff0c
\u800c `37e` \u53ea\u80fd\u8bf4\u300c\u6570\u5b57\u4e0d\u5bf9\u300d\u3002**\u4e24\u8005\u90fd\u4e0d\u53ef\u7f3a**\u3002

> `M45` \u8fd8\u66b4\u9732\u4e86\u4e00\u4e2a\u503c\u5f97\u8bb0\u7684\u4e8b\u5b9e\uff1a**\u6df1\u5ea6\u4e0a\u9650\u8bbe 0 \u65f6\uff0c\u8fde\u9876\u5c42\u90fd\u626b\u4e0d\u5230** \u2014\u2014
> \u56e0\u4e3a\u9876\u5c42 dict \u7684**\u503c**\u5df2\u7ecf\u5728 `_depth=1`\u3002\u8bf4\u660e\u4e0a\u9650\u662f\u300c**\u5c42\u6570**\u300d\u800c\u975e\u300c\u8282\u70b9\u6570\u300d\uff0c
> \u6545 `8` \u5bf9\u5e94\u300c\u6700\u591a\u626b 8 \u5c42\u5d4c\u5957\u300d\u3002\u8be5\u8bed\u4e49\u5df2\u5199\u8fdb `scan_replacement_chars` \u7684 docstring\u3002"""

assert s.count(OLD_TBL) == 1, "changelog table anchor = %d" % s.count(OLD_TBL)
s = s.replace(OLD_TBL, NEW_TBL, 1)
open(P, "w", encoding="utf-8", newline="").write(s)
print("CHANGELOG \u53cd\u5411\u8bc1\u660e\u8868\u5df2\u586b\u5b9e\u6d4b")
