#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""共享常量与工具（被各脚本 import，避免阈值/分类法漂移）。

数据目录可通过环境变量 AER_DATA_DIR 覆盖，便于测试隔离与用户自定义位置。
"""
import os

# 根因六分类（禁止用 unclassified 作为产出值；仅作历史数据兼容保留在 LEGACY 中）
ROOT_CAUSES = [
    "knowledge_gap",      # 知识缺口：不知道正确做法
    "process_flaw",       # 流程缺陷：步骤遗漏、顺序错误
    "carelessness",       # 粗心大意：拼写、路径、参数错误
    "environment",        # 环境问题：权限、依赖、网络、系统
    "user_feedback",      # 用户反馈：用户纠正或拒绝
    "outdated_knowledge", # 知识过时：用了已废弃的方法
]
# 历史兼容：老数据可能含此值，读取时不报错，但不再主动产出
LEGACY_ROOT_CAUSES = ROOT_CAUSES + ["unclassified"]

# 错误类型受控枚举（error_logger 与 knowledge_base 共用，避免两处口径漂移）
ERROR_TYPES = ["tool_error", "code_error", "logic_error", "validation_error", "other"]

# 过时判定（prune 与 stale-check 共用同一函数，消除 90/180 天口径冲突）
STALE_DAYS = 90       # 命中为 0 且超过此天数 → 可能过时
STALE_MAX_DAYS = 180  # 不论命中，超过此天数 → 复核

DATA_DEFAULT_SUBDIR = os.path.join(".doubao", "auto_error_recovery")


def data_dir():
    """返回数据存储目录，可用 AER_DATA_DIR 覆盖（便于测试隔离）。"""
    override = os.environ.get("AER_DATA_DIR")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), DATA_DEFAULT_SUBDIR)


def is_stale(entry, now):
    """统一过时判定，prune 与 stale-check 都调用它。

    规则：命中为 0 且年龄 > STALE_DAYS，或年龄 > STALE_MAX_DAYS。
    """
    created = entry.get("created_at", "")
    if not created:
        return False
    try:
        created_dt = datetime_fromiso(entry["created_at"])
    except (ValueError, TypeError):
        return False
    from datetime import datetime
    age_days = (now - created_dt).days
    hits = entry.get("hit_count", 0)
    if hits <= 0 and age_days > STALE_DAYS:
        return True
    if age_days > STALE_MAX_DAYS:
        return True
    return False


def datetime_fromiso(s):
    from datetime import datetime, timezone, timedelta
    # 兼容 "2026-09-16T10:51:03+08:00" 与无时区形式
    txt = s.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(txt)
    except ValueError:
        # 去掉时区再解析
        base = txt[:-6] if txt[-6] in "+-" and txt[-3] == ":" else txt
        return datetime.fromisoformat(base)


CST = None  # 延迟导入，避免循环；error_logger/knowledge_base 各自维护时区
