# v1.0 时代报告归档（2026-09-21）

> 归档日期：2026-09-26 ｜ 方式：`mv`（**逐字节原样，未修改内容**）
> 依据：`CLEANUP_LIST_R2.md` 的 Tier B（用户批准「只做 Tier B」）

---

## 为什么归档

这 6 份报告均对应 **v1.0 时代**（当前版本 v1.7.2），内容已被后续材料覆盖：

| 文件 | 主题 | 覆盖它的后续材料 |
|---|---|---|
| `AUDIT_REPORT.md` | 审计 `v1.9.18`（**旧版本号体系**） | `AUDIT_REPORT_V171/V172.md` |
| `AUDIT_REPORT_DIAGNOSTIC.md` | 诊断版全代码精读（`v1.0`） | `AUDIT_REPORT_V171/V172.md` |
| `CHANGE_REVIEW_REPORT.md` | 外部改动审查（`1.0.0`） | `CHANGELOG.md` |
| `LISTING_READINESS_AUDIT.md` | 上架就绪度评估 | `MARKETPLACE_COMPLIANCE_REPORT.md` + 后续审计 |
| `MARKETPLACE_COMPLIANCE_REPORT.md` | 市场上架合规查验（`1.0.0`） | `_verify_zip.py` 的 23 项自动验证 |
| `SIMPLIFICATION_AUDIT.md` | 精简优化评估（`1.0` 终态） | `EVOLUTION_ROADMAP.md` |

**归档而非删除**：它们是 v1.0 时代审计与评估的原始证据，删除不可逆。

**实测无引用**：全目录 `.py`/`.json` 无命中；交付包内亦无引用（`.md` 本就不进市场包）。

---

## 完整性清单（归档时实测，移动前后逐字节比对 6/6 IDENTICAL）

```
4a201156a6d41196675ed55bf525db80  AUDIT_REPORT.md                     5193 B
8ef3504533b9bb3dd137bb2e56e3747d  AUDIT_REPORT_DIAGNOSTIC.md          26511 B
cdbc7f8b9a2fd8992dd9b40c85972363  CHANGE_REVIEW_REPORT.md             21632 B
1103e54a5f2f45a76ef8d02319fb5a2b  LISTING_READINESS_AUDIT.md          22149 B
ff387e4b6d85e4aec53a1d0db66ccf4c  MARKETPLACE_COMPLIANCE_REPORT.md    11911 B
4b822ad10fca670d575ca0eda42654fd  SIMPLIFICATION_AUDIT.md             16816 B
```

校验命令（项目根执行）：

```bash
md5sum _archive/reports-v1.0-era/*.md
```

---

## 回滚

纯移动，可逆：

```bash
mv _archive/reports-v1.0-era/*.md .
```

---

## 根目录保留的当前状态文档

- `EVOLUTION_ROADMAP.md` —— 活文档
- `AUDIT_REPORT_V171.md` / `AUDIT_REPORT_V172.md` —— 最近两轮上架前审计
- `CLEANUP_RECORD.md` —— 两轮清理的执行记录
- `PROJECT_ROOT_HYGIENE.md` —— 项目根卫生扫描与脚本归档记录
