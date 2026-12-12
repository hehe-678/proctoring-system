# 故事 1.1 · 学生通过培训取得跨学期资格

**用户目标**　学生希望凭本次培训成绩取得资格，并在后续学期继续报名。

**前置依赖**　无前置故事

**需求**　FR-001

**架构决策**　ADR-01

**项目规则**　1

**可自动验证的验收标准**

1. 无资格学生考得89分，资格仍未授予；连续多次未通过后仍可补考。
2. 某次补考恰得90分，自动授予资格，下一学期仍有效；另一学生首次取得91分同样通过。

[需求覆盖表](../epics.md) · [架构决策](../architecture/architecture-proctoring-system-2026-12-11/architecture.md) · [项目规则](../../project-context.md)

[实现规格与验收记录](../../implementation-artifacts/spec-1-1-training-qualification.md)
