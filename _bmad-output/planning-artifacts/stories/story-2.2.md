# 故事 2.2 · 学生重提报名时保留原结果

**用户目标**　学生希望重试请求后仍保有原席位或候补位置。

**前置依赖**　2.1

**需求**　FR-003

**架构决策**　ADR-01

**项目规则**　2

**可自动验证的验收标准**

1. 分别为录用者、候补者并发重提，持锁查询已有有效报名后返回原状态和原序号。
2. 同场同生有效行数始终为一，其他候补顺序保持；直接插入第二条有效报名被唯一约束拒绝。

[需求覆盖表](../epics.md) · [架构决策](../architecture/architecture-proctoring-system-2026-12-11/architecture.md) · [项目规则](../../project-context.md)

[实现规格与验收记录](../../implementation-artifacts/spec-2-2-registration-retry.md)
