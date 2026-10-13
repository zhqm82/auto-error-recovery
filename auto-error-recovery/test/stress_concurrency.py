#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""并发压测装置：把 references/version_notes.md §6 的**文档口径**变成**可执行的兑现**。

## 它为什么存在

`references/version_notes.md` §6 早就把并发验收口径写死成

    并发 4/8/16 各跑 10 轮，hit_count 与 errors.jsonl 行数必须严格等于并发数。

但这条压测**从来不存在** —— 文档因此指向了一个无法执行的验证手段，
口径对不对无人能知。这与下游分支踩到的同一类问题同源：
**文档写死的动作必须有可执行兑现**（「文档口径必须有可执行兑现」的元守卫）。

本文件是那句话的兑现。第一次真跑就把「文档说的 7 条不变式」逐条落到可判定的形式上。

## 安全边界（硬约束，写在这里而不是只写在注释里）

**只在系统临时目录建数据目录**，通过 `AER_DATA_DIR` 显式注入；
**绝不读写 `~/auto-error-recovery/` 或项目内的任何真实数据目录**。
每次运行前在临时区新建一个带随机后缀的目录，运行后清理。

## 为什么「并发正确性不进 test/run_all.py」

竞态不可重复，真实并发用例放进常规套件只会得到**偶发红/绿**，
反而比没有断言更糟（与 `19f` 的取舍一致）。
故：本装置独立运行；套件内只放 **`--quick` 档冒烟**（4 并发 1 轮，确定性足够）。
约定：套件里的默认档位必须与本文件 `DEFAULT_LEVELS / DEFAULT_ROUNDS` **一致**，
由套件内的元守卫 `42a` 锁死，防止「文档说的档位」与「脚本真跑的档位」漂移。

## 7 条不变式（每轮都必须成立）

    1. errors.jsonl 行数 == 并发数        一条都不能丢（第一铁律「记录优先」）
    2. 记录 id 互不重复 == 并发数          不能互相覆盖
    3. 退出码 0 且输出 ok==True 的进程数 == 并发数   不能有人空等超时后放弃
    4. 知识库 total_hits 净增 == 并发数    自增不能被并发写吞掉（consult 幂等性的端到端验证）
    5. 不可解析行 == 0                     原子写不许留半截
    6. 输出里 lock_timeout == 0            排队失败即数据丢失的前兆
    7. 轮结束后不残留 .aer.lock            正常释放不许留孤儿锁

## 三条口径修正（与下游分支的差异，按**我们的**锁语义重定）

下游分支的 7 条里有两处直接照搬会对我们**误报**，第三处是我们特有的护栏：

  · **不变式 3**：他们要求「退出码 0 的进程数 == 并发数」。我们的 `file_lock`
    在**拿不到锁时宁可显式失败**（`LockTimeout` → 主入口包成
    `{"ok":false,"error_type":"lock_timeout"}`），这是**设计意图**而非缺陷。
    故我们的判据是「**要么成功、要么明确报 lock_timeout**」，
    而不是「必须全部成功」—— 后者会把「正确的拒绝」判成缺陷。
    同时不变式 6 单独盯「lock_timeout 在**没有长时持有者**的压测里必须为 0」，
    两条合起来才既不放过真丢失、也不误伤正确的拒绝。

  · **不变式 4**：他们用「知识库 total_hits == 并发数」。我们的 `hit_count`
    自增只在**检索命中**时发生，且 `consult` 的 `record=False` 分支不记账——
    冷启动时没有已存在的条目可命中，total_hits 恒为 0，这条会**假红**。
    故先播种一条能命中所有并发消息的条目，再要求净增 == 并发数。

  · **新增**：压测的消息**互不相同**（不带共享前缀），避免「重复错误检测」
    把它们串成一条；同时每条消息都命中同一条已播种的种子条目（验证 `consult` 幂等）。

## 用法

    python test/stress_concurrency.py               # 默认档：4/8/16 × 10 轮（发布验收）
    python test/stress_concurrency.py --quick       # 4 并发 × 1 轮（套件冒烟）
    python test/stress_concurrency.py --levels 4,8 --rounds 3
