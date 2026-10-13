#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试侧共用的临时目录回收（单一出口，被 `run_all.py` 与 `stress_concurrency.py` 共用）。

## 为什么单独成一个模块

两个测试脚本此前各自写一句 `shutil.rmtree(path, ignore_errors=True)` 收尾。
那句话有两个问题（v1.9.1 修复，由下游分支第十四轮探针实锤同类形态）：

1. **失败是静默的**。被占用 / 只读位 / 安全软件实时扫描任一种情形都会让整棵树留在
   `%TEMP%`——脚本照常回报 ok，退出码 0，报告里一个字的线索都没有。
   「谁创建的东西谁负责收尾」这条纪律在测试侧被一句 `ignore_errors` 抹掉。
   下游分支实扫 `%TEMP%` 得到 **503 项** `aer*` 残留。
2. **两处各写一份**。同一语义两套实现正是本仓库最高频的缺陷类（口径漂移的温床），
   故抽成单一出口而不是复制两遍。

## 纪律（与生产侧 `common._release_lock_file` 同一口径）

- 删不掉要**重试**（Windows 只读位先 `chmod` 再试一次）；
- 最终仍删不掉的**逐项点名**，绝不假装收尾完成；
- **不因此改退出码**：残留是卫生问题，把它做成断言失败会让「杀软恰好扫到」变成随机红，
  反而比不检查更糟。但必须打印出来——否则「没收尾」和「收尾了」看起来一模一样。
"""
import os
import shutil
import stat


def _force_remove(path):
    """删掉一个文件或目录；Windows 只读位先 chmod 再试一次。返回「是否已不在盘上」。"""
    rm = os.rmdir if os.path.isdir(path) else os.remove
    try:
        rm(path)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        pass
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        rm(path)
    except (OSError, AttributeError):
        pass
    return not os.path.exists(path)


def rmtree_named(path):
    """删掉一棵临时树，返回**删不掉的路径列表**（空列表 = 干净收尾）。

    先用 `shutil.rmtree` 走快路径；失败则自底向上逐项 `_force_remove`，
    把每一项的结果如实收集起来——不吞异常、不假装成功。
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
