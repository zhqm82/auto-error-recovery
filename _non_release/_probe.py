# -*- coding: utf-8 -*-
"""缺陷探针（持久化、可重跑）—— auto-error-recovery

为什么保留这份文件：本项目此前每轮反向证明都**现写一个脚本、用完即删**，
缺陷清单随之消失，无法在后续回归中复跑。本文件把它固化为**编号探针**：
每次改代码前/后各跑一次，即可确认「缺陷是否复现 / 修复是否仍生效」。

用法（在工作目录根运行）：
    python -B _non_release/_probe.py          # 全部探针
    python -B _non_release/_probe.py P3 P5    # 只跑指定项

判读：
    每项输出 OK    → 修复在位（探针未触发缺陷路径）
    每项输出 CRASH → 缺陷复现（说明对应修复被回退或未移植）

⚠️ 探针是**毫秒级**的：只调被测函数，**不跑整套**（套件一轮 >60s，
   若「注入 + 长套件」写在同一条命令里，中途被杀会把源文件留在缺陷态）。

来源标注：
    [A] = v1.7.1 第一轮上架前审计修复的缺陷
    [B] = v1.7.2 第二轮审计修复的缺陷（审计「修复」本身）
"""

import os
import shutil
import sys
import tempfile
import traceback

# 自身禁止写 .pyc（v1.7.3）：本脚本会 import 被测模块，若调用者忘了加 -B，
# 就会在**真包** scripts/ 下留 __pycache__，正好触发 _pack_skill.py 的结构闸门。
# 不依赖调用者传参，自己设。
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

HERE = os.path.dirname(os.path.abspath(__file__))              # _non_release
ROOT = os.path.dirname(HERE)                                   # 工作目录根
SCRIPTS = os.path.join(ROOT, "auto-error-recovery", "scripts")
sys.path.insert(0, SCRIPTS)

import common        # noqa: E402
import self_review   # noqa: E402
import error_analyzer  # noqa: E402


def probe(name, fn):
    try:
        fn()
        print("%-6s OK" % name)
        return True
    except Exception:
        print("%-6s CRASH: %s" % (name, traceback.format_exc().splitlines()[-1]))
        return False


# ---------------------------------------------------------------- [B] 族 B
# compute_metrics 裸取字段 → 非字符串 fingerprint / severity 崩溃
# （v1.7.2 发现：v1.7.1 只给 _report_data 加了归一，另两个入口未覆盖，共 50 条路径）


def p1():
    """[B] compute_metrics：fingerprint 非字符串（裸 .strip() → AttributeError）。"""
    common.compute_metrics([{"fingerprint": 123, "status": "open",
                             "severity": "high",
                             "timestamp": "2026-09-26T10:00:00+08:00"}])


def p2():
    """[B] compute_metrics：severity 不可哈希（裸 dict.get → TypeError: unhashable）。"""
    common.compute_metrics([{"fingerprint": "abc", "status": "open",
                             "severity": ["high"],
                             "timestamp": "2026-09-26T10:00:00+08:00"}])


def p3():
    """[B] 非 UTF-8 字节行：坏行应被隔离跳过，好行照常读出（2 条）。"""
    # 用**系统临时目录**而非项目内固定名：进程被杀时不会在项目里留残留
    d = tempfile.mkdtemp(prefix="aer_probe_")
    os.makedirs(d, exist_ok=True)
    try:
        p = os.path.join(d, "errors.jsonl")
        with open(p, "wb") as f:
            f.write(b'{"message": "good1"}\n')
            f.write(b'{"message": "\xd6\xd0\xce\xc4"}\n')      # GBK「中文」
            f.write(b'{"message": "good2"}\n')
        recs = common.read_records(p)
        assert len(recs) == 2, "expected 2 good records, got %d" % len(recs)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# _guardrail_drafts 三处裸取
# ⚠️ 必须造满 min_repeat=3 条：只造 2 条会被 continue 跳过，
#    探针根本没落在字段读取那一行 —— 测试就成了装饰品。
#    （这正是 v1.7.2 中「31b 初版被反向证明证伪」的那条教训。）
def _drafts_with(field, dirty):
    recs = []
    for i in range(3):
        r = {"fingerprint": "fpX", "message": "ModuleNotFoundError: pandas",
             "timestamp": "2026-09-26T10:00:0%d+08:00" % i, "root_cause": "code"}
        r[field] = dirty
        recs.append(dict(r))
    out = self_review._guardrail_drafts(recs)
    assert len(out) == 1, "draft count %d (min_repeat 未满足?)" % len(out)


def p4():
    """[B] _guardrail_drafts：message 非字符串（裸切片 → TypeError）。"""
    _drafts_with("message", 123)


def p5():
    """[B] _guardrail_drafts：fingerprint 非字符串（裸 .strip() → AttributeError）。"""
    _drafts_with("fingerprint", 123)


def p6():
    """[B] _guardrail_drafts：root_cause 不可哈希（裸 dict 键 → TypeError）。"""
    _drafts_with("root_cause", ["x"])


