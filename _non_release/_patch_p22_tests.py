"""v1.9.10 测试补丁：新增 55a–55f（写侧脏记录类级普查）。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

ANCHOR = """            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。"""

BLOCK = '''            # 55a-55f【v1.9.10】写侧脏记录**类级普查**（P2-2）。
            #
            # 为什么需要它：v1.9.2 的两层探针按「命令 × 字段 × 形态」扫，
            # 但**从不给命令传时间过滤参数** —— 于是 `if args.before and ...` 短路、
            # `_ts_ok` 根本没被调用。本轮按「**脏现场 × 写命令**」重扫，立刻扫出两条真缺陷：
            #   · `error_logger._ts_ok` 的 `(ts or "").strip()` —— 非字符串 timestamp 崩，
            #     影响 **5 个命令**（archive/purge `--before`、query/stats/metrics `--since`）；
            #   · `self_review._accept_guardrail` 的 `(r.get("fingerprint") or "").strip()`。
            # **不是字段没扫，是「到达那一行的参数组合」没扫。**
            #
            # ⚠️ 每条命令前**必须重新铺现场**：写命令会改日志，不复位就成了「上一条的余烬」。
            # 实测教训：`purge --status open --yes` 会把脏记录删掉，后续命令便在**空库**上
            # 「通过」——一次典型假绿（本轮手工复现时就先踩了一次）。
            _d55 = os.path.join(TMP, "el55")
            os.makedirs(_d55, exist_ok=True)
            _env55 = dict(os.environ, AER_DATA_DIR=_d55, PYTHONDONTWRITEBYTECODE="1")

            def _cli55(script, *a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env55), timeout=90)

            _TARGET55 = "e55"
            _GOOD55 = {"kind": "error", "id": _TARGET55, "type": "code_error",
                       "message": "ValueError: base55", "severity": "high", "status": "open",
                       "root_cause": "carelessness", "fingerprint": "code_error:valueerror",
                       "timestamp": _fixture_ts(1)}
            # 「被点名的那一条自己就是脏的」：`id` **保持目标字符串**
            # （否则 resolve / delete 根本找不到它，普查就退化成「旁边躺着脏记录」），
            # 其余字段全部类型错。
            _DIRTY55 = {"kind": ["error"], "id": _TARGET55, "type": 3.14, "message": ["m", 55],
                        "severity": {"s": 1}, "status": [], "root_cause": True,
                        "reflection": 42, "tool": [], "command": {"x": 1}, "cwd": 123456,
                        "task": [1, 2], "project": 0, "fingerprint": 999,
                        "timestamp": {"a": 1}, "resolution": [None], "evidence": 7.5,
                        "suggested_kb_ids": 123456, "kb_adopted": [], "kb_outcome": 0,
                        "duplicate_of": {"d": 1}, "context": 3, "resolved_at": False}
            _SCENES55 = (
                ("clean", [json.dumps(_GOOD55, ensure_ascii=False)], []),
                ("junk-line", [json.dumps(_GOOD55, ensure_ascii=False), "not-json-z55"], []),
                ("json-array", [json.dumps(_GOOD55, ensure_ascii=False), "[1, 2, 3]"], []),
                ("missing-fields", [json.dumps(_GOOD55, ensure_ascii=False),
                                    json.dumps({"kind": "error",
                                                "timestamp": _fixture_ts(1)})], []),
                ("gbk-line", [json.dumps(_GOOD55, ensure_ascii=False)],
                 ["中文按GBK写的一行".encode("gbk") + b"\\n"]),
                ("all-dirty-fields", [json.dumps(_DIRTY55, ensure_ascii=False)], []),
            )

            def _seed55(_scene):
                _lines, _raws = next((l, r) for n, l, r in _SCENES55 if n == _scene)
                with open(os.path.join(_d55, "errors.jsonl"), "wb") as _f:
                    for _ln in _lines:
                        _f.write(_ln.encode("utf-8") + b"\\n")
                    for _rawb in _raws:
                        _f.write(_rawb)

            _WCMDS55 = (
                ("error_logger.py", ("log", "--type", "code_error", "--message", "boom55")),
                ("error_logger.py", ("feedback", "--message", "fb55")),
                ("error_logger.py", ("self-review", "--finding", "f55")),
                ("error_logger.py", ("resolve", "--id", _TARGET55, "--resolution", "r55",
                                     "--success", "true", "--evidence", "tests green")),
                ("error_logger.py", ("delete", "--id", _TARGET55, "--yes")),
                ("error_logger.py", ("purge", "--status", "open", "--yes")),
                ("error_logger.py", ("archive", "--before", "2099-01-01T00:00:00")),
                ("knowledge_base.py", ("add", "--pattern", "p55 zzq wolfridge", "--fix", "f55",
                                       "--error-type", "code_error")),
            )

            # 55a【正向锁 · 类级锁】5 种脏现场（+ 控制组）× 8 条写命令：
            # 每条都不得裸栈，且 stdout 必须可解析为 JSON **并带 `ok` 键**
            # （「不崩」还不够 —— 契约是「stdout 恒为带 ok 的合法 JSON」）。
            _bad55a = []
            for _sn55, _ln55, _rw55 in _SCENES55:
                for _sc55, _ar55 in _WCMDS55:
                    _seed55(_sn55)
                    _r55 = _cli55(_sc55, *_ar55)
                    if "Traceback" in (_r55.stdout or "") + (_r55.stderr or ""):
                        _bad55a.append("%s/%s 裸栈" % (_sn55, _ar55[0]))
                        continue
                    try:
                        _j55 = json.loads(_r55.stdout)
                    except Exception:
                        _bad55a.append("%s/%s stdout 非 JSON" % (_sn55, _ar55[0]))
                        continue
                    if "ok" not in _j55:
                        _bad55a.append("%s/%s 无 ok 键" % (_sn55, _ar55[0]))
            check("55a 5 dirty log scenes x 8 write commands: no crash, stdout is JSON with ok",
                  not _bad55a, str(_bad55a[:4]))

            # 55b【第一铁律】最脏现场下，「记录错误」这条主线仍必须**真的写成** ——
            # 不崩只是底线，把新错误记下来才是职责。
            _seed55("all-dirty-fields")
            _cli55("error_logger.py", "log", "--type", "code_error", "--message", "ironlaw55")
            _landed55 = False
            with open(os.path.join(_d55, "errors.jsonl"), encoding="utf-8") as _f55b:
                for _ln55b in _f55b:
                    try:
                        _o55b = json.loads(_ln55b)
                    except Exception:
                        continue
                    if isinstance(_o55b, dict) and _o55b.get("message") == "ironlaw55":
                        _landed55 = True
            check("55b the first iron law holds: log still writes under the dirtiest scene",
                  _landed55, "新记录未落盘")

            # 55c【元守卫】「被点名的那一条自己就是脏的」这一格必须真的存在 ——
            # 否则普查只测了「旁边躺着脏记录」，没测「我要改的那条就是脏的」。
            _named55 = [a for _s, a in _WCMDS55 if a[0] in ("resolve", "delete")]
            check("55c the census really covers 'the record named by the command is itself dirty'",
                  _DIRTY55.get("id") == _TARGET55
                  and len(_named55) == 2 and all(_TARGET55 in a for a in _named55),
                  f"id={_DIRTY55.get('id')!r} named={_named55}")

            # 55d【正向锁 · 逐项点亮】带**时间过滤**的命令在脏 `timestamp` 下都不得崩。
            # 这 5 条正是 v1.9.2 探针的盲区：探针从不传 --since / --before，
            # 于是 `_ts_ok` 从未被调用。逐项点亮，不抽一个代表。
            _bad55d = []
            for _sc55d, _ar55d in (
                    ("error_logger.py", ("archive", "--before", "2099-01-01T00:00:00")),
                    ("error_logger.py", ("purge", "--before", "2099-01-01T00:00:00", "--yes")),
                    ("error_logger.py", ("query", "--since", "2020-01-01T00:00:00")),
                    ("error_logger.py", ("stats", "--since", "2020-01-01T00:00:00")),
                    ("error_logger.py", ("metrics", "--since", "2020-01-01T00:00:00"))):
                _seed55("all-dirty-fields")
                _r55d = _cli55(_sc55d, *_ar55d)
                if "Traceback" in (_r55d.stdout or "") + (_r55d.stderr or ""):
                    _bad55d.append(_ar55d[0])
            check("55d commands taking a time filter survive a dirty timestamp (5 lit)",
                  not _bad55d, str(_bad55d))

            # 55e【正向锁】`guardrails --accept` 在脏 `fingerprint` 下不得崩。
            # 需要先凑出 `static_rule` 草稿（3 条同脏指纹 + 判别性字面量），
            # 否则命令在「未找到草稿」处早返回，**到不了被测那一行**。
            with open(os.path.join(_d55, "errors.jsonl"), "w", encoding="utf-8") as _f55e:
                for _i55e in range(3):
                    _f55e.write(json.dumps(
                        {"kind": "error", "type": "code_error", "id": "g55%d" % _i55e,
                         "message": "zzq wolfridge pipeline exploded %d" % _i55e,
                         "severity": "high", "status": "open",
                         "root_cause": "carelessness", "fingerprint": {"k": 1},
                         "timestamp": _fixture_ts(1)}, ensure_ascii=False) + "\\n")
            _fp55e = ""
            for _x55e in (_json(_cli55("self_review.py", "guardrails", "--dry-run")).get("drafts") or []):
                if _x55e.get("kind") == "static_rule":
                    _fp55e = _x55e.get("fingerprint") or ""
                    break
            _r55e = _cli55("self_review.py", "guardrails", "--accept", _fp55e,
                           "--reverse-lock", "some unrelated sample text")
            check("55e guardrails --accept survives a dirty fingerprint (reaches the samples line)",
                  bool(_fp55e) and "Traceback" not in (_r55e.stdout or "") + (_r55e.stderr or ""),
                  f"fp={_fp55e!r} rc={_r55e.returncode} out={(_r55e.stdout or '')[:60]}")

            # 55f【元守卫】全库不得再有「库字段未归一就做字符串操作」。
            # 两条规则（与 `_non_release/_scan_raw_field_strops.py` 同源，此处**独立实现**
            # 一份，以免扫描器搬家后判据跟着失效）：
            #   A 裸变量形态：`(X or "")` 后直接调字符串方法，X 是普通 Name
            #     —— 命中 `_ts_ok` 的 `(ts or "").strip()`；
            #   B 字段形态：`RECV.get("...")` 后直接调字符串方法，RECV 是记录类变量名
            #     —— 命中 `self_review` 的 `(r.get("fingerprint") or "").strip()`。
            _AST55 = __import__("ast")
            _RECV55 = {"rec", "r", "e", "entry", "record", "rs", "obj", "row", "it"}
            _STRM55 = {"strip", "lower", "upper", "replace", "split", "lstrip", "rstrip"}
            _bad55f = []
            for _fn55f in sorted(os.listdir(SCRIPTS)):
                if not _fn55f.endswith(".py"):
                    continue
                _src55f = open(os.path.join(SCRIPTS, _fn55f), encoding="utf-8").read()
                for _n55f in _AST55.walk(_AST55.parse(_src55f)):
                    if not (isinstance(_n55f, _AST55.Call)
                            and isinstance(_n55f.func, _AST55.Attribute)
                            and _n55f.func.attr in _STRM55):
                        continue
                    _in55f = _n55f.func.value
                    _hit55f = False
                    # 规则 A —— ⚠️ 必须 `isinstance(op, ast.Or)`，**不能**写 `op is ast.Or`：
                    # 后者比较「实例 is 类」，恒为假 → 规则**永不触发**（零覆盖判据）。
                    # 本扫描器初版正是这么写的，被「注入旧写法 → 应转红」的反向证明当场抓出。
                    if (isinstance(_in55f, _AST55.BoolOp)
                            and isinstance(_in55f.op, _AST55.Or) and _in55f.values):
                        _last55f = _in55f.values[-1]
                        if (isinstance(_last55f, _AST55.Constant) and _last55f.value == ""
                                and isinstance(_in55f.values[0], _AST55.Name)):
                            _hit55f = True
                    _root55f = (_in55f.values[0]
                                if isinstance(_in55f, _AST55.BoolOp) and _in55f.values
                                else _in55f)
                    if (isinstance(_root55f, _AST55.Call)
                            and isinstance(_root55f.func, _AST55.Attribute)
                            and _root55f.func.attr == "get"
                            and isinstance(_root55f.func.value, _AST55.Name)
                            and _root55f.func.value.id in _RECV55):
                        _hit55f = True
                    if not _hit55f:
                        continue
                    _seg55f = _AST55.get_source_segment(_src55f, _n55f) or ""
                    if "as_str" not in _seg55f:
                        _bad55f.append("%s:%d %s" % (_fn55f, _n55f.lineno,
                                                     _AST55.unparse(_n55f)[:50]))
            check("55f no raw record field is used with a string method without as_str",
                  not _bad55f, str(_bad55f[:4]))

            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。'''

assert s.count(ANCHOR) == 1, "anchor = %d" % s.count(ANCHOR)
s = s.replace(ANCHOR, BLOCK, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("测试补丁完成（crlf=%s）" % crlf)
