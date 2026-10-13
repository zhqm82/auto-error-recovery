# -*- coding: utf-8 -*-
"""v1.9.8 断言：扩展 45e 元守卫（覆盖 getattr 形态）+ 新增 53a-53g。test/run_all.py 是 CRLF。"""
import os

P = os.path.join("auto-error-recovery", "test", "run_all.py")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

# ============================================================ ① 扩展 45e
OLD_45E = '''                _l45, _r45 = _nd45.values
                if (isinstance(_l45, ast.Attribute)
                        and isinstance(_l45.value, ast.Name) and _l45.value.id == "args"
                        and isinstance(_r45, ast.Constant)
                        and isinstance(_r45.value, (int, float))
                        and not isinstance(_r45.value, bool)):
                    _or45.append("%s:%d args.%s or %r"
                                 % (_f45, _nd45.lineno, _l45.attr, _r45.value))'''

NEW_45E = '''                _l45, _r45 = _nd45.values
                # \u5de6\u64cd\u4f5c\u6570\u6709\u4e24\u79cd\u5f62\u6001\uff08v1.9.8 \u6269\u5c55\uff09\uff1a
                #   \u2460 `args.X`\uff08Attribute\uff09\uff1b
                #   \u2461 `getattr(args, "X", <\u9ed8\u8ba4>)`\uff08Call\uff09\u2014\u2014 \u65e7\u7248**\u53ea\u8ba4 Attribute**\uff0c
                #      \u4e8e\u662f `cmd_guardrails` \u7684 `getattr(args, "days", 30) or 30`
                #      \u9003\u8fc7\u4e86\u672c\u5143\u5b88\u536b\uff0c`--days 0` \u88ab\u9759\u9ed8\u6362\u6210 30\u3002
                #      \u7f3a\u9677\u5b9e\u6d4b\u4e8e v1.9.8\uff08\u9010\u884c\u7cbe\u8bfb self_review.py \u65f6\u8bfb\u51fa\uff09\u3002
                # \u53f3\u64cd\u4f5c\u6570\u4ecd\u9650**\u6570\u5b57\u5b57\u9762\u91cf**\uff1a`or _GUARDRAIL_MIN_REPEAT` \u8fd9\u79cd
                # \u201c\u540c\u540d\u5e38\u91cf\u201d\u4e0d\u662f\u201c\u9ed8\u8ba4\u503c\u517c\u5bb9\u201d\uff0c\u4e0d\u5e94\u88ab\u672c\u5143\u5b88\u536b\u8bef\u62a5\u3002
                _l45_is_args_attr = (
                    isinstance(_l45, ast.Attribute)
                    and isinstance(_l45.value, ast.Name) and _l45.value.id == "args"
                )
                _l45_is_getattr = (
                    isinstance(_l45, ast.Call)
                    and isinstance(_l45.func, ast.Name) and _l45.func.id == "getattr"
                    and len(_l45.args) >= 2
                    and isinstance(_l45.args[0], ast.Name) and _l45.args[0].id == "args"
                )
                if ((_l45_is_args_attr or _l45_is_getattr)
                        and isinstance(_r45, ast.Constant)
                        and isinstance(_r45.value, (int, float))
                        and not isinstance(_r45.value, bool)):
                    _l45_desc = ("args.%s" % _l45.attr) if _l45_is_args_attr else "getattr(args, ...)"
                    _or45.append("%s:%d %s or %r"
                                 % (_f45, _nd45.lineno, _l45_desc, _r45.value))'''

assert s.count(OLD_45E) == 1, "45e anchor = %d" % s.count(OLD_45E)
s = s.replace(OLD_45E, NEW_45E, 1)

# \u540c\u6b65\u66f4\u65b0 45e \u7684\u63cf\u8ff0\u884c
OLD_DESC = '        check("45e no `args.X or <number>` fallback left (explicit 0 must survive)",'
NEW_DESC = ('        # v1.9.8 \u6269\u5c55\uff1a\u540c\u65f6\u76ef `getattr(args, ...) or <number>`\u3002\n'
            '        check("45e no `args.X or <number>` / `getattr(args, ...) or <number>` fallback left",')
assert s.count(OLD_DESC) == 1, "45e desc anchor = %d" % s.count(OLD_DESC)
s = s.replace(OLD_DESC, NEW_DESC, 1)

