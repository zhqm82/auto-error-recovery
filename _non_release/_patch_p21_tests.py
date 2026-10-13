# -*- coding: utf-8 -*-
"""C2：改写 39b/39c 为结构锁，新增 51a-51f（表外位置 / 反向 / KB / 深度 / 脱敏保留 / 端到端）。

写成文件而不是 heredoc —— heredoc 会把替换文本里的 \\n 破坏成字面 /n（v1.9.5 踩过两次）。
"""
import os

P = os.path.join("auto-error-recovery", "test", "run_all.py")
raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

# ---------------------------------------------------------------- 39c 改写
OLD_39C = '''            # 39c\u3010\u5143\u5b88\u536b\u3011\u77e5\u8bc6\u5e93\u4fa7\uff1a\u6d4b\u8bd5\u91cc\u786c\u5199\u7684\u6e05\u5355\u5fc5\u987b\u4e0e\u751f\u4ea7\u8868\u76f8\u7b49\uff08**\u65b0\u589e\u8f7d\u4f53\u5b88\u536b**\uff09
            _prod39c = getattr(_cm33, "KB_ENTRY_TEXT_CARRIERS", None)
            check("39c kb fixture carrier list equals the production table",
                  _prod39c is not None and set(_prod39c) == set(_CARRIERS37D),
                  f"prod={sorted(_prod39c or [])} fixture={sorted(_CARRIERS37D)}")
'''

NEW_39C = '''            # 39c\u3010\u7ed3\u6784\u9501\u3011\u77e5\u8bc6\u5e93\u4fa7\uff1a\u6e90\u7801\u91cc**\u4e0d\u5f97\u518d\u51fa\u73b0** KB \u4fa7\u8f7d\u4f53\u8868\uff08v1.9.6\uff09\u3002
            #
            # \u672c\u6761\u7684\u4e0a\u4e00\u7248\u662f\u5143\u5b88\u536b\uff08\u300c\u6d4b\u8bd5\u91cc\u786c\u5199\u7684\u6e05\u5355 == \u751f\u4ea7\u8868\u300d\uff09\u2014\u2014
            # \u5b83\u53ea\u4fdd\u8bc1\u300c\u8868\u4e0e\u6d4b\u8bd5\u4e0d\u6f02\u79fb\u300d\uff0c**\u4e0d\u4fdd\u8bc1\u8868\u672c\u8eab\u5b8c\u6574**\u3002
            # v1.9.6 \u5b9e\u6d4b\uff1a\u5199 9 \u6761\u8bb0\u5f55\u3001\u6bcf\u6761**\u6070\u597d\u4e00\u5904** U+FFFD\uff08\u542b id / root_cause /
            # resolved_at / extra \u952e / \u5d4c\u5957 dict \u952e\u4e0e\u503c / \u5d4c\u5957 list\uff09\uff0c\u65e7\u5224\u636e**\u53ea\u62a5 1 \u6761**\u3002
            # \u6839\u56e0\u4e0d\u662f\u300c\u8868\u6f0f\u4e86\u51e0\u4e2a\u5b57\u6bb5\u300d\uff0c\u800c\u662f `make_record(**extra)` \u5141\u8bb8**\u4efb\u610f\u952e**\u3001
            # \u5d4c\u5957\u662f**\u4efb\u610f\u6df1\u5ea6** \u2014\u2014 **\u8868\u5728\u539f\u7406\u4e0a\u5199\u4e0d\u5168**\u3002\u6545\u5224\u636e\u6539\u6574\u6761\u9012\u5f52\u626b\uff0c\u8868\u5df2\u5220\u9664\u3002
            #
            # \u672c\u6761\u6539\u4e3a**\u7ed3\u6784\u9501**\uff1a\u8868\u4e00\u65e6\u88ab\u91cd\u65b0\u5f15\u5165\uff0c\u5c31\u8bf4\u660e\u5224\u636e\u53c8\u9000\u56de\u4e86\u300c\u6309\u5b57\u6bb5\u540d\u70b9\u540d\u300d\u2014\u2014
            # \u90a3\u65f6 51a\uff08\u8868\u5916\u4f4d\u7f6e\uff09\u4f1a\u7ea2\uff0c\u4f46 51a \u53ea\u8986\u76d6\u5b83\u5217\u51fa\u7684\u90a3\u51e0\u79cd\u4f4d\u7f6e\uff1b
            # \u7ed3\u6784\u9501\u5728\u8fd9\u91cc\u66f4\u76f4\u63a5\uff1a**\u8868\u672c\u8eab\u4e0d\u8bb8\u56de\u6765**\u3002
            # \u7528 AST \u627e `Name` \u8282\u70b9\uff0c**\u4e0d\u626b\u6587\u672c**\uff08\u6ce8\u91ca\u91cc\u7684\u5386\u53f2\u8bf4\u660e\u4e0d\u8be5\u88ab\u5224\u8fdd\u89c4\uff09\u3002
            def _ast_names39(_path39):
                import ast as _ast39
                with open(_path39, encoding="utf-8") as _fh39:
                    _tree39 = _ast39.parse(_fh39.read())
                return {_n39.id for _n39 in _ast39.walk(_tree39)
                        if isinstance(_n39, _ast39.Name)}

            _hit39c = {}
            for _fn39 in sorted(os.listdir(SCRIPTS)):
                if not _fn39.endswith(".py"):
                    continue
                if "KB_ENTRY_TEXT_CARRIERS" in _ast_names39(os.path.join(SCRIPTS, _fn39)):
                    _hit39c[_fn39] = True
            check("39c no KB-side carrier table anywhere in source (AST Name scan)",
                  not _hit39c,
                  f"\u8f7d\u4f53\u8868\u5df2\u56de\u5f52\uff1a{_hit39c}\uff08\u5224\u636e\u5e94\u7528\u9012\u5f52\u626b\uff0c\u4e0d\u5e94\u6309\u5b57\u6bb5\u540d\u70b9\u540d\uff09")
'''