"""

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
PY = sys.executable

# 测试侧共用的临时目录回收出口（单一实现：与 run_all.py 共用同一个模块）
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import _cleanup  # noqa: E402  （必须在 sys.path 就绪之后导入）

# 默认档位 —— **必须与 test/run_all.py 的断言 42a 保持一致**（元守卫锁死漂移）。
DEFAULT_LEVELS = (4, 8, 16)
DEFAULT_ROUNDS = 10
QUICK_LEVELS = (4,)
QUICK_ROUNDS = 1

# 种子条目的 pattern/fix —— 所有并发消息都会命中它（验证 consult 的命中自增）。
SEED_PATTERN = "stress seed: concurrent hit recount probe alpha beta gamma"
SEED_FIX = "seed entry for concurrency stress; every message must match it"

# 压测时把锁阈值收紧，避免真出问题时干等 10s × 每进程：
#   timeout 调小 → 拒绝来得快，压测更快更稳；stale 调大 → 绝不因压测自身耗时触发陈旧抢占。
STRESS_ENV = {
    "AER_LOCK_TIMEOUT_SECONDS": "3",
    "AER_LOCK_STALE_SECONDS": "600",
}


def _mk_data_dir(tag):
    """在**系统临时区**新建一个一次性数据目录。绝不触碰真实数据目录。"""
    root = tempfile.mkdtemp(prefix="aer_stress_%s_" % tag)
    return root


def _env_for(data_dir):
    env = dict(os.environ)
    env["AER_DATA_DIR"] = data_dir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(STRESS_ENV)
    return env


def _run_cli(env, script, *args, timeout=60):
    return subprocess.run(
        [PY, "-S", os.path.join(SCRIPTS, script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, timeout=timeout,
    )


def _read_jsonl(path):
    """返回 (可解析的对象列表, 不可解析行数)。文件不存在时返回 ([], 0)。"""
    objs, bad = [], 0
    if not os.path.exists(path):
        return objs, bad
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                v = json.loads(line)
            except Exception:
                bad += 1
                continue
            if isinstance(v, dict):
                objs.append(v)
            else:
                bad += 1
    return objs, bad


def _error_log_path(data_dir):
    return os.path.join(data_dir, "errors.jsonl")


def _kb_path(data_dir):
    return os.path.join(data_dir, "knowledge_base.json")


def _load_kb(data_dir):
    p = _kb_path(data_dir)
    if not os.path.exists(p):
        return {"entries": []}
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {"entries": []}
    except Exception:
        return {"entries": []}


def _kb_total_hits(data_dir):
    kb = _load_kb(data_dir)
    total = 0
    for e in kb.get("entries", []):
        if isinstance(e, dict):
            try:
                total += int(e.get("hit_count") or 0)
            except Exception:
                pass
    return total


def _spawn_concurrent(env, messages, tag):
    """并发启动 N 个 `log` 进程，返回每个进程的 (rc, stdout)。

    用 Popen 一次性全部启动（不是 run 串行），才是真并发；随后统一 wait。
    """
    procs = []
    for i, msg in enumerate(messages):
        p = subprocess.Popen(
            [PY, "-S", os.path.join(SCRIPTS, "error_logger.py"), "log",
             "--message", msg, "--type", "other",
             "--task", "%s-%d" % (tag, i)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env,
        )
        procs.append(p)
    results = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        results.append((p.returncode, out or "", err or ""))
    return results


# ---------------------------------------------------------------------------
# 判定层：与「怎么跑」解耦，只吃一份**轮次快照**（纯函数、无副作用）。
#
# 为什么必须抽出来：7 条不变式若只写在「真并发」的收尾里，就无法**逐项点亮**——
# 真并发是黑盒，某条不变式没红，你分不清是「实现正确」还是「该条判据失灵」。
# 抽成纯函数后，`--self-test` 可以逐条构造**只让一条违反**的快照，
# 确认每条不变式**单独**能红（本项目「清单类判据四条纪律」的第 1 条）。
# ---------------------------------------------------------------------------

INVARIANTS = ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7")


def check_invariants(d):
    """对一份轮次快照判定 7 条不变式；返回失败列表（空 = 全通过）。

    快照字段：
        level         本轮并发数
        new_lines     本轮新增的 errors.jsonl 行数
        new_unique    本轮新增且互不重复的记录 id 数
        ok_flags      输出 ok==True 的进程数
        lock_timeouts 输出含 lock_timeout 的进程数
        hits_delta    知识库 total_hits 净增
        bad_lines     不可解析行数
        orphan_lock   轮结束后是否残留 .aer.lock
    """
    level = d["level"]
    failures = []
    # INV1：一条都不能丢（第一铁律「记录优先」）
    if d["new_lines"] != level:
        failures.append("INV1 lines: got %d, want %d" % (d["new_lines"], level))
    # INV2：id 互不重复（不能互相覆盖）
    if d["new_unique"] != level:
        failures.append("INV2 unique ids: got %d, want %d" % (d["new_unique"], level))
    # INV3：每个进程必须有明确结局——成功，或明确报 lock_timeout。
    #       我们的语义是「拿不到锁宁可失败也不静默丢数据」，故 lock_timeout 本身
    #       不算缺陷；但**既不成功、也不报 lock_timeout** 的进程是缺陷。
    if d["ok_flags"] + d["lock_timeouts"] != level:
        failures.append("INV3 rc/outcome: ok=%d lock_timeout=%d, want sum=%d"
                        % (d["ok_flags"], d["lock_timeouts"], level))
    # INV4：知识库自增净增 == 并发数（consult 幂等性的端到端验证）
    if d["hits_delta"] != level:
        failures.append("INV4 hits delta: got %d, want %d" % (d["hits_delta"], level))
    # INV5：不可解析行为 0（原子写不许留半截）
    if d["bad_lines"] != 0:
        failures.append("INV5 unparsable lines: %d" % d["bad_lines"])
    # INV6：无长时持有者时，不许有人排队失败
    if d["lock_timeouts"] != 0:
        failures.append("INV6 lock_timeout: %d (no long holder should exist)"
                        % d["lock_timeouts"])
    # INV7：不残留孤儿锁（正常释放）
    if d["orphan_lock"]:
        failures.append("INV7 orphan .aer.lock left behind")
    return failures


def _healthy_snapshot(level=4):
    """一份**完全健康**的轮次快照（7 条全过）—— 逐项点亮的基线。"""
    return {
        "round": 1, "level": level,
        "new_lines": level, "new_unique": level,
        "rc_ok": level, "ok_flags": level, "lock_timeouts": 0,
        "hits_delta": level, "bad_lines": 0, "elapsed": 0.5,
        "orphan_lock": False, "seed_id": "kb_0001",
    }


def self_test():
    """逐项点亮：确认 **7 条不变式每条单独都能红**（且基线全绿）。

    做法：从健康基线出发，每次只把一个字段改成违反值，要求**恰好一条**不变式报红。
    「恰好一条」是关键 —— 若改一个字段却红了三条，说明判据之间耦合，
    将来真出问题时无法定位；若一条都没红，说明该条判据是装饰品。
    """
    base = _healthy_snapshot()
    base_fail = check_invariants(base)
    ok_all = []
    ok_all.append(("BASE healthy snapshot passes all 7", not base_fail, "; ".join(base_fail)))

    # 每条不变式对应「只破坏它的一个字段改动」。
    # INV3 与 INV6 共享 lock_timeouts 字段，故 INV6 的用例同时把 ok_flags 调到
    # level-1，让 INV3 的等式仍然成立 —— 这样「只有 INV6 红」才成为可能，
    # 从而证明两条判据各自独立、不互相掩盖。
    def _inv6_break(d):
        d["lock_timeouts"] = 1
        d["ok_flags"] = d["level"] - 1

    cases = [
        ("INV1", lambda d: d.update(new_lines=d["level"] - 1)),
        ("INV2", lambda d: d.update(new_unique=d["level"] - 1)),
        ("INV3", lambda d: d.update(ok_flags=d["level"] - 1)),
        ("INV4", lambda d: d.update(hits_delta=d["level"] - 1)),
        ("INV5", lambda d: d.update(bad_lines=1)),
        ("INV6", _inv6_break),
        ("INV7", lambda d: d.update(orphan_lock=True)),
    ]
    for name, mutate in cases:
        d = _healthy_snapshot()
        mutate(d)
        fails = check_invariants(d)
        hit = [f for f in fails if f.startswith(name)]
        others = [f for f in fails if not f.startswith(name)]
        ok_all.append(("%s individually lit (exactly this one fires)" % name,
                       len(hit) == 1 and not others,
                       "fails=%r" % (fails,)))

    print("-" * 72)
    print("自测（不变式判据的逐项点亮）")
    bad = 0
    for name, ok, detail in ok_all:
        print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                             "" if ok else "  -- " + detail))
        if not ok:
            bad += 1
    print("-" * 72)
    if bad:
        print("==== FAIL：%d 条自测未通过 ====" % bad)
        return 1
    print("==== OK：7 条不变式全部逐项点亮 ====")
    return 0


def run_one_round(data_dir, level, rnd, seed_id):
    """跑一轮：level 个并发 `log`，随后逐条核对 7 条不变式。

    返回 (ok, detail_dict)。ok=False 时 detail 里给出失败原因。
    """
    env = _env_for(data_dir)
    log_path = _error_log_path(data_dir)

    before_lines, _ = _read_jsonl(log_path)
    before_ids = {r.get("id") for r in before_lines}
    before_hits = _kb_total_hits(data_dir)

    # 消息互不相同（避免重复检测串联），但都以种子 pattern 为前缀（保证命中 → 自增）。
    stamp = "%d-%d-%d" % (rnd, level, random.randint(0, 10 ** 9))
    messages = ["%s [%s #%d]" % (SEED_PATTERN, stamp, i) for i in range(level)]

    t0 = time.time()
    results = _spawn_concurrent(env, messages, "r%dl%d" % (rnd, level))
    elapsed = time.time() - t0

    after_lines, bad_lines = _read_jsonl(log_path)
    after_ids = [r.get("id") for r in after_lines]
    after_hits = _kb_total_hits(data_dir)

    rc_ok = sum(1 for rc, _, _ in results if rc == 0)
    ok_flags = 0
    lock_timeouts = 0
    for rc, out, err in results:
        blob = (out or "") + (err or "")
        # ⚠️ 不能取 stdout 的「最后一行」：主入口用 json.dumps(..., indent=2) 输出
        # **格式化多行 JSON**，末行是 `}`，单独解析必然失败。
        # 实测：这会让 ok 恒为 0，从而把「全部成功」误判成 INV3 违规（假红）。
        # 整段解析才是正确读法（顺带容忍 JSON 之后的收尾提示行）。
        parsed = None
        text = (out or "").strip()
        if text:
            try:
                parsed = json.loads(text)
            except Exception:
                # 回落到「第一个 `{` 到最后一个 `}`」的切片，容忍前后附加输出
                try:
                    lo, hi = text.find("{"), text.rfind("}")
                    parsed = json.loads(text[lo:hi + 1]) if lo >= 0 and hi > lo else None
                except Exception:
                    parsed = None
        if isinstance(parsed, dict) and parsed.get("ok") is True:
            ok_flags += 1
        if "lock_timeout" in blob or "LockTimeout" in blob:
            lock_timeouts += 1

    new_lines = len(after_lines) - len(before_lines)
    new_unique = len({i for i in after_ids if i not in before_ids})

    detail = {
        "round": rnd, "level": level,
        "new_lines": new_lines, "new_unique": new_unique, "level_n": level,
        "rc_ok": rc_ok, "ok_flags": ok_flags,
        "hits_delta": after_hits - before_hits,
        "bad_lines": bad_lines,
        "lock_timeouts": lock_timeouts,
        "elapsed": round(elapsed, 2),
        "orphan_lock": os.path.exists(os.path.join(data_dir, ".aer.lock")),
        "seed_id": seed_id,
    }

    failures = check_invariants(detail)
    detail["failures"] = failures
    return (not failures), detail


def main():
    ap = argparse.ArgumentParser(description="auto-error-recovery 并发压测")
    ap.add_argument("--quick", action="store_true",
                    help="4 并发 1 轮（套件冒烟档）")
    ap.add_argument("--levels", default=None, help="逗号分隔的并发档位，如 4,8,16")
    ap.add_argument("--rounds", type=int, default=None, help="每档轮数")
    ap.add_argument("--keep", action="store_true", help="保留临时数据目录（排障用）")
    ap.add_argument("--self-test", action="store_true",
                    help="只跑判据自测（7 条不变式逐项点亮），不跑真并发")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    if args.quick:
        levels = list(QUICK_LEVELS)
        rounds = QUICK_ROUNDS
    else:
        levels = ([int(x) for x in args.levels.split(",") if x.strip()]
                  if args.levels else list(DEFAULT_LEVELS))
        rounds = args.rounds if args.rounds is not None else DEFAULT_ROUNDS

    root = _mk_data_dir("run")
    data_dir = os.path.join(root, "data")
    os.makedirs(data_dir, exist_ok=True)

    print("并发压测：档位 %s × %d 轮" % (levels, rounds))
    print("数据目录（临时区，绝不触碰真实数据）：%s" % data_dir)

    all_failures = []
    try:
        # 播种：建一条**所有并发消息都会命中**的条目，用于验证 consult 的命中自增。
        env = _env_for(data_dir)
        seed = _run_cli(env, "knowledge_base.py", "add",
                        "--pattern", SEED_PATTERN, "--fix", SEED_FIX,
                        "--error-type", "other", "--force")
        seed_id = None
        try:
            seed_id = (json.loads(seed.stdout) or {}).get("id")
        except Exception:
            pass
        if not seed_id:
            print("[FAIL] 无法播种知识库条目，压测无法验证不变式 4")
            print("       stdout=%r" % (seed.stdout or "")[:300])
            print("       stderr=%r" % (seed.stderr or "")[:300])
            return 2

        # 把种子的 hit_count 归零，使净增可判定（add 自身可能带了初始计数）。
        kb = _load_kb(data_dir)
        for e in kb.get("entries", []):
            if isinstance(e, dict):
                e["hit_count"] = 0
        with open(_kb_path(data_dir), "w", encoding="utf-8") as f:
            json.dump(kb, f, ensure_ascii=False, indent=2)
        print("已播种条目 id=%s（hit_count 归零）" % seed_id)
        print("-" * 72)

        t_start = time.time()
        total_rounds = 0
        for level in levels:
            for rnd in range(1, rounds + 1):
                ok, detail = run_one_round(data_dir, level, rnd, seed_id)
                total_rounds += 1
                tag = "PASS" if ok else "FAIL"
                line = ("[%s] L=%-3d R=%-3d lines=%d ids=%d hits+%d rc_ok=%d "
                        "lkt=%d bad=%d orphan=%s %.2fs") % (
                    tag, level, rnd, detail["new_lines"], detail["new_unique"],
                    detail["hits_delta"], detail["rc_ok"], detail["lock_timeouts"],
                    detail["bad_lines"], detail["orphan_lock"], detail["elapsed"])
                print(line)
                if not ok:
                    for f in detail["failures"]:
                        print("        -- %s" % f)
                    all_failures.append((level, rnd, detail))

        print("-" * 72)
        print("总轮数 %d，总耗时 %.1fs" % (total_rounds, time.time() - t_start))
        if all_failures:
            print("==== FAIL：%d/%d 轮违反不变式 ====" % (len(all_failures), total_rounds))
            return 1
        print("==== OK：%d/%d 轮全部满足 7 条不变式 ====" % (total_rounds, total_rounds))
        return 0
    finally:
        if args.keep:
            print("保留数据目录：%s" % root)
        else:
            # 收尾不许静默失败（v1.9.1）：旧写法 `rmtree(root, ignore_errors=True)` 会在
            # 被占用 / 只读位 / 杀软扫描时把整棵树留在 %TEMP%，而脚本照常回报 ok。
            # 单一出口见 `_cleanup.rmtree_named`：删不掉逐项点名，但不改退出码。
            _left = _cleanup.rmtree_named(root)
            if _left:
                sys.stderr.write("[stress] 临时目录未完全回收，%d 项仍留在磁盘上：%s\n"
                                 % (len(_left), "、".join(_left[:5])))


if __name__ == "__main__":
    sys.exit(main())
