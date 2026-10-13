"""v1.9.10 补丁：库字段未归一就做字符串操作（5 处）。

同类缺陷的两个已证实实例：
  · `error_logger._ts_ok` —— 非字符串 `timestamp` → AttributeError（影响 5 个带时间过滤的命令）
  · `self_review._accept_guardrail` —— 非字符串 `fingerprint` → AttributeError
另三处是同族「单出口内部未自保」（调用方目前都已归一，但出口自身不设防）：
  · `common.reflection_quality` / `common._tokenize_cached` / `common.safe_package_name`
"""
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CM = os.path.join(ROOT, "auto-error-recovery", "scripts", "common.py")
EL = os.path.join(ROOT, "auto-error-recovery", "scripts", "error_logger.py")
SR = os.path.join(ROOT, "auto-error-recovery", "scripts", "self_review.py")


def patch(path, subs):
    raw = open(path, "rb").read().decode("utf-8")
    crlf = raw.count("\r\n") > 0
    s = raw.replace("\r\n", "\n")
    for i, (old, new) in enumerate(subs):
        n = s.count(old)
        assert n == 1, "%s sub#%d want 1 got %d :: %r" % (os.path.basename(path), i, n, old[:70])
        s = s.replace(old, new, 1)
    open(path, "wb").write((s.replace("\n", "\r\n") if crlf else s).encode("utf-8"))
    print("  ok %s (crlf=%s, %d 处)" % (os.path.basename(path), crlf, len(subs)))


# ------------------------------------------------------------------ common.py
patch(CM, [
    # ① reflection_quality：出口自身归一（调用方目前都归一了，但出口不该靠调用方守规矩）
    ('''    t = (text or "").strip()
    if not t:
        return "empty", "反思为空，请填写具体预防措施"''',
     '''    # v1.9.10：出口自身归一。此前是 `(text or "").strip()` —— 入参不是字符串时
    # （如 `reflection: 123`）直接 AttributeError。当前两个调用方恰好都已归一
    # （`error_logger` 传 CLI 串、`self_review` 传 `_as_str(...)`），
    # 但**「口径集中」的出口不该依赖调用方守规矩**：判据只有一个出口，
    # 就意味着**只有这里需要自保**。`_text_or_empty` 是「非字符串当空串」的唯一定义处。
    t = _text_or_empty(text).strip()
    if not t:
        return "empty", "反思为空，请填写具体预防措施"'''),
    # ② _tokenize_cached：同上（tokenize 已归一，缓存层自身也归一）
    ('''    low = (text or "").lower()''',
     '''    # v1.9.10：缓存层自身归一。`tokenize` / `tokenize_for_match` 都经 `_text_or_empty`
    # 后才会到达这里，但 `@lru_cache` 的入参哈希发生在**进入函数之前** ——
    # 保持这里自保，是为了让「分词族只此一个出口」这句话在**每一层**都成立。
    low = _text_or_empty(text).lower()'''),
    # ③ safe_package_name：isinstance 已保证是 str，去掉多余的 or ""（它会被误读成「可能不是 str」）
    ('''    n = (name or "").strip()
    if not n:
        return False, "包名为空"''',
     '''    # v1.9.10：上一行的 `isinstance` 已排除非字符串，此处不必再 `or ""` ——
    # 留着它会让读者以为「这里可能还不是 str」，也会让
    # 「库字段裸做字符串操作」的结构扫描产生误报。
    n = name.strip()
    if not n:
        return False, "包名为空"'''),
])

# -------------------------------------------------------------- error_logger.py
patch(EL, [
    ('''    raw = (ts or "").strip()
    if not raw:
        return False''',
     '''    # v1.9.10：`timestamp` 是**手工可编辑**的记录字段，必须经 as_str 归一。
    # 缺陷背景：旧写法 `(ts or "").strip()` —— 非字符串（dict/list/int/bool）时
    # `ts or ""` 得到**非空的原值**，随后 `.strip()` 抛
    # `AttributeError: 'dict' object has no attribute 'strip'`。
    # 可达路径（实测 rc=1 + 裸栈）：
    #   `archive --before ...` / `purge --before ...` / `query --since ...` /
    #   `stats --since ...` / `metrics --since ...` —— **5 个命令**。
    # 为什么 v1.9.2 的两层探针没抓到：探针从未给这些命令传时间过滤参数，
    # 于是 `if args.before and ...` 短路、`_ts_ok` 根本没被调用
    # —— **不是字段没扫，是「到达那一行的参数组合」没扫**。
    raw = as_str(ts, "").strip()
    if not raw:
        return False'''),
])

# ---------------------------------------------------------------- self_review.py
patch(SR, [
    ('''    samples = [r.get("message", "") for r in records
               if (r.get("fingerprint") or "").strip() == accept_fp]''',
     '''    # v1.9.10：`fingerprint` 是手工可编辑字段，比较前必须经 `_as_str` 归一。
    # 缺陷背景：旧写法 `(r.get("fingerprint") or "").strip()` —— dict/list 时
    # `or ""` 不生效（非空即真），`.strip()` 抛 AttributeError。
    # 可达路径（实测 rc=1 + 裸栈）：3 条同脏指纹的记录凑出 `static_rule` 草稿后
    # `guardrails --accept "<草稿指纹>" --reverse-lock <样例>`。
    # 注意本文件其余处**都**用了 `_as_str`（`_guardrail_drafts` / `_report_data` /
    # `compute_metrics`）—— **这一处是漏网的唯一一处**，
    # 正是「同一缺陷类只修了一部分」的又一实例。
    samples = [r.get("message", "") for r in records
               if _as_str(r.get("fingerprint"), "").strip() == accept_fp]'''),
])
print("补丁完成")