assert s.count(OLD_39C) == 1, "39c anchor = %d" % s.count(OLD_39C)
s = s.replace(OLD_39C, NEW_39C, 1)

# ---------------------------------------------------------------- 39b 改写
OLD_39B = '''            # 39b\u3010\u5143\u5b88\u536b\u3011\u6d4b\u8bd5\u91cc\u786c\u5199\u7684\u8f7d\u4f53\u6e05\u5355\u5fc5\u987b\u4e0e\u751f\u4ea7\u8868**\u76f8\u7b49**\u3002
            #
            # \u4e3a\u4ec0\u4e48\u8981\u6709\u5b83\uff1a37e \u7684\u6e05\u5355**\u523b\u610f\u786c\u5199**\uff08\u4e0d\u4ece\u751f\u4ea7\u8868\u8bfb\uff0c\u89c1\u5176\u6ce8\u91ca\uff09\u2014\u2014
            # \u597d\u5904\u662f\u300c\u751f\u4ea7\u8868\u7f29\u6c34\u300d\u65f6\u5939\u5177\u4e0d\u8ddf\u7740\u7f29\u6c34\uff1b
            # \u4ee3\u4ef7\u662f\u300c\u751f\u4ea7\u8868**\u65b0\u589e**\u4e00\u4e2a\u8f7d\u4f53\u300d\u65f6\u5939\u5177\u4e0d\u4f1a\u81ea\u52a8\u8ddf\u4e0a \u2717\u3002
            # \u672c\u6761\u8865\u4e0a\u8fd9\u4e2a\u65b9\u5411\u7684\u5b88\u536b\uff1a**\u65b0\u589e\u8f7d\u4f53\u5fc5\u987b\u540c\u6b65\u8fdb\u5939\u5177**\u3002
            #
            # \u26a0\ufe0f \u4f46\u5b83**\u4e0d\u80fd\u66ff\u4ee3 37e**\uff1a\u5b83\u53ea\u5728\u300c\u4e24\u8868\u4e0d\u76f8\u7b49\u300d\u65f6\u7ea2\uff0c
            # \u8bf4\u4e0d\u6e05\u662f**\u54ea\u6761\u51fa\u53e3\u7684\u54ea\u4e00\u6bb5**\u6ca1\u88ab\u6570\u5230\uff08\u4e0b\u6e38\u5206\u652f\u7684\u539f\u8bdd\uff1a
            # \u300c\u63a2\u96f7\u5668\u7684\u4f5c\u7528\u57df\u8981\u7531\u9010\u5b57\u6bb5\u5939\u5177\u5b88\u4f4f\uff0c\u4e0d\u80fd\u5168\u6307\u671b\u6e05\u5355\u5b8c\u6574\u6027\u90a3\u4e00\u7c7b\u5143\u5b88\u536b\u300d\uff09\u3002
            _prod39 = getattr(_cm33, "RECORD_TEXT_CARRIERS", None)
            check("39b fixture carrier list equals the production table (add-new-carrier guard)",
                  _prod39 is not None and set(_prod39) == set(_CARRIERS37E),
                  f"prod={sorted(_prod39 or [])} fixture={sorted(_CARRIERS37E)}")
'''

