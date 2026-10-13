"""v1.9.9 测试补丁：更新 16u + 新增 54a–54h。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")


def rep(old, new, label):
    global s
    n = s.count(old)
    assert n == 1, "%s anchor = %d" % (label, n)
    s = s.replace(old, new, 1)


# ---------------------------------------------------------------- 更新 16u
rep('''            # 16u) query --limit 负数必须显式报错：records[:-1] 是合法切片，
            # 会静默返回「除最后一条以外的全部记录」——比崩溃更坏的失败是给错数据。
            r = run("error_logger.py", "query", "--limit", "-1")
            check("16u query rejects negative --limit instead of silent wrong slice",
                  r.returncode == 0 and _json(r).get("ok") is False,
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")''',
    '''            # 16u) query --limit 负数必须显式报错：records[:-1] 是合法切片，
            # 会静默返回「除最后一条以外的全部记录」——比崩溃更坏的失败是给错数据。
            # ⚠️ v1.9.9 改判：本条原写 `r.returncode == 0`（`cmd_query` 自己打印 JSON 后
            # `return`）。但同一参数的另一半 —— `--limit abc` —— 走的是 argparse（rc=2），
            # 于是**同一个参数**的两种非法取值给出**两种 rc**；按 rc 判成败的调用方会把
            # 「参数被拒」读成「成功」。现已统一到 argparse 一处（`type=nonneg_int`），
            # 两条路径都是 rc=2 + `error_type=usage_error`。
            r = run("error_logger.py", "query", "--limit", "-1")
            check("16u query rejects negative --limit instead of silent wrong slice",
                  r.returncode == 2 and _json(r).get("error_type") == "usage_error",
                  f"rc={r.returncode} out={(r.stdout or '')[:80]}")''',
    "16u")

# ---------------------------------------------------------------- 插入 54 块
BLOCK = '''            # 54a-54h【v1.9.9】error_logger.py 逐行精读（P2-3 第三份文件）的修复锁。
            #
            # ⚠️ 本轮最重要的发现是**方法层面**的：v1.9.2 的 CLI 脏数据探针用一张
            # **手抄的字段表（19 项）**，而 `make_record` 的字段 + 调用方 extra 键共 **29 项**
            # —— 漏掉 9 项，其中 `cwd` 与 `suggested_kb_ids` 恰在**写路径**上，
            # 各造成一条真缺陷（`verify` / `resolve` 裸栈）。
            # 这是 v1.9.6「『表 + 逐项点亮 + 元守卫』只保证『表与测试不漂移』，
            # **不保证『表本身完整』**」在**探针层**的重演。
            # 故 54b 的字段表**从 make_record 源码推导**（不手抄），并由元守卫盯着。
            def _cli54(script, *a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, script)] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", dict(os.environ)),
                                      timeout=90)

            # 54a【正向锁 · 逐项点亮】写路径命令在**每个**已修脏字段下都不得崩。
            _d54a = os.path.join(TMP, "el54a")
            os.makedirs(_d54a, exist_ok=True)
            _env54a = dict(os.environ, AER_DATA_DIR=_d54a, PYTHONDONTWRITEBYTECODE="1")
            with open(os.path.join(_d54a, "knowledge_base.json"), "w", encoding="utf-8") as _f:
                json.dump({"entries": [{"id": "kb_1", "pattern": "p", "fix": "f",
                                        "error_type": "code_error", "tags": [],
                                        "created_at": "2026-09-01T00:00:00+08:00",
                                        "hit_count": 0, "status": "active"}]},
                          _f, ensure_ascii=False)
            _bad54a = []
            for _k54a, _v54a in (("cwd", ["dirty"]), ("cwd", {"k": 1}),
                                 ("suggested_kb_ids", 123), ("suggested_kb_ids", True)):
                _rec54a = {"kind": "error", "type": "code_error", "message": "m54a",
                           "severity": "high", "status": "open", "root_cause": "carelessness",
                           "timestamp": _fixture_ts(1), "id": "d54a",
                           # 指向不存在的程序：verify 会走完 cwd 判据后在 subprocess 上
                           # 优雅失败（结构化 JSON），从而**确实到达**被测那一行。
                           "command": "definitely_not_a_real_binary_54"}
                _rec54a[_k54a] = _v54a
                with open(os.path.join(_d54a, "errors.jsonl"), "w", encoding="utf-8") as _f:
                    _f.write(json.dumps(_rec54a, ensure_ascii=False) + "\\n")
                for _cmd54a in (("verify", "--id", "d54a", "--yes"),
                                ("resolve", "--id", "d54a", "--resolution", "r",
                                 "--success", "false")):
                    _r54a = _cli54("error_logger.py", *_cmd54a, env=_env54a)
                    if "Traceback" in (_r54a.stdout or "") + (_r54a.stderr or ""):
                        _bad54a.append("%s=%r %s" % (_k54a, _v54a, _cmd54a[0]))
            check("54a write-path commands survive every dirty field (cwd / suggested_kb_ids)",
                  not _bad54a, str(_bad54a))

            # 54b【元守卫】字段表必须**从 make_record 源码推导**，且覆盖全部 extra 键。
            # 判据两侧都取真实来源：表来自源码，`_KNOWN54` 硬写在测试里（不读生产代码）。
            _src54 = open(os.path.join(SCRIPTS, "common.py"), encoding="utf-8").read()
            _i54 = _src54.index("def make_record(")
            _j54 = _src54.index("\\ndef ", _i54 + 10)
            _derived54 = set()
            for _ln54 in _src54[_i54:_j54].splitlines():
                _ln54 = _ln54.strip()
                if _ln54.startswith('"') and '":' in _ln54:
                    _derived54.add(_ln54.split('"')[1])
                if 'extra.pop("' in _ln54:
                    _derived54.add(_ln54.split('extra.pop("')[1].split('"')[0])
            _KNOWN54 = {"cwd", "suggested_kb_ids", "kb_id", "kb_adopted", "kb_outcome",
                        "duplicate_of", "duplicate_similarity", "auto_cause",
                        "redact_skipped", "redact_rules", "success"}
            _miss54 = sorted(_KNOWN54 - _derived54)
            check("54b probe field table is derived from make_record and covers every extra key",
                  len(_derived54) >= 15 and not _miss54,
                  f"derived={len(_derived54)} missing={_miss54}")

            # 54c【正向锁】同一参数 `--limit` 的**两种非法取值**必须同一出口。
            _d54c = os.path.join(TMP, "el54c")
            os.makedirs(_d54c, exist_ok=True)
            _env54c = dict(os.environ, AER_DATA_DIR=_d54c, PYTHONDONTWRITEBYTECODE="1")
            _r54c_neg = _cli54("error_logger.py", "query", "--limit", "-1", env=_env54c)
            _r54c_str = _cli54("error_logger.py", "query", "--limit", "abc", env=_env54c)
            _j54c_neg, _j54c_str = _json(_r54c_neg), _json(_r54c_str)
            check("54c both illegal --limit values share one exit (rc=2 + usage_error)",
                  _r54c_neg.returncode == 2 and _r54c_str.returncode == 2
                  and _j54c_neg.get("error_type") == "usage_error"
                  and _j54c_str.get("error_type") == "usage_error",
                  f"neg: rc={_r54c_neg.returncode} {_j54c_neg.get('error_type')} | "
                  f"abc: rc={_r54c_str.returncode} {_j54c_str.get('error_type')}")

            # 54d【元守卫】全库不得再有裸 `type=int` 的数值参数（一律 `nonneg_int`）。
            # 用 AST 找 `add_argument(..., type=int)`，不扫文本（注释里提到不算违规）。
            _bad54d = []
            for _fn54d in sorted(os.listdir(SCRIPTS)):
                if not _fn54d.endswith(".py"):
                    continue
                _t54d = __import__("ast").parse(
                    open(os.path.join(SCRIPTS, _fn54d), encoding="utf-8").read())
                for _n54d in __import__("ast").walk(_t54d):
                    if (isinstance(_n54d, __import__("ast").Call)
                            and isinstance(_n54d.func, __import__("ast").Attribute)
                            and _n54d.func.attr == "add_argument"):
                        for _kw54d in _n54d.keywords:
                            if (_kw54d.arg == "type"
                                    and isinstance(_kw54d.value, __import__("ast").Name)
                                    and _kw54d.value.id == "int"):
                                _bad54d.append("%s:%d" % (_fn54d, _n54d.lineno))
            check("54d no bare `type=int` numeric argument remains (all use nonneg_int)",
                  not _bad54d, str(_bad54d))

            # 54e【正向锁 · 逐项点亮】`--timeout` 的负数必须在**两个 CLI** 上都被挡住。
            _d54e = os.path.join(TMP, "el54e")
            os.makedirs(_d54e, exist_ok=True)
            _env54e = dict(os.environ, AER_DATA_DIR=_d54e, PYTHONDONTWRITEBYTECODE="1")
            _bad54e = []
            for _sc54e, _ar54e in (("error_logger.py",
                                    ("verify", "--id", "x", "--yes", "--timeout", "-1")),
                                   ("aer_wrap.py",
                                    ("--timeout", "-1", "--type", "code_error", "--", "x"))):
                _r54e = _cli54(_sc54e, *_ar54e, env=_env54e)
                _j54e = _json(_r54e)
                if _r54e.returncode != 2 or _j54e.get("error_type") != "usage_error":
                    _bad54e.append("%s rc=%d type=%r" % (_sc54e, _r54e.returncode,
                                                         _j54e.get("error_type")))
            check("54e negative --timeout is rejected on every CLI (nonneg_int)",
                  not _bad54e, str(_bad54e))

            # 54f【交叉一致性锁】`archived_total` 在 `archive` 与 `stats` 上必须同答案。
            _d54f = os.path.join(TMP, "el54f")
            os.makedirs(_d54f, exist_ok=True)
            _env54f = dict(os.environ, AER_DATA_DIR=_d54f, PYTHONDONTWRITEBYTECODE="1")
            for _m54f in ("m54f1", "m54f2"):
                _cli54("error_logger.py", "log", "--type", "code_error",
                       "--message", _m54f, env=_env54f)
            _j54f_arc = _json(_cli54("error_logger.py", "archive", "--kind", "error", env=_env54f))
            _j54f_st = _json(_cli54("error_logger.py", "stats", env=_env54f))
            # 坏归档：两侧必须**一致地**报 -1（而不是一边原始行数、一边哨兵）。
            with open(os.path.join(_d54f, "errors.archive.jsonl"), "w", encoding="utf-8") as _f:
                _f.write("not json at all\\n")
            _cli54("error_logger.py", "log", "--type", "code_error", "--message", "m54f3",
                   env=_env54f)
            _j54f_arc2 = _json(_cli54("error_logger.py", "archive", "--kind", "error", env=_env54f))
            _j54f_st2 = _json(_cli54("error_logger.py", "stats", env=_env54f))
            check("54f archive and stats report the same archived_total for the same state",
                  _j54f_arc.get("archived_total") == _j54f_st.get("archived_total") == 2
                  and _j54f_arc2.get("archived_total") == _j54f_st2.get("archived_total") == -1,
                  f"clean arc/stats={_j54f_arc.get('archived_total')}/{_j54f_st.get('archived_total')} "
                  f"dirty arc/stats={_j54f_arc2.get('archived_total')}/{_j54f_st2.get('archived_total')}")

            # 54g【正向锁】脏 `kb_outcome` 不得让回退方向由真值语义决定。
            _d54g = os.path.join(TMP, "el54g")
            os.makedirs(_d54g, exist_ok=True)
            _env54g = dict(os.environ, AER_DATA_DIR=_d54g, PYTHONDONTWRITEBYTECODE="1")

            def _seed54g(_outcome):
                with open(os.path.join(_d54g, "knowledge_base.json"), "w",
                          encoding="utf-8") as _f:
                    json.dump({"entries": [{"id": "kb_1", "pattern": "p54", "fix": "f",
                                            "error_type": "code_error", "tags": [],
                                            "created_at": "2026-09-01T00:00:00+08:00",
                                            "hit_count": 0, "status": "active",
                                            "success_count": 0, "fail_count": 1}]},
                              _f, ensure_ascii=False)
                with open(os.path.join(_d54g, "errors.jsonl"), "w", encoding="utf-8") as _f:
                    _f.write(json.dumps(
                        {"kind": "error", "type": "code_error", "message": "m54g",
                         "severity": "high", "status": "open", "root_cause": "carelessness",
                         "timestamp": _fixture_ts(1), "id": "kbx54",
                         "kb_adopted": "kb_1", "suggested_kb_ids": ["kb_1"],
                         "kb_outcome": _outcome}, ensure_ascii=False) + "\\n")

            def _pair54g():
                with open(os.path.join(_d54g, "knowledge_base.json"), encoding="utf-8") as _f:
                    _e = json.load(_f)["entries"][0]
                return (_e["success_count"], _e["fail_count"])

            # 上次真实结论 = fail（KB s=0 f=1）；本次 resolve success。
            # 理想：回退 fail（f→0）再记 success（s→1）→ (1, 0)。
            _seed54g("false")            # 脏字符串：显然意为 False
            _cli54("error_logger.py", "resolve", "--id", "kbx54", "--resolution", "r",
                   "--success", "true", "--evidence", "ev", env=_env54g)
            _p54g_dirty = _pair54g()
            _seed54g(False)              # 反向锁：真 bool 也必须给出同一答案
            _cli54("error_logger.py", "resolve", "--id", "kbx54", "--resolution", "r",
                   "--success", "true", "--evidence", "ev", env=_env54g)
            _p54g_bool = _pair54g()
            check("54g dirty kb_outcome \\"false\\" rolls back the right counter (not truthiness)",
                  _p54g_dirty == (1, 0) and _p54g_bool == (1, 0),
                  f"dirty={_p54g_dirty} bool={_p54g_bool} (want (1, 0))")

            # 54h【正向锁】裸 `denied` 不得再让互不相关的消息塌缩进同一指纹。
            _d54h = os.path.join(TMP, "el54h")
            os.makedirs(_d54h, exist_ok=True)
            _env54h = dict(os.environ, AER_DATA_DIR=_d54h, PYTHONDONTWRITEBYTECODE="1")
            _fps54h = []
            for _m54h in ("user denied the permission request",
                          "the server denied our request",
                          "print denied"):
                _fps54h.append(_json(_cli54("error_logger.py", "log", "--type", "code_error",
                                            "--message", _m54h,
                                            env=_env54h)).get("fingerprint"))
            _real54h = {}
            for _m54h in ("Permission denied: /etc/shadow", "Access denied", "Access is denied"):
                _real54h[_m54h] = _json(_cli54("error_logger.py", "log", "--type", "code_error",
                                               "--message", _m54h,
                                               env=_env54h)).get("fingerprint")
            check("54h bare `denied` no longer collapses unrelated messages into one fingerprint",
                  len(set(_fps54h)) == 3
                  and _real54h["Permission denied: /etc/shadow"] == "code_error:permissiondenied"
                  and _real54h["Access denied"] == _real54h["Access is denied"],
                  f"generic={_fps54h} real={_real54h}")

            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。'''

rep('''            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。''',
    BLOCK, "54 block")

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("测试补丁完成（crlf=%s）" % crlf)
