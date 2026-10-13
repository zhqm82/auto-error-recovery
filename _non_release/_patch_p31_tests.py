"""v1.10.0（P3-1）测试补丁：新增 56a–56g（reclaim 的锁）。"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
P = os.path.join(ROOT, "auto-error-recovery", "test", "run_all.py")

raw = open(P, "rb").read().decode("utf-8")
crlf = raw.count("\r\n") > 0
s = raw.replace("\r\n", "\n")

ANCHOR = """            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。"""

BLOCK = '''            # 56a-56g【v1.10.0 · P3-1】旁路载体的盘点与回收（`reclaim`）的锁。
            #
            # 背景：本工具会写下**只创建、无回收**的旁路载体（坏行留证 / 损坏现场 /
            # 半截产物 / 锁探测孤儿 / 归档），而 `purge` / `delete` / `archive` 都只动主文件。
            # 其中前几类**保留未脱敏的原文** —— 「已处置」曾经只是文档性假象。
            _d56 = os.path.join(TMP, "el56")
            os.makedirs(os.path.join(_d56, "reports"), exist_ok=True)
            _env56 = dict(os.environ, AER_DATA_DIR=_d56, PYTHONDONTWRITEBYTECODE="1")

            def _cli56(*a, **kw):
                return subprocess.run([PY, "-S", os.path.join(SCRIPTS, "error_logger.py")] + list(a),
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", env=kw.get("env", _env56), timeout=90)

            def _mk56(rel, content="x", age_s=9999):
                _p = os.path.join(_d56, rel)
                os.makedirs(os.path.dirname(_p), exist_ok=True)
                with open(_p, "w", encoding="utf-8") as _f:
                    _f.write(content)
                _t = _time.time() - age_s
                os.utime(_p, (_t, _t))
                return _p

            def _files56():
                _out = []
                for _r, _dn, _fn in os.walk(_d56):
                    for _f in _fn:
                        _out.append(os.path.relpath(os.path.join(_r, _f), _d56).replace(os.sep, "/"))
                return sorted(_out)

            # 每个类别一个载体（含 reports/ 下的 tmp），外加三个**必须永不列入**的文件
            _mk56("errors.jsonl.corrupt-lines", "坏行原文 CANARY56")
            _mk56("errors.jsonl.corrupt", "整文件损坏现场")
            _mk56("errors.jsonl.tmp", "half")
            _mk56("reports/2026-01-01-weekly.md.tmp", "half")
            _mk56(".aer.lock.probe-123-456", "")
            _mk56("errors.archive.jsonl", '{"a":1}')
            _mk56(".aer.lock", "999999 0")
            _mk56("errors.jsonl", '{"kind":"error"}')
            _mk56("knowledge_base.json", "{}")
            _mk56("reports/2026-01-01-weekly.md", "# 报告")

            # 56a【正向锁 · 逐项点亮】5 个类别**每一个**都必须被认出来。
            _j56a = _json(_cli56("reclaim"))
            _by56a = {it["name"]: it["category"] for it in _j56a.get("items", [])}
            _want56a = {"errors.jsonl.corrupt-lines": "quarantine",
                        "errors.jsonl.corrupt": "scene",
                        "errors.jsonl.tmp": "tmp",
                        "reports/2026-01-01-weekly.md.tmp": "tmp",
                        ".aer.lock.probe-123-456": "lock-probe",
                        "errors.archive.jsonl": "archive"}
            _miss56a = {k: (v, _by56a.get(k)) for k, v in _want56a.items() if _by56a.get(k) != v}
            check("56a reclaim recognises every carrier category (6 lit, incl. reports/ tmp)",
                  not _miss56a, f"got={_by56a} miss={_miss56a}")

            # 56b【安全锁 · 逐项点亮】**绝不列入**：活锁与主数据文件。
            # 删活锁会破坏互斥 → 并发写静默丢记录 → 直接违反第一铁律。
            _forbid56b = [n for n in (".aer.lock", "errors.jsonl", "knowledge_base.json",
                                      "reports/2026-01-01-weekly.md") if n in _by56a]
            check("56b reclaim never lists the live lock or the primary data files",
                  not _forbid56b, f"forbidden listed: {_forbid56b}")

            # 56c【闸门】默认**只盘点**：一个文件都不动；`--yes` 无 `--category` 必须被拒。
            _before56c = _files56()
            _j56c = _json(_cli56("reclaim"))
            _r56c_yes = _cli56("reclaim", "--yes")
            _j56c_yes = _json(_r56c_yes)
            check("56c inventory-only by default, and --yes without --category is refused",
                  _j56c.get("removed") == [] and _files56() == _before56c
                  and _j56c_yes.get("ok") is False
                  and _j56c_yes.get("error_type") == "usage_error",
                  f"removed={_j56c.get('removed')} changed={_files56() != _before56c} "
                  f"yes={_j56c_yes.get('error_type')}")

            # 56d【canary】载荷**永不出现载体内容**（这些文件存在的理由就是「原文证据」）。
            _r56d = _cli56("reclaim", "--category", "quarantine", "--yes")
            check("56d reclaim never prints carrier content (canary absent, content_printed=false)",
                  "CANARY56" not in (_r56d.stdout or "")
                  and _json(_r56d).get("content_printed") is False,
                  f"canary leaked={('CANARY56' in (_r56d.stdout or ''))}")

            # 56e【元守卫】命名范围闸必须**精确**：
            #   · `.aer.lock` 不匹配任何类别（`.tmp` 要求以 .tmp 结尾；`lock-probe` 要求 `.probe-`）；
            #   · `x.corrupt` 不得被误判成 `x.corrupt-lines`（后缀必须锚定到结尾）。
            _cm56 = __import__("common")
            _cl56 = _cm56._reclaim_classify
            _gate56 = [("errors.jsonl.corrupt", "scene"),
                       ("errors.jsonl.corrupt-lines", "quarantine"),
                       (".aer.lock", None),
                       ("errors.jsonl", None),
                       ("knowledge_base.json", None),
                       (".aer.lock.probe-1-2", "lock-probe")]
            _bad56e = [(_n, _cl56(_n, True), _w) for _n, _w in _gate56
                       if _cl56(_n, True) != _w]
            check("56e the naming gate is exact (lock excluded; .corrupt != .corrupt-lines)",
                  not _bad56e, str(_bad56e))

            # 56f【正向锁】`*.tmp` 的**宽限期**：新鲜 tmp 只点名、不删（可能是并发写的中间态）；
            # 旧 tmp 照常回收。两侧都要证。
            _fresh56 = _mk56("knowledge_base.json.tmp", "fresh", age_s=0)
            _j56f = _json(_cli56("reclaim"))
            _r56f = _json(_cli56("reclaim", "--category", "tmp", "--yes"))
            check("56f a fresh .tmp is deferred (named, not deleted); the old one is reclaimed",
                  "knowledge_base.json.tmp" in [x["name"] for x in _j56f.get("deferred", [])]
                  and os.path.exists(_fresh56)
                  and "knowledge_base.json.tmp" not in _r56f.get("removed", [])
                  and "errors.jsonl.tmp" in _r56f.get("removed", [])
                  and not os.path.exists(os.path.join(_d56, "errors.jsonl.tmp")),
                  f"deferred={[x['name'] for x in _j56f.get('deferred', [])]} "
                  f"removed={_r56f.get('removed')} fresh_exists={os.path.exists(_fresh56)}")

            # 56g【正向锁 · 三档】名字像载体但**不是普通文件**（目录）→ 进 `unreadable`
            # 且**不删**；`--dry-run` 一律不落盘。
            os.makedirs(os.path.join(_d56, "weird.corrupt-lines"), exist_ok=True)
            _j56g = _json(_cli56("reclaim"))
            _r56g = _json(_cli56("reclaim", "--category", "quarantine", "--yes", "--dry-run"))
            _still56g = os.path.isdir(os.path.join(_d56, "weird.corrupt-lines"))
            _pre56g = _mk56("other.jsonl.corrupt-lines", "x")
            _r56g2 = _json(_cli56("reclaim", "--category", "quarantine", "--yes", "--dry-run"))
            check("56g non-regular files are named not deleted; --dry-run never touches disk",
                  any(u.get("name") == "weird.corrupt-lines" for u in _j56g.get("unreadable", []))
                  and _still56g
                  and _r56g.get("preview") is True and _r56g.get("removed") == []
                  and _r56g2.get("removed") == [] and os.path.exists(_pre56g),
                  f"unreadable={_j56g.get('unreadable')} dir={_still56g} "
                  f"preview={_r56g.get('preview')} removed={_r56g.get('removed')}")

            # 37f【正向锁】BOM 的 CSV 必须能**正确**导入（utf-8-sig 剥 BOM）。'''

assert s.count(ANCHOR) == 1, "anchor = %d" % s.count(ANCHOR)
s = s.replace(ANCHOR, BLOCK, 1)
open(P, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
print("测试补丁完成（crlf=%s）" % crlf)