NEW_39B = '''            # 39b\u3010\u7ed3\u6784\u9501\u3011\u8bb0\u5f55\u4fa7\uff1a\u6e90\u7801\u91cc**\u4e0d\u5f97\u518d\u51fa\u73b0**\u8bb0\u5f55\u4fa7\u8f7d\u4f53\u8868\u4e0e\u5176\u67e5\u8868\u51fd\u6570\uff08v1.9.6\uff09\u3002
            #
            # \u4e0e 39c \u540c\u56e0\uff1a\u4e0a\u4e00\u7248\u662f\u5143\u5b88\u536b\uff0c\u53ea\u4fdd\u8bc1\u300c\u8868\u4e0e\u6d4b\u8bd5\u4e0d\u6f02\u79fb\u300d\u3002
            # \u672c\u6761\u540c\u65f6\u76ef\u4f4f\u67e5\u8868\u51fd\u6570 `_carrier_replacement_chars` \u2014\u2014
            # \u5b83\u662f\u300c\u6309\u5b57\u6bb5\u540d\u70b9\u540d\u300d\u8fd9\u4e2a\u5f62\u6001\u7684**\u5b9e\u73b0\u672c\u4f53**\uff1a
            # \u53ea\u5220\u8868\u3001\u4e0d\u5220\u51fd\u6570\uff0c\u5224\u636e\u4ecd\u53ef\u80fd\u88ab\u63a5\u56de\u53bb\u3002
            #
            # \u26a0\ufe0f \u672c\u6761**\u4e0d\u80fd\u66ff\u4ee3 51a**\uff1a\u5b83\u53ea\u80fd\u8bf4\u300c\u6ca1\u6709\u8868\u300d\uff0c
            # \u8bf4\u4e0d\u4e86\u300c\u5224\u636e\u771f\u7684\u626b\u5230\u4e86\u8868\u5916\u4f4d\u7f6e\u300d\u3002\u4e24\u8005\u4e92\u4e3a\u8865\u5145\u3002
            _banned39b = ("RECORD_TEXT_CARRIERS", "_carrier_replacement_chars")
            _hit39b = {}
            for _fn39b in sorted(os.listdir(SCRIPTS)):
                if not _fn39b.endswith(".py"):
                    continue
                _names39b = _ast_names39(os.path.join(SCRIPTS, _fn39b))
                _bad39b = sorted(n for n in _banned39b if n in _names39b)
                if _bad39b:
                    _hit39b[_fn39b] = _bad39b
            check("39b no record-side carrier table in any script (AST Name scan)",
                  not _hit39b,
                  f"\u6309\u5b57\u6bb5\u540d\u70b9\u540d\u7684\u5f62\u6001\u5df2\u56de\u5f52\uff1a{_hit39b}")
'''

