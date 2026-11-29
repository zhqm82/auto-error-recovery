# -*- coding: utf-8 -*-
"""auto-error-recovery 1.7.0 · 并发写入压测（§6 验收口径的可执行兑现）

为什么单独有一个脚本，而不是只靠 test/run_all.py：
`references/version_notes.md` §6 把并发验收口径写死成「并发 4/8/16 各跑 10 轮，
hit_count 与 errors.jsonl 行数必须严格等于并发数」，但这条压测**从来不存在**——
文档因此指向了一个无法执行的验证手段，口径对不对无人能知。第八轮把它补出来，
第一次真跑（16 并发 × 80 轮）就抓到「丢 3 条记录」，正好违反第一铁律「记录优先」。

口径（每轮都必须成立，任何一条不满足即整体失败）：
  1. errors.jsonl 行数 == 并发数        —— 一条都不能丢
  2. 记录 id 互不重复 == 并发数          —— 不能互相覆盖
  3. 退出码 0 的进程数 == 并发数         —— 不能有人空等超时后放弃
  4. 知识库 total_hits == 并发数         —— 自增不能被并发写吞掉
  5. 不可解析行 == 0                     —— 原子写不许留半截
  6. 输出里 lock_timeout == 0            —— 排队失败即数据丢失的前兆
  7. 轮结束后不残留 .aer.lock            —— 正常释放不许留孤儿锁

用法：
  python test/stress_concurrency.py                       # 文档口径：4/8/16 各 10 轮
  python test/stress_concurrency.py --quick                # 冒烟：4 并发 1 轮（套件用）
  python test/stress_concurrency.py --levels 8 --rounds 3  # 自定
  python test/stress_concurrency.py --json                 # 机器可读摘要
  python test/stress_concurrency.py --keep                 # 保留临时数据目录以便复查

安全边界：本脚本**只**在系统临时目录下新建数据目录（并显式注入 AER_DATA_DIR），
绝不读写 ~/auto-error-recovery/。回收时机：所有用例跑完后一次性收掉整棵临时树
（`--keep` 保留以便复查）——不是每个用例各收一次，用例目录彼此隔离、靠路径区分。
回收失败会在 stderr **点名残留**，不用 ignore_errors 假装收尾完成（v1.7.6 · 第十四轮）。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
LOCK_NAME = ".aer.lock"
MSG = ("ModuleNotFoundError: No module named 'requests' in test_login.py "
       "during pytest -q")
PATTERN = "ModuleNotFoundError: No module named"


def _force_remove(p):
    """删掉一个文件或目录；Windows 只读位先 chmod 再试一次。返回「是否已不在盘上」。

    只读属性与「被别的进程占用」是两种成因，混在一起报会让后来者以为发生了权限竞争，
    所以这里单独走一次 chmod（与 common.remove_data_dir_evidence 的处置口径一致）。
    """
    rm = os.rmdir if os.path.isdir(p) else os.remove
    try:
        rm(p)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        pass
    try:
        os.chmod(p, 0o600)
        rm(p)
    except (OSError, AttributeError):
        pass
    return not os.path.exists(p)


def rmtree_named(path):
    """删掉一棵临时树，删不掉的**逐项点名**并返回剩余路径（v1.7.6 · 第十四轮）。

    为什么不是 `shutil.rmtree(path, ignore_errors=True)`：本脚本与 test/run_all.py 此前
    都靠那一句收尾，而被占用 / 只读位 / 安全软件实时扫描任一种情形都会让整棵树静默留在
    %TEMP%——脚本照常回报 ok，「谁创建的东西谁负责收尾」这条本技能自立的铁律在测试侧
    被一句 ignore_errors 抹掉（探针 _p14d R2 实锤）。
    回收失败**不改退出码**：残留是卫生问题，把它做成断言失败会让「AV 恰好扫到」变成随机红；
    但必须打印出来，否则「没收尾」和「收尾了」看起来一模一样。
    """
    try:
        shutil.rmtree(path)
        return []
    except FileNotFoundError:
        return []
    except OSError:
        pass
    survivors = []
    for dp, dirs, files in os.walk(path, topdown=False):
        for name in files + dirs:
            p = os.path.join(dp, name)
            if not _force_remove(p):
                survivors.append(p)
    if not _force_remove(path):
        survivors.append(path)
    return survivors


def _py():
    return sys.executable


def _env(data):
    return dict(os.environ, AER_DATA_DIR=data, PYTHONDONTWRITEBYTECODE="1",
                PYTHONIOENCODING="utf-8")


def _run(data, script, *args, timeout=180):
    return subprocess.run([_py(), os.path.join(SCRIPTS, script)]
                          + [str(a) for a in args],
                          capture_output=True, env=_env(data), timeout=timeout)


def _seed(data):
    """给这个临时库放一条必被 MSG 命中的经验，让 log 走「检索 + 回写」两条写路径。"""
    r = _run(data, "knowledge_base.py", "add", "--pattern", PATTERN,
             "--fix", "python -m pip install requests", "--error-type", "code_error")
    return r.returncode == 0


def _count_rows(path):
    if not os.path.exists(path):
        return 0, 0
    rows = dirty = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rows += 1
            try:
                json.loads(line)
            except ValueError:
                dirty += 1
    return rows, dirty


def _total_hits(data):
    r = _run(data, "knowledge_base.py", "stats")
    try:
        return json.loads(r.stdout.decode("utf-8", "replace")).get("total_hits")
    except (ValueError, AttributeError):
        return None


def one_round(level, data):
    """并发 level 次 `log`，返回本轮的观测值与 violated 列表。"""
    os.makedirs(data, exist_ok=True)
    if not _seed(data):
        return {"seed_failed": True}
    procs = [subprocess.Popen(
        [_py(), os.path.join(SCRIPTS, "error_logger.py"), "log",
         "--type", "code_error", "--message", MSG, "--tool", "pytest",
         "--task", "stress"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(data))
        for _ in range(level)]
    outs = []
    for p in procs:
        try:
            o, _e = p.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            p.kill()
            o, _e = p.communicate()
            o = b'"lock_timeout": child killed after timeout'
        outs.append((p.returncode, (o or b"").decode("utf-8", "replace")))
    rows, dirty = _count_rows(os.path.join(data, "errors.jsonl"))
    ids = set()
    if os.path.exists(os.path.join(data, "errors.jsonl")):
        with open(os.path.join(data, "errors.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    ids.add(json.loads(line)["id"])
                except (ValueError, KeyError):
                    pass
    obs = {
        "level": level,
        "rows": rows,
        "uniq_ids": len(ids),
        "rc0": sum(1 for rc, _o in outs if rc == 0),
        "hits": _total_hits(data),
        "dirty": dirty,
        "timeouts": sum(1 for _rc, o in outs if "lock_timeout" in o),
        "leftover_lock": os.path.exists(os.path.join(data, LOCK_NAME)),
    }
    obs["violations"] = [
        name for name, cond in [
            ("rows", obs["rows"] == level),
            ("uniq_ids", obs["uniq_ids"] == level),
            ("rc0", obs["rc0"] == level),
            ("hits", obs["hits"] == level),
            ("dirty_lines", obs["dirty"] == 0),
            ("lock_timeout", obs["timeouts"] == 0),
            ("orphan_lock", not obs["leftover_lock"]),
        ] if not cond]
    return obs


def main(argv=None):
    ap = argparse.ArgumentParser(description="auto-error-recovery 并发写入压测")
    ap.add_argument("--levels", default="4,8,16", help="并发档位，逗号分隔")
    ap.add_argument("--rounds", type=int, default=10, help="每档跑几轮")
    ap.add_argument("--quick", action="store_true", help="冒烟档：4 并发 1 轮")
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--keep", action="store_true", help="保留临时数据目录")
    args = ap.parse_args(argv)

    levels = [4] if args.quick else [int(x) for x in args.levels.split(",") if x.strip()]
    rounds = 1 if args.quick else args.rounds
    base = tempfile.mkdtemp(prefix="aer-stress-")
    results, failures = [], []
    t0 = time.time()
    try:
        for level in levels:
            for rnd in range(1, rounds + 1):
                data = os.path.join(base, "L%d_r%d" % (level, rnd))
                obs = one_round(level, data)
                obs["round"] = rnd
                results.append(obs)
                if obs.get("seed_failed"):
                    failures.append("level=%d r%d 播种失败（知识库不可写？）" % (level, rnd))
                    continue
                if not args.as_json:
                    print("  level=%-3d r%-3d rows=%d uniq=%d rc0=%d hits=%s dirty=%d "
                          "timeouts=%d 残留锁=%s %s"
                          % (level, rnd, obs["rows"], obs["uniq_ids"], obs["rc0"],
                             obs["hits"], obs["dirty"], obs["timeouts"],
                             "有" if obs["leftover_lock"] else "无",
                             "" if not obs["violations"]
                             else "VIOLATED:" + ",".join(obs["violations"])))
                for v in obs["violations"]:
                    failures.append("level=%d r%d 违反口径：%s" % (level, rnd, v))
    finally:
        if args.keep:
            print("临时数据目录保留于：%s" % base)
        else:
            _left = rmtree_named(base)
            if _left:
                sys.stderr.write("[stress] 临时目录未完全回收，%d 项仍留在磁盘上：%s\n"
                                 % (len(_left), "、".join(_left[:5])))

    summary = {
        "ok": not failures,
        "levels": levels,
        "rounds": rounds,
        "rounds_total": len(results),
        "records_expected": sum(r["level"] for r in results),
        "records_written": sum(r.get("rows", 0) for r in results),
        "violations": failures,
        "seconds": round(time.time() - t0, 1),
    }
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("==== %s：%d 档 × %d 轮 = %d 轮，应写 %d 条 / 实写 %d 条，%.1fs ===="
              % ("PASS" if summary["ok"] else "FAIL", len(levels), rounds,
                 summary["rounds_total"], summary["records_expected"],
                 summary["records_written"], summary["seconds"]))
        for f in failures[:20]:
            print("  FAIL " + f)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