# ---------------------------------------------------------------- [A] 族 A
def p7():
    """[A] 非 dict 行（合法 JSON 但不是对象）：应被过滤，好行照常读出。"""
    d = tempfile.mkdtemp(prefix="aer_probe_")
    os.makedirs(d, exist_ok=True)
    try:
        p = os.path.join(d, "errors.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"message": "good1"}\n')
            f.write('"abc"\n')                                  # 合法 JSON，非对象
            f.write('42\n')
            f.write('{"message": "good2"}\n')
        recs = common.read_records(p)
        assert len(recs) == 2, "expected 2, got %d" % len(recs)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def p8():
    """[A] 连接串口令含 @：整段口令必须被**完整**掩掉，不得残留尾段。

    ⚠️ 判据不能写「明文是否出现」—— 旧实现 `[^@/\\s]+` 会在第一个 `@` 处截断，
    只掩掉 `p`、残留 `ss`，而字面量 `p@ss` 在**泄漏与修复两种情况下都不出现**，
    那种判据**没有判别力**（本探针初版即犯此错，反向证明当场证伪）。
    正确判据：**星号数 = 口令长度**（旧实现 1 个，修复后 4 个）。
    """
    txt = "postgres://alice:p@ss@h/db"
    out, hits = common.redact_text(txt)
    assert "conn_string" in hits, "未命中 conn_string 规则"
    assert len(out) == len(txt), "掩码不等长: %r" % out
    assert out.count("*") == 4, "口令未被完整掩码（残留尾段）: %r" % out


def p9():
    """[A] 脏 redact_rules（不可哈希元素）：不得抛 TypeError。"""
    common.redact_record({"message": "x", "redact_rules": [[1, 2]]})


def p10():
    """[A] 退化反向锁（空白串）：必须被拒绝。

    ⚠️ 必须打**公开入口** `_accept_guardrail`，不能孤立调用内部辅助
    `_validate_guardrail` —— 退化守卫在**调用方**（`_accept_guardrail` L578
    的 `(reverse_lock or "").strip()` + `if not ...`），辅助函数并不承担该契约。
    本探针初版正是孤立调用辅助函数 → 报出**假阳性**（「退化反向锁竟然通过」），
    核实后确认是实现无问题、探针越界。**打错层的探针会制造假缺陷。**
    """
    draft = [{"fingerprint": "fpP10", "kind": "static_rule",
              "regex_draft": r"(?i)widgetcanary", "dominant_root_cause": "c",
              "sample_message": "widgetcanary boom"}]
    recs = [{"fingerprint": "fpP10", "message": "widgetcanary boom"}]
    for degenerate in ("", "   ", "\t\n"):
        r = self_review._accept_guardrail("fpP10", degenerate, draft, recs)
        assert r.get("ok") is False, "退化反向锁 %r 竟然通过安全闸门" % degenerate


def p11():
    """[A] 自定义判据单一出口：all_patterns = 内置 + 叠加层，且**调用时现取**。

    ⚠️ 原实现只断言「长度 ≥ 内置」—— 把 `all_patterns` 改成 `return ERROR_PATTERNS`
    也照样通过，**探针无判别力**（v1.7.3 修复，与 p8 强调的判别力原则自相矛盾）。
    现改为：写一份叠加层 → 长度必须**恰好** +1；清空叠加层 → 必须**立刻**回到内置数
    （后者同时证明「调用时现取」，而不是 import 时固化）。
    """
    import json as _json
    ea = error_analyzer
    base = len(ea.ERROR_PATTERNS)
    _p = ea.custom_patterns_path()
    _bak = open(_p, "rb").read() if os.path.exists(_p) else None
    try:
        with open(_p, "w", encoding="utf-8") as f:
            _json.dump([{"regex": "(?i)probeprobe", "category": "probe"}], f)
        _n1 = len(ea.all_patterns())
        with open(_p, "w", encoding="utf-8") as f:
            _json.dump([], f)
        _n2 = len(ea.all_patterns())
        assert _n1 == base + 1, "叠加层未并入: base=%d got=%d" % (base, _n1)
        assert _n2 == base, "叠加层未「调用时现取」: base=%d got=%d" % (base, _n2)
    finally:
        if _bak is None:
            if os.path.exists(_p):
                os.remove(_p)
        else:
            open(_p, "wb").write(_bak)


PROBES = [
    ("P1", p1), ("P2", p2), ("P3", p3), ("P4", p4), ("P5", p5), ("P6", p6),
    ("P7", p7), ("P8", p8), ("P9", p9), ("P10", p10), ("P11", p11),
]

if __name__ == "__main__":
    want = [a for a in sys.argv[1:] if a.upper().startswith("P")]
    sel = [(n, f) for n, f in PROBES if not want or n in [w.upper() for w in want]]
    if want and not sel:
        # 打错名字时**必须报错**（v1.7.3 修复）。
        # 缺陷背景：原实现遇到未匹配的名字会得到 sel=[]，打印
        # 「0/0 全部 OK —— 修复在位」并 exit 0 —— 这是**最危险的失败方式**：
        # 看起来「检查过了、一切正常」，实际一条探针都没跑。
        print("ERROR: 未匹配到任何探针：%s" % " ".join(want))
        print("       可用：%s" % " ".join(n for n, _ in PROBES))
        sys.exit(2)
    print("探针 %d 项（%s）\n" % (len(sel), "全部" if not want else " ".join(want)))
    oks = [probe(n, f) for n, f in sel]
    bad = [n for (n, _), o in zip(sel, oks) if not o]
    print()
    if bad:
        print("结论：%d/%d 通过；**复现缺陷**: %s" % (len(oks) - len(bad), len(oks), " ".join(bad)))
        sys.exit(1)
    print("结论：%d/%d 全部 OK —— 修复在位" % (len(oks), len(oks)))