# ============================================================ ② 新增 53a-53g
ANCHOR = "            # 37f\u3010\u6b63\u5411\u9501\u3011BOM \u7684 CSV \u5fc5\u987b\u80fd**\u6b63\u786e**\u5bfc\u5165\uff08utf-8-sig \u5265 BOM\uff09\u3002"
assert s.count(ANCHOR) == 1, "53 insert anchor = %d" % s.count(ANCHOR)

BLOCK = '''            # ==============================================================
            # 53a-53g\u3010v1.9.8\u3011self_review.py \u9010\u884c\u7cbe\u8bfb\uff08P2-3 \u7b2c\u4e8c\u4efd\u6587\u4ef6\uff09\u7684\u4fee\u590d\u9501\u3002
            #
            # \u672c\u7ec4\u9501\u4e09\u4e2a\u4e0d\u540c\u7c7b\u522b\uff1a
            #   \u00b7 53a\u3000**\u53ea\u4fee\u4e00\u4e2a\u5165\u53e3**\uff1a`guardrails --days 0` \u88ab\u9759\u9ed8\u6362\u6210 30
            #     \u2014\u2014 v1.9.3 \u4fee\u4e86 5 \u5904 `args.days or N`\uff0c\u800c\u8fd9\u4e00\u5904\u662f `getattr(...) or N`\u3002
            #   \u00b7 53b/53c\u3000**\u9759\u9ed8\u5931\u8d25**\uff1a\u672c\u6587\u4ef6 `__main__` \u7f3a `LockTimeout` \u515c\u5e95
            #     \uff08\u53e6\u4e24\u4e2a\u811a\u672c\u90fd\u6709\uff09\u2192 rc=1 + \u88f8\u6808\u3002
            #   \u00b7 53d/53e\u3000**\u8d26\u9762\u4e0e\u5b9e\u9645\u4e0d\u7b26**\uff1a`kept` \u6f0f\u7b97 unreadable\u3002
            #   \u00b7 53g\u3000**\u540c\u4e00\u8bed\u4e49\u4e09\u5904\u5b9e\u73b0**\uff1a\u6210\u529f\u7387\u6536\u655b\u540e\u7684\u4ea4\u53c9\u4e00\u81f4\u6027\u3002
            # ==============================================================
            _d53 = os.path.join(TMP, "sr53")
            os.makedirs(_d53, exist_ok=True)
            _env53 = dict(os.environ, AER_DATA_DIR=_d53, PYTHONDONTWRITEBYTECODE="1")

            def _cli53(script, *args, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env53), timeout=90)

            # 53a\u3010\u6b63\u5411\u9501\u3011`guardrails --days 0` \u5fc5\u987b\u8bda\u5b9e\u62a5 `period_days=0`\u3002
            _r53a = _cli53("self_review.py", "guardrails", "--days", "0", "--dry-run")
            try:
                _j53a = json.loads(_r53a.stdout)
            except Exception:
                _j53a = {}
            check("53a guardrails --days 0 reports period_days=0 (explicit 0 survives)",
                  _j53a.get("period_days") == 0,
                  f"period_days={_j53a.get('period_days')!r} (want 0)")

            # 53b\u3010\u6b63\u5411\u9501\u3011\u62ff\u4e0d\u5230\u9501\u5fc5\u987b\u7ed9 stdout JSON + rc=2\uff08\u4e0d\u5f97\u88f8\u6808\uff09\u3002
            # \u9501\u6587\u4ef6\u91cc\u5199**\u672c\u5957\u4ef6\u8fdb\u7a0b**\u7684 pid\uff08\u5b58\u6d3b\uff09\u2192 \u4e0d\u4f1a\u88ab\u62a2\u5360\uff0c\u6545\u80fd\u903c\u51fa\u8d85\u65f6\u3002
            _d53b = os.path.join(TMP, "sr53b")
            os.makedirs(_d53b, exist_ok=True)
            with open(os.path.join(_d53b, ".aer.lock"), "w", encoding="utf-8") as _f53b:
                _f53b.write("%d 0\\n" % os.getpid())
            _env53b = dict(os.environ, AER_DATA_DIR=_d53b, PYTHONDONTWRITEBYTECODE="1",
                           AER_LOCK_TIMEOUT_SECONDS="0.4")
            _r53b = _cli53("self_review.py", "guardrails", "--dry-run", env=_env53b)
            try:
                _j53b = json.loads(_r53b.stdout)
            except Exception:
                _j53b = {}
            check("53b self_review names a lock timeout as JSON (no bare traceback)",
                  _r53b.returncode == 2 and _j53b.get("error_type") == "lock_timeout"
                  and len(_r53b.stdout) > 0 and "Traceback" not in _r53b.stdout,
                  f"rc={_r53b.returncode} type={_j53b.get('error_type')} "
                  f"stdout={len(_r53b.stdout)}B")

            # 53c\u3010\u53cd\u5411\u9501\u3011\u9501\u53ef\u7528\u65f6**\u4e0d\u5f97**\u51fa lock_timeout\uff08\u9632\u300c\u4e00\u5f8b\u62a5\u9501\u8d85\u65f6\u300d\uff09\u3002
            _r53c = _cli53("self_review.py", "guardrails", "--dry-run")
            try:
                _j53c = json.loads(_r53c.stdout)
            except Exception:
                _j53c = {}
            check("53c no lock_timeout when the lock is free (silence means ok)",
                  _r53c.returncode == 0 and _j53c.get("ok") is True
                  and "error_type" not in _j53c,
                  f"rc={_r53c.returncode} ok={_j53c.get('ok')} type={_j53c.get('error_type')}")

            # 53d\u3010\u6b63\u5411\u9501\u3011`kept` \u5fc5\u987b\u7b49\u4e8e\u76d8\u4e0a**\u5b9e\u9645\u5269\u4f59**\u4efd\u6570\uff08\u542b unreadable\uff09\u3002
            _d53d = os.path.join(TMP, "sr53d")
            _rd53d = os.path.join(_d53d, "reports")
            os.makedirs(_rd53d, exist_ok=True)
            for _i53 in (1, 2, 3, 4):
                open(os.path.join(_rd53d, "2026-01-0%d-weekly.md" % _i53), "w").close()
            os.makedirs(os.path.join(_rd53d, "2026-01-05-weekly.md"), exist_ok=True)
            _env53d = dict(os.environ, AER_DATA_DIR=_d53d, PYTHONDONTWRITEBYTECODE="1")
            _r53d = _cli53("self_review.py", "report", "--days", "7", "--keep", "2", env=_env53d)
            try:
                _j53d = json.loads(_r53d.stdout)
            except Exception:
                _j53d = {}
            _rot53d = _j53d.get("rotated", {})
            _ondisk53d = len(os.listdir(_rd53d))
            check("53d rotated.kept equals what is actually on disk (unreadable included)",
                  _rot53d.get("kept") == _ondisk53d and _ondisk53d == 3,
                  f"kept={_rot53d.get('kept')} on_disk={_ondisk53d} "
                  f"unreadable={_rot53d.get('unreadable')}")

            # 53e\u3010\u53cd\u5411\u9501\u3011\u65e0 unreadable \u65f6 `kept` \u4ecd\u987b\u7b49\u4e8e\u300c\u539f\u6709 - \u5df2\u5220\u300d\uff08\u9632\u8fc7\u5ea6\u4fee\u6b63\uff09\u3002
            _d53e = os.path.join(TMP, "sr53e")
            _rd53e = os.path.join(_d53e, "reports")
            os.makedirs(_rd53e, exist_ok=True)
            for _i53e in (1, 2, 3, 4):
                open(os.path.join(_rd53e, "2026-02-0%d-weekly.md" % _i53e), "w").close()
            _env53e = dict(os.environ, AER_DATA_DIR=_d53e, PYTHONDONTWRITEBYTECODE="1")
            _r53e = _cli53("self_review.py", "report", "--days", "7", "--keep", "2", env=_env53e)
            try:
                _j53e = json.loads(_r53e.stdout)
            except Exception:
                _j53e = {}
            _rot53e = _j53e.get("rotated", {})
            check("53e kept stays correct when nothing is unreadable (no over-correction)",
                  _rot53e.get("kept") == 2 and len(_rot53e.get("removed", [])) == 2
                  and "unreadable" not in _rot53e,
                  f"kept={_rot53e.get('kept')} removed={len(_rot53e.get('removed', []))} "
                  f"unreadable={_rot53e.get('unreadable')}")

            # 53f\u3010\u6b63\u5411\u9501\u3011`--keep` \u8d1f\u6570 \u2192 rc=2 + stdout JSON\u3002
            _r53f = _cli53("self_review.py", "report", "--days", "7", "--keep", "-1")
            try:
                _j53f = json.loads(_r53f.stdout)
            except Exception:
                _j53f = {}
            check("53f report --keep rejects negatives at the argparse boundary",
                  _r53f.returncode == 2 and _j53f.get("error_type") == "usage_error"
                  and len(_r53f.stdout) > 0,
                  f"rc={_r53f.returncode} type={_j53f.get('error_type')}")

            # 53g\u3010\u4ea4\u53c9\u4e00\u81f4\u6027\u9501\u3011\u300c\u6210\u529f\u7387\u300d**\u4e09\u5904**\u5b9e\u73b0\u5fc5\u987b\u7ed9\u540c\u4e00\u7b54\u6848\u3002
            # \u4e09\u5904\uff1a`knowledge_base._success_rate`\uff08top\uff09/ `knowledge_base.cmd_stats` / `self_review._kb_summary`\u3002
            # v1.9.7 \u53ea\u7edf\u4e00\u4e86\u524d\u4e24\u5904\uff0c\u7b2c\u4e09\u5904**\u9760\u5de7\u5408**\u4e00\u81f4 \u2014\u2014 \u9760\u5de7\u5408\u7684\u4e00\u81f4\u4e0d\u662f\u4e00\u81f4\u3002
            _d53g = os.path.join(TMP, "sr53g")
            os.makedirs(_d53g, exist_ok=True)
            _env53g = dict(os.environ, AER_DATA_DIR=_d53g, PYTHONDONTWRITEBYTECODE="1")
            _cli53("knowledge_base.py", "add", "--pattern", "zzq alpha wolfridge",
                   "--fix", "fixone alpha", "--error-type", "code_error", env=_env53g)
            _cli53("knowledge_base.py", "add", "--pattern", "yyq beta stonebridge",
                   "--fix", "fixtwo beta", "--error-type", "code_error", env=_env53g)
            _kbp53g = os.path.join(_d53g, "knowledge_base.json")
            with open(_kbp53g, encoding="utf-8") as _f53g:
                _doc53g = json.load(_f53g)
            for _e53g in _doc53g["entries"]:
                if _e53g["id"] == "kb_0001":
                    _e53g["fail_count"] = 3          # \u771f\u5b9e 0%\uff080/3\uff09
            with open(_kbp53g, "w", encoding="utf-8") as _f53g:
                json.dump(_doc53g, _f53g, ensure_ascii=False)
            _j53g_top = json.loads(_cli53("knowledge_base.py", "top", "--sort", "success_rate",
                                          "--n", "5", env=_env53g).stdout)
            _j53g_stats = json.loads(_cli53("knowledge_base.py", "stats", env=_env53g).stdout)
            _by53g = {e["id"]: e for e in _j53g_top.get("top", [])}
            # \u7b2c\u4e09\u5904\u8d70\u8fdb\u7a0b\u5185\u76f4\u63a5\u8c03\uff08\u5b83\u4e0d\u662f\u72ec\u7acb\u547d\u4ee4\uff09\u3002
            _envbak53g = os.environ.get("AER_DATA_DIR")
            os.environ["AER_DATA_DIR"] = _d53g
            try:
                _il53g = __import__("importlib")
                _sr53g = __import__("self_review")
                _il53g.reload(_sr53g)
                _kb53g = _sr53g._kb_summary()
            finally:
                if _envbak53g is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak53g
            check("53g all three success-rate outlets agree (one semantics, one answer)",
                  _by53g.get("kb_0001", {}).get("success_rate") == 0.0
                  and _by53g.get("kb_0002", {}).get("success_rate") is None
                  and _j53g_stats.get("overall_success_rate") == 0.0
                  and _kb53g.get("overall_success_rate") == 0.0,
                  f"top={ {k: v.get('success_rate') for k, v in _by53g.items()} } "
                  f"stats={_j53g_stats.get('overall_success_rate')} "
                  f"kb_summary={_kb53g.get('overall_success_rate')}")

'''

s = s.replace(ANCHOR, BLOCK + ANCHOR, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("45e 已扩展 + 53a-53g 已插入 (crlf=%s)" % crlf)