assert s.count(OLD_39B) == 1, "39b anchor = %d" % s.count(OLD_39B)
s = s.replace(OLD_39B, NEW_39B, 1)

# ---------------------------------------------------------------- 新增 51a-51f
ANCHOR_51 = '''            # 37f\u3010\u6b63\u5411\u9501\u3011BOM \u7684 CSV \u5fc5\u987b\u80fd**\u6b63\u786e**\u5bfc\u5165\uff08utf-8-sig \u5265 BOM\uff09\u3002'''
assert s.count(ANCHOR_51) == 1, "51 insert anchor = %d" % s.count(ANCHOR_51)

BLOCK_51 = '''            # ==============================================================
            # 51a-51f\u3010v1.9.6\u3011\u6709\u635f\u68c0\u6d4b\u6539\u300c\u6574\u6761\u9012\u5f52\u626b\u300d\u540e\u7684**\u884c\u4e3a\u5c42**\u5b88\u536b\u3002
            #
            # \u4e3a\u4ec0\u4e48\u9700\u8981\u8fd9\u4e00\u7ec4\uff1a37d/37e \u65ad\u8a00\u7684\u662f\u300c**\u65e7\u8f7d\u4f53\u8868\u91cc\u7684\u6bcf\u4e00\u9879**
            # \u90fd\u88ab\u70b9\u4eae\u300d\u2014\u2014 \u6545**\u65e7\u5224\u636e\u5728\u5b83\u4eec\u4e0a\u7167\u6837\u5168\u7eff**\uff0c\u5b83\u4eec\u65e0\u6cd5\u53d1\u73b0\u300c\u8868\u6f0f\u4e86\u5b57\u6bb5\u300d\u3002
            # \u672c\u7ec4\u70b9\u7684\u6b63\u662f\u65e7\u8868**\u4e4b\u5916**\u7684\u4f4d\u7f6e\uff1a\u82e5\u5224\u636e\u9000\u56de\u300c\u6309\u5b57\u6bb5\u540d\u70b9\u540d\u300d\uff0c
            # 51a / 51c **\u5fc5\u7136\u8f6c\u7ea2**\u3002\u8fd9\u662f\u672c\u7ec4\u5b58\u5728\u7684**\u552f\u4e00\u7406\u7531**\u3002
            # ==============================================================
            _U51 = "\\ufffd"

            # 51a\u3010\u6b63\u5411\u9501 \u00b7 \u672c\u7ec4\u6700\u5173\u952e\u3011\u8bb0\u5f55\u4fa7**\u8868\u5916\u4f4d\u7f6e**\u9010\u9879\u70b9\u4eae\u3002
            _POS51 = (
                ("id",                  {"id": "\u574f" + _U51 + "id"}),
                ("root_cause",          {"root_cause": "\u574f" + _U51 + "\u56e0"}),
                ("resolved_at",         {"resolved_at": "\u574f" + _U51}),
                ("extra:duplicate_of",  {"duplicate_of": "\u574f" + _U51}),
                ("extra:source",        {"source": "\u574f" + _U51}),
                ("nested dict value",   {"meta": {"deep": "\u574f" + _U51}}),
                ("nested dict KEY",     {"meta": {"\u574f" + _U51: "v"}}),
                ("nested list",         {"tags": ["\u574f" + _U51]}),
            )
            _f51 = os.path.join(TMP, "lossy51.jsonl")
            with open(_f51, "w", encoding="utf-8") as _fh51:
                for _i51, (_nm51, _ov51) in enumerate(_POS51):
                    _r51 = {"kind": "error", "type": "code_error", "status": "open",
                            "severity": "high", "message": "\u5e72\u51c0\u6d88\u606f51",
                            "root_cause": "carelessness", "timestamp": _fixture_ts(),
                            "id": "lossy51_%d" % _i51}
                    _r51.update(_ov51)
                    _fh51.write(json.dumps(_r51, ensure_ascii=False) + "\\n")
            # \u63a7\u5236\u7ec4\uff1a\u5148\u786e\u8ba4\u8fd9\u4e9b\u8bb0\u5f55**\u786e\u5b9e\u5199\u8fdb\u53bb\u4e86**\u3002
            # \u5426\u5219\u300c\u6ca1\u88ab\u8ba1\u5165\u300d\u53ef\u80fd\u662f\u7a7a\u5939\u5177\u9020\u6210\u7684**\u5047\u7ea2**\uff08\u5939\u5177\u6ca1\u5230\u8fbe\u88ab\u6d4b\u90a3\u4e00\u884c\uff09\u3002
            with open(_f51, encoding="utf-8") as _fh51:
                _rows51 = [json.loads(_ln51) for _ln51 in _fh51 if _ln51.strip()]
            check("51a[ctrl] fixture wrote every out-of-table record",
                  len(_rows51) == len(_POS51),
                  f"got={len(_rows51)} want={len(_POS51)}")
            _per51 = [_cm33.record_replacement_chars(_r51) for _r51 in _rows51]
            check("51a EVERY out-of-table position is counted (the table-completeness guard)",
                  len(_per51) == len(_POS51) and all(v >= 1 for v in _per51),
                  f"per-record={_per51} want=\u5168\u90e8\u22651\uff080=\u8be5\u4f4d\u7f6e\u88ab\u6f0f\u8ba1\uff09")

            # 51b\u3010\u53cd\u5411\u9501\u3011\u5e72\u51c0\u8bb0\u5f55\uff08\u542b\u591a\u5b57\u6bb5\u4e0e\u5d4c\u5957\uff09**\u4e00\u6761\u90fd\u4e0d\u8ba1**\u3002
            # \u9632\u300c\u4e00\u5f8b\u8fd4\u56de\u975e\u96f6\u300d\u8fd9\u79cd\u8fc7\u5ea6\u6536\u7d27\uff1a\u90a3\u6837\u5b83\u5c31\u53d8\u6210\u4e86\u300c\u6bcf\u6b21\u90fd\u6709\u7684\u544a\u8b66\u300d\u3002
            _clean51 = {"kind": "error", "type": "code_error", "status": "open",
                        "severity": "high", "message": "\u6b63\u5e38\u6d88\u606f",
                        "id": "clean51", "root_cause": "carelessness",
                        "timestamp": _fixture_ts(), "resolution": "\u5df2\u4fee\u590d",
                        "meta": {"k": "v", "n": 1}, "tags": ["a", "b"], "n": 3, "ok": True}
            check("51b clean record counts ZERO (no over-tightening)",
                  _cm33.record_replacement_chars(_clean51) == 0
                  and _cm33.count_lossy_records([_clean51]) == 0,
                  f"chars={_cm33.record_replacement_chars(_clean51)}")

            # 51c\u3010\u6b63\u5411\u9501\u3011\u77e5\u8bc6\u5e93\u4fa7**\u8868\u5916\u4f4d\u7f6e**\u9010\u9879\u70b9\u4eae\u3002
            _POS51C = (
                ("note(\u8868\u5916)",      {"note": "\u574f" + _U51}),
                ("nested dict value",  {"meta": {"deep": "\u574f" + _U51}}),
                ("nested list",        {"refs": ["\u574f" + _U51]}),
            )
            _per51c = []
            for _i51c, (_nm51c, _ov51c) in enumerate(_POS51C):
                _e51c = {"id": "kb51_%d" % _i51c, "pattern": "\u5e72\u51c0\u6a21\u5f0f",
                         "fix": "\u5e72\u51c0\u4fee\u6cd5", "error_type": "code_error",
                         "tags": [], "status": "active"}
                _e51c.update(_ov51c)
                _per51c.append(_cm33.kb_entry_replacement_chars(_e51c))
            check("51c EVERY out-of-table KB position is counted",
                  len(_per51c) == len(_POS51C) and all(v >= 1 for v in _per51c),
                  f"per-entry={_per51c} want=\u5168\u90e8\u22651")

            # 51d\u3010\u53cd\u5411\u9501 \u00b7 \u6df1\u5ea6\u3011\u6b63\u5e38\u6df1\u5ea6\u7684\u5d4c\u5957**\u5fc5\u987b**\u88ab\u626b\u5230\uff08\u9632\u4e0a\u9650\u8bbe\u6210 0\uff09\u3002
            # \u6b63\u5e38\u8bb0\u5f55\u6df1\u5ea6 \u22643\uff0c\u6545\u53d6 4 \u5c42\u4f5c\u4e3a\u300c\u5fc5\u987b\u626b\u5230\u300d\u7684\u4e0b\u754c\u3002
            _deep51 = {"a": {"b": {"c": {"d": "\u574f" + _U51}}}}
            check("51d normal-depth nesting IS scanned (depth cap must not blind it)",
                  _cm33.record_replacement_chars(_deep51) == 1,
                  f"chars={_cm33.record_replacement_chars(_deep51)} want=1")

            # 51e\u3010\u53cd\u5411\u9501 \u00b7 \u4fdd\u7559\u4fa7\u3011\u8131\u654f\u8868 `_REDACT_FIELDS` **\u6e05\u7a7a\u5373\u7ea2**\u3002
            # v1.9.6 \u88c1\u51b3\uff1a\u53bb\u8868\u53ea\u9002\u7528\u4e8e**\u53ea\u8bfb\u8ba1\u6570**\uff1b\u8131\u654f\u662f**\u5199\u64cd\u4f5c**\uff0c
            # \u5fc5\u987b\u77e5\u9053\u5f80\u54ea\u4e2a\u5b57\u6bb5\u5199\u63a9\u7801\u3002\u672c\u6761\u9632\u300c\u6709\u4eba\u987a\u624b\u628a\u8131\u654f\u8868\u4e5f\u5220\u4e86\u300d\u3002
            _rf51 = getattr(_cm33, "_REDACT_FIELDS", None)
            check("51e redaction table is still present and non-empty (the kept side)",
                  isinstance(_rf51, (tuple, list)) and len(_rf51) >= 4
                  and {"message", "command"} <= set(_rf51),
                  f"_REDACT_FIELDS={_rf51}")

            # 51f\u3010\u7aef\u5230\u7aef\u3011\u72ec\u7acb\u6570\u636e\u76ee\u5f55\u4e0b\u8dd1 `stats`\uff0c\u8d26\u9762\u6761\u6570\u5fc5\u987b\u7b49\u4e8e\u8868\u5916\u4f4d\u7f6e\u6761\u6570\u3002
            # \u5e93\u5c42\u8c03\u7528\uff0851a\uff09\u80fd\u8bc1\u660e\u5224\u636e\u672c\u8eab\uff0c\u4f46**\u8bc1\u4e0d\u4e86\u5b83\u771f\u7684\u88ab\u547d\u4ee4\u7528\u4e0a**\u3002
            _d51 = os.path.join(TMP, "lossy51dir")
            os.makedirs(_d51, exist_ok=True)
            _env51 = dict(os.environ, AER_DATA_DIR=_d51, PYTHONDONTWRITEBYTECODE="1")
            with open(os.path.join(_d51, "errors.jsonl"), "w", encoding="utf-8") as _fh51:
                for _r51 in _rows51:
                    _fh51.write(json.dumps(_r51, ensure_ascii=False) + "\\n")
            _p51 = subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py"), "stats"],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=_env51, timeout=90)
            try:
                _j51 = json.loads(_p51.stdout)
            except Exception:
                _j51 = {}
            check("51f stats end-to-end reports ALL out-of-table records",
                  _j51.get("records_with_replacement_chars") == len(_POS51),
                  f"stats={_j51.get('records_with_replacement_chars')} want={len(_POS51)}")

'''

s = s.replace(ANCHOR_51, BLOCK_51 + ANCHOR_51, 1)

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("C2 已落盘 (crlf=%s)" % crlf)
