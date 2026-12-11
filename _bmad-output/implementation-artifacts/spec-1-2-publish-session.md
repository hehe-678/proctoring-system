---
title: 教师发布一个学生名额的场次
type: feature
created: '2026-12-12'
status: done
baseline_commit: 05e634d7b01062867c365dc0fd1e968ff9bd88af
route: dispatch
review_loop_iteration: 0
context:
  - _bmad-output/planning-artifacts/stories/story-1.2.md
  - _bmad-output/implementation-artifacts/epic-1-context.md
  - _bmad-output/project-context.md
---

<frozen-after-approval>

## 用户目标

教师登录后填写考试安排、标准学时和允许报名的培养层次，发布含一个学生名额的场次，并能回读本人发布的数据。沿用 FR-015 和原故事卡；报名、候补及名额分配属于后续故事。

## 发布入口与归属

采用 Django 管理站点的新增表单作为教师入口。给教师账号授予站点访问权以及场次新增、查看权限。发布者取自当前登录身份；表单不接受另选发布者。教师的列表和详情按发布者过滤，场次发布后只读。学生名额固定为一。

## 验收

| 操作 | 可验证结果 |
|---|---|
| 登录教师分别发布仅博士、硕博均可两场考试 | 从本人记录回读发布者、考试名称、日期、起止时间、地点、提前到场分钟数、培养层次及标准学时；每场一个学生名额 |
| 输入十进制学时 0.25、0.5、1.5 | 第一项显示校验错误且无记录；后两项分别保存为 2、6 个四分之一单位，回读为 0.5、1.5 |
| 绕过表单直接写入奇数标准单位 | PostgreSQL 约束拒绝写入；事务回滚 |
| 切换为另一位有发布权限的教师或普通学生 | 另一教师无法查看原教师场次；普通学生无法发布 |

</frozen-after-approval>

## 代码与任务

- [x] 在 `config/settings.py` 和 `config/urls.py` 接入 Django 管理站点、认证会话、模板及 CSRF 保护，复用现有用户模型。
- [x] 在 `exams/models.py` 与 `exams/migrations/0001_initial.py` 建立场次模型及数据库约束。
- [x] 在 `exams/admin.py` 实现有归属范围的发布与回读；输入用十进制精确换算，禁止静默舍入。
- [x] 在 `exams/tests.py` 经实际入口验证上述验收表，并直接验证 PostgreSQL 约束。
- [x] 在项目虚拟环境运行 `python manage.py test exams training --verbosity 2`，核对独立测试库及 1.1 回归结果，记录审查结论并同步 1.2 状态。

## 实现记录

## 规格变更记录

## 评审记录

通过实际管理站点登录、发布、列表与详情入口验证两位普通教师的数据隔离，核对持久化字段、只读限制、学时换算及 PostgreSQL 约束。独立库 test_proctoring_dev 中 exams 和 training 共 4 项测试通过。
独立审查 30d06f2 通过。初测版本与提交一致。两位普通教师的管理站点发布、归属、列表及详情隔离符合故事卡要求。修正零单位可绕过表单最小值的数据库约束，并改用独立预期值验证详情中的日期、起止时间、提前到场分钟及名额。目标提交和修正版本分别在 test_proctoring_dev 通过 exams、training 全部 4 项测试。
