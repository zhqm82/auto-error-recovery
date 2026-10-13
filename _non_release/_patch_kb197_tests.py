# -*- coding: utf-8 -*-
"""P2-3 第一份文件（knowledge_base.py）的断言：52a-52h（8 条）。test/run_all.py 是 CRLF。"""
import os

P = os.path.join("auto-error-recovery", "test", "run_all.py")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

ANCHOR = "            # 37f\u3010\u6b63\u5411\u9501\u3011BOM \u7684 CSV \u5fc5\u987b\u80fd**\u6b63\u786e**\u5bfc\u5165\uff08utf-8-sig \u5265 BOM\uff09\u3002"
assert s.count(ANCHOR) == 1, "anchor = %d" % s.count(ANCHOR)

BLOCK = '''            # ==============================================================
            # 52a-52h\u3010v1.9.7\u3011knowledge_base.py \u9010\u884c\u7cbe\u8bfb\uff08P2-3 \u7b2c\u4e00\u4efd\u6587\u4ef6\uff09\u7684\u4fee\u590d\u9501\u3002
            #
            # \u672c\u7ec4\u9501\u7684\u662f\u4e24\u4e2a\u4e0d\u540c\u7684\u7f3a\u9677\u7c7b\uff1a
            #   \u00b7 52a/52b\u3000**\u53ea\u4fee\u4e00\u4e2a\u5165\u53e3**\uff1a`cmd_add --force` \u5728 v1.7.3 \u5df2\u4fee
            #     \uff08\u4f20 include_stale=True\uff09\uff0c\u800c `cmd_import` \u7684 merge \u5206\u652f**\u6f0f\u4e86**\u3002
            #   \u00b7 52c-52e\u3000**\u540c\u4e00\u8bed\u4e49\u4e24\u5904\u5b9e\u73b0**\uff08\u7b2c 9 \u6b21\uff09\uff1a\u96f6\u6837\u672c\u7684\u300c\u6210\u529f\u7387\u300d
            #     \u5728 `_success_rate` \u91cc\u662f 0.0\u3001\u5728 `cmd_stats` \u91cc\u662f None\u3002
            #   \u00b7 52f\u3000\u53c2\u6570\u53e3\u5f84\u4e0d\u7edf\u4e00\uff1a`--min-hits` \u7528 type=int\uff0c\u653e\u884c\u8d1f\u6570\u3002
            #   \u00b7 52g/52h\u3000**\u9759\u9ed8\u5931\u8d25**\uff1aconsult \u91cd\u8bd5\u8017\u5c3d\u540e\u9759\u9ed8\u4e22\u4e00\u6b21\u547d\u4e2d\u3002
            # ==============================================================
            _d52 = os.path.join(TMP, "kb52")
            os.makedirs(_d52, exist_ok=True)
            _env52 = dict(os.environ, AER_DATA_DIR=_d52, PYTHONDONTWRITEBYTECODE="1")

            def _cli52(script, *args):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(args),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=_env52, timeout=90)

            # 52a\u3010\u6b63\u5411\u9501 \u00b7 \u672c\u7ec4\u6838\u5fc3\u3011import --mode merge \u4e0e**\u5df2 stale \u7684\u6761\u76ee**\u5185\u5bb9\u76f8\u540c\u65f6\uff0c
            # \u5fc5\u987b**\u5e76\u5165**\uff08merged_duplicates=1\u3001total \u4e0d\u53d8\uff09\uff0c\u800c\u4e0d\u662f\u65b0\u589e\u4e00\u6761\u3002
            _pat52 = "zzq alpha wolfridge"
            _cli52("knowledge_base.py", "add", "--pattern", _pat52, "--fix", "fixone alpha",
                   "--error-type", "code_error")
            _cli52("knowledge_base.py", "mark-stale", "--id", "kb_0001", "--reason", "\u5df2\u4e0d\u9002\u7528")
            _imp52 = os.path.join(_d52, "imp52.json")
            with open(_imp52, "w", encoding="utf-8") as _f:
                json.dump([{"pattern": _pat52, "fix": "fixone alpha", "error_type": "code_error"}],
                          _f, ensure_ascii=False)
            _r52a = _json(_cli52("knowledge_base.py", "import", "--file", _imp52, "--mode", "merge"))
            _s52a = _json(_cli52("knowledge_base.py", "stats"))
            check("52a import merge merges into a STALE entry instead of duplicating it",
                  _r52a.get("added") == 0 and _r52a.get("merged_duplicates") == 1
                  and _s52a.get("total_entries") == 1,
                  f"added={_r52a.get('added')} merged={_r52a.get('merged_duplicates')} "
                  f"total={_s52a.get('total_entries')} (want 0/1/1)")

            # 52b\u3010\u53cd\u5411\u9501\u3011\u4e0e **active** \u6761\u76ee\u5185\u5bb9\u76f8\u540c\u65f6\u4ecd\u987b\u5e76\u5165 \u2014\u2014
            # \u9632\u300c\u4e3a\u4e86\u4fee stale \u800c\u628a active \u7684\u884c\u4e3a\u4e5f\u6539\u4e86\u300d\uff08\u8fc7\u5ea6\u6536\u7d27\u7684\u53cd\u5411\u9762\uff09\u3002
            _pat52b = "yyq beta stonebridge"
            _cli52("knowledge_base.py", "add", "--pattern", _pat52b, "--fix", "fixtwo beta",
                   "--error-type", "code_error")
            _imp52b = os.path.join(_d52, "imp52b.json")
            with open(_imp52b, "w", encoding="utf-8") as _f:
                json.dump([{"pattern": _pat52b, "fix": "fixtwo beta", "error_type": "code_error"}],
                          _f, ensure_ascii=False)
            _r52b = _json(_cli52("knowledge_base.py", "import", "--file", _imp52b, "--mode", "merge"))
            _s52b = _json(_cli52("knowledge_base.py", "stats"))
            check("52b import merge still merges into an ACTIVE entry (no behaviour change)",
                  _r52b.get("added") == 0 and _r52b.get("merged_duplicates") == 1
                  and _s52b.get("total_entries") == 2,
                  f"added={_r52b.get('added')} merged={_r52b.get('merged_duplicates')} "
                  f"total={_s52b.get('total_entries')} (want 0/1/2)")

            # 52c\u3010\u6b63\u5411\u9501\u3011\u96f6\u6837\u672c\uff08\u4ece\u672a\u88ab\u9a8c\u8bc1\uff09\u7684 success_rate \u5fc5\u987b\u4e3a None\u3001sample_size=0\u3002
            # \u6b64\u523b\u5e93\u4e2d kb_0001\uff08stale\uff09\u4e0e kb_0002\uff08active\uff09\u90fd\u662f\u96f6\u6837\u672c\u3002
            _t52c = _json(_cli52("knowledge_base.py", "top", "--sort", "success_rate", "--n", "5"))
            _by52c = {e["id"]: e for e in _t52c.get("top", [])}
            check("52c zero-sample success_rate is None with sample_size=0 (not a fake 0.0)",
                  _by52c.get("kb_0002", {}).get("success_rate") is None
                  and _by52c.get("kb_0002", {}).get("sample_size") == 0,
                  f"kb_0002={_by52c.get('kb_0002')}")

            # 52d\u3010\u6b63\u5411\u9501 \u00b7 \u4ea4\u53c9\u4e00\u81f4\u6027\u3011\u540c\u4e00\u5e93\u3001\u540c\u4e00\u72b6\u6001\u4e0b\uff0c
            # `stats.overall_success_rate` \u4e0e `top` \u7684\u96f6\u6837\u672c\u7ed3\u8bba**\u5fc5\u987b\u4e00\u81f4** \u2014\u2014
            # \u8fd9\u6b63\u662f\u7f3a\u9677\u7684\u6838\u5fc3\uff08\u4e24\u5904\u5b9e\u73b0\u3001\u4e24\u4e2a\u7b54\u6848\uff09\u3002
            _st52 = _json(_cli52("knowledge_base.py", "stats"))
            check("52d stats and top agree on the zero-sample verdict (one semantics, one answer)",
                  _st52.get("overall_success_rate") is None
                  and _by52c.get("kb_0002", {}).get("success_rate") is None,
                  f"stats={_st52.get('overall_success_rate')} "
                  f"top={_by52c.get('kb_0002', {}).get('success_rate')}")

            # 52e\u3010\u53cd\u5411\u9501\u3011\u6709\u6837\u672c\u65f6\u5fc5\u987b\u7ed9**\u771f\u503c**\uff0c\u4e14\u4e0e\u96f6\u6837\u672c**\u53ef\u533a\u5206**\uff08\u9632\u300c\u4e00\u5f8b None\u300d\uff09\u3002
            # \u628a kb_0002 \u9020\u6210\u300c\u6709\u6837\u672c\u4e14\u771f\u5b9e 0%\u300d\uff080/3\uff09\uff0c\u53e6\u52a0\u4e00\u6761\u96f6\u6837\u672c\u7684 kb_0003\u3002
            _cli52("knowledge_base.py", "add", "--pattern", "xxq gamma riverbridge",
                   "--fix", "fixthree gamma", "--error-type", "code_error")
            _kbpath52 = os.path.join(_d52, "knowledge_base.json")
            with open(_kbpath52, encoding="utf-8") as _f:
                _doc52 = json.load(_f)
            for _e52 in _doc52["entries"]:
                if _e52["id"] == "kb_0002":
                    _e52["fail_count"] = 3
            with open(_kbpath52, "w", encoding="utf-8") as _f:
                json.dump(_doc52, _f, ensure_ascii=False)
            _t52e = _json(_cli52("knowledge_base.py", "top", "--sort", "success_rate", "--n", "5"))
            _by52e = {e["id"]: e for e in _t52e.get("top", [])}
            check("52e sampled entry keeps its real rate; zero-sample stays None (distinguishable)",
                  _by52e.get("kb_0002", {}).get("success_rate") == 0.0
                  and _by52e.get("kb_0002", {}).get("sample_size") == 3
                  and _by52e.get("kb_0003", {}).get("success_rate") is None
                  and _by52e.get("kb_0003", {}).get("sample_size") == 0,
                  f"kb_0002={_by52e.get('kb_0002')} kb_0003={_by52e.get('kb_0003')}")

            # 52f\u3010\u6b63\u5411\u9501\u3011`--min-hits` \u8d1f\u6570\u5fc5\u987b\u5728 argparse \u8fb9\u754c\u88ab\u6321\uff08rc=2 + stdout JSON\uff09\u3002
            _p52f = _cli52("knowledge_base.py", "prune", "--min-hits", "-1")
            try:
                _j52f = json.loads(_p52f.stdout)
            except Exception:
                _j52f = {}
            check("52f prune --min-hits rejects negatives at the argparse boundary",
                  _p52f.returncode == 2 and _j52f.get("error_type") == "usage_error"
                  and len(_p52f.stdout) > 0,
                  f"rc={_p52f.returncode} stdout={len(_p52f.stdout)}B type={_j52f.get('error_type')}")

            # 52g\u3010\u6b63\u5411\u9501\u3011consult \u91cd\u8bd5\u8017\u5c3d\u5fc5\u987b**\u70b9\u540d**\uff08\u4e0d\u5f97\u9759\u9ed8\u4e22\u4e00\u6b21\u547d\u4e2d\uff09\u3002
            # \u7528\u6a21\u62df\u300c\u843d\u76d8\u6c38\u8fdc\u4e0d\u751f\u6548\u300d\u903c\u51fa\u91cd\u8bd5\u8017\u5c3d\u3002
            # \u26a0\ufe0f \u8fdb\u7a0b\u5185 import \u4e0d\u8d70\u5b50\u8fdb\u7a0b\u73af\u5883\uff0c\u6545\u9700**\u4e34\u65f6\u6539 os.environ**\uff08\u5df2\u77e5\u73af\u5883\u9677\u9631\uff09\u3002
            _envbak52 = os.environ.get("AER_DATA_DIR")
            _io52 = __import__("io")
            _il52 = __import__("importlib")
            os.environ["AER_DATA_DIR"] = _d52
            try:
                import knowledge_base as _kb52
                _il52.reload(_kb52)
                _real_save52 = _kb52.save_kb
                _kb52.save_kb = lambda kb: None
                _buf52 = _io52.StringIO()
                _olderr52 = sys.stderr
                sys.stderr = _buf52
                try:
                    _tips52 = _kb52.consult("xxq gamma riverbridge", min_score=0.1, top=2)
                finally:
                    sys.stderr = _olderr52
                    _kb52.save_kb = _real_save52
                check("52g consult names it when the hit-count write never confirms",
                      "\u843d\u76d8\u672a\u786e\u8ba4" in _buf52.getvalue() and len(_tips52) >= 1,
                      f"tips={len(_tips52)} stderr={_buf52.getvalue()[:70]!r}")
            finally:
                if _envbak52 is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak52

            # 52h\u3010\u53cd\u5411\u9501\u3011\u6b63\u5e38\u843d\u76d8\u65f6**\u4e0d\u5f97**\u51fa\u8be5\u544a\u8b66\uff08\u300c\u6bcf\u6b21\u90fd\u6709\u7684\u544a\u8b66\u300d\u7b49\u4e8e\u6ca1\u6709\u544a\u8b66\uff09\u3002
            _envbak52b = os.environ.get("AER_DATA_DIR")
            os.environ["AER_DATA_DIR"] = _d52
            try:
                import knowledge_base as _kb52b
                _il52.reload(_kb52b)
                _buf52b = _io52.StringIO()
                _olderr52b = sys.stderr
                sys.stderr = _buf52b
                try:
                    _kb52b.consult("xxq gamma riverbridge", min_score=0.1, top=2)
                finally:
                    sys.stderr = _olderr52b
                check("52h consult is silent when the write confirms normally",
                      _buf52b.getvalue().strip() == "",
                      f"stderr={_buf52b.getvalue()[:80]!r}")
            finally:
                if _envbak52b is None:
                    os.environ.pop("AER_DATA_DIR", None)
                else:
                    os.environ["AER_DATA_DIR"] = _envbak52b

'''

s = s.replace(ANCHOR, BLOCK + ANCHOR, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("52a-52h 已插入 (crlf=%s)" % crlf)
