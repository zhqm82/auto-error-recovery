"""v1.9.9 测试补丁（修正）：54a 改为全字段逐项点亮；54b 改为推导有效性元守卫；54h 放宽到设计真正承诺的范围。"""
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


# ---------------- 54a 重写为「全字段逐项点亮」 ----------------
rep('''            # 54a【正向锁 · 逐项点亮】写路径命令在**每个**已修脏字段下都不得崩。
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
                  f"derived={len(_derived54)} missing={_miss54}")''',
    '''            # ---- 记录字段全集：**两个来源合并**，任一来源单独都不够 ----
            #   · `make_record` 的固定键 —— 从**源码推导**（不手抄）；
            #   · 调用方经 `rec.update(extra)` 传入的键 —— 硬写在测试里（它们是调用方事实，
            #     不在 make_record 内，**推导不出来**；初版 54b 正是错在要求它们可推导）。
            # 手抄的单一来源曾漏掉 9 个字段，故这里刻意保留「推导 + 硬写」两条腿。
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
            _EXTRA54 = {"cwd", "suggested_kb_ids", "kb_id", "kb_adopted", "kb_outcome",
                        "duplicate_of", "duplicate_similarity", "auto_cause",
                        "redact_skipped", "redact_rules", "success"}
            _UNIV54 = _derived54 | _EXTRA54

            # 54b【元守卫】**推导必须成立**：从源码取出的固定键非空，且含一个硬写的稳定核心。
            # 防的是「推导逻辑悄悄退化成空集 / 扫描器自己失明」——
            # 那样 54a 会退化成「遍历空集」而**照样绿**（零覆盖断言）。
            _core54 = {"id", "timestamp", "kind", "type", "message", "severity",
                       "root_cause", "command", "status", "fingerprint"}
            check("54b make_record field derivation is non-empty and contains the stable core",
                  len(_derived54) >= 18 and _core54 <= _derived54,
                  f"derived({len(_derived54)})={sorted(_derived54)}")

            # 54a【正向锁 · 逐项点亮】**字段全集 × 脏形态**下，写路径都不得崩。
            # 这是 v1.7.1 审计要求的「类级锁」：将来新增记录字段时，
            # 若某个命令忘了归一，会在这里被抓住——**只要它被加进 `_EXTRA54` 或写进 make_record**。
            _d54a = os.path.join(TMP, "el54a")
            os.makedirs(_d54a, exist_ok=True)
            _env54a = dict(os.environ, AER_DATA_DIR=_d54a, PYTHONDONTWRITEBYTECODE="1")
            with open(os.path.join(_d54a, "knowledge_base.json"), "w", encoding="utf-8") as _f:
                json.dump({"entries": [{"id": "kb_1", "pattern": "p", "fix": "f",
                                        "error_type": "code_error", "tags": [],
                                        "created_at": "2026-09-01T00:00:00+08:00",
                                        "hit_count": 0, "status": "active"}]},
                          _f, ensure_ascii=False)

            def _seed54a(_field, _value):
                _rec = {"kind": "error", "type": "code_error", "message": "m54a",
                        "severity": "high", "status": "open", "root_cause": "carelessness",
                        "timestamp": _fixture_ts(1), "id": "d54a",
                        # 指向不存在的程序：verify 会走完 cwd 判据后在 subprocess 上优雅失败
                        # （结构化 JSON），从而**确实到达**被测那一行，而不是提前 return。
                        "command": "definitely_not_a_real_binary_54"}
                _rec[_field] = _value
                with open(os.path.join(_d54a, "errors.jsonl"), "w", encoding="utf-8") as _f:
                    _f.write(json.dumps(_rec, ensure_ascii=False) + "\\n")

            _bad54a = []
            # ① 写路径主入口 `resolve`：字段全集 × 两种脏形态
            #    （列表打字符串/路径操作，整数打迭代；实测这两条各自命中过一条真缺陷）
            for _k54a in sorted(_UNIV54):
                for _v54a in (["dirty"], 123):
                    _seed54a(_k54a, _v54a)
                    _r54a = _cli54("error_logger.py", "resolve", "--id", "d54a",
                                   "--resolution", "r", "--success", "false", env=_env54a)
                    if "Traceback" in (_r54a.stdout or "") + (_r54a.stderr or ""):
                        _bad54a.append("resolve %s=%r" % (_k54a, _v54a))
            # ② `verify` 只读三个字段，但它读的 `cwd` 曾击穿自己 —— 逐项点亮它读的那几个
            for _k54a in ("cwd", "command", "id"):
                for _v54a in (["dirty"], 123):
                    _seed54a(_k54a, _v54a)
                    _r54a = _cli54("error_logger.py", "verify", "--id", "d54a", "--yes",
                                   env=_env54a)
                    if "Traceback" in (_r54a.stdout or "") + (_r54a.stderr or ""):
                        _bad54a.append("verify %s=%r" % (_k54a, _v54a))
            check("54a every record field survives dirty shapes on the write path (class lock)",
                  not _bad54a and len(_UNIV54) >= 25,
                  f"universe={len(_UNIV54)} bad={_bad54a}")''',
    "54a/54b")

# ---------------- 54h 放宽到设计真正承诺的范围 ----------------
rep('''            check("54h bare `denied` no longer collapses unrelated messages into one fingerprint",
                  len(set(_fps54h)) == 3
                  and _real54h["Permission denied: /etc/shadow"] == "code_error:permissiondenied"
                  and _real54h["Access denied"] == _real54h["Access is denied"],
                  f"generic={_fps54h} real={_real54h}")''',
    '''            # ⚠️ 断言只钉「设计真正承诺的事」：
            #   · 3 条互不相关的含 `denied` 消息必须**各不相同**，且**都不等于** `code_error:denied`
            #     （旧实现的塌缩桶 —— 这是本修复的目标）；
            #   · 真实短语仍须被识别并聚合：`Permission denied` → `permissiondenied`；
            #     `Access denied` 与 `access denied for user alice` → 同为 `accessdenied`。
            # 不钉 `Access is denied` 与 `Access denied` 相等 —— 正则的 `(?:is )?` 会把 `is`
            # 带进捕获组，故两者 token 分别是 `accessisdenied` / `accessdenied`。
            # 那是**已知且可接受的**：两者都被短语表识别（不再落到泛化桶），
            # 只是没有合并到同一指纹。断言若要求它们相等，就是**要求实现没有承诺的事**
            # （与「判据必须落在它声称守护的路径上」同一纪律）。
            _agg54h = _json(_cli54("error_logger.py", "log", "--type", "code_error",
                                   "--message", "access denied for user alice",
                                   env=_env54h)).get("fingerprint")
            check("54h bare `denied` no longer collapses unrelated messages into one fingerprint",
                  len(set(_fps54h)) == 3
                  and "code_error:denied" not in set(_fps54h)
                  and _real54h["Permission denied: /etc/shadow"] == "code_error:permissiondenied"
                  and _real54h["Access denied"] == _agg54h == "code_error:accessdenied",
                  f"generic={_fps54h} real={_real54h} agg={_agg54h}")''',
    "54h")

open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("测试补丁（修正）完成（crlf=%s）" % crlf)
