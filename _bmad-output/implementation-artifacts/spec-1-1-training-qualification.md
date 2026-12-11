---
title: 学生通过培训取得跨学期资格
type: feature
created: '2026-12-11'
status: done
baseline_commit: bbd0c6f64600064157067dff29792a82f998e172
route: dispatch
review_loop_iteration: 0
context:
  - _bmad-output/planning-artifacts/stories/story-1.1.md
  - _bmad-output/project-context.md
---

<frozen-after-approval>

## 用户目标

学生每次培训考试均按本次成绩判定资格。通过后，后续学期报名可复用同一学生的资格。

## 范围

实现 FR-001。拟通过受信任的 Django 管理命令录入已经评定的考试成绩。每次成绩关联学生及学期，是否取得资格按该学生所有学期中是否存在成绩达到 90 分的记录判定。

| 初始条件 | 操作 | 验收结果 |
|---|---|---|
| 学生尚无资格 | 首考 89 分，多次补考均低于 90 分 | 每次成绩均可登记，学生仍可继续补考 |
| 同一学生已有未通过记录 | 补考恰得 90 分 | 当次即取得资格；下一学期查询仍有资格 |
| 另一学生尚无考试记录 | 首考 91 分 | 当次即取得资格 |

</frozen-after-approval>

## 代码与任务

- [x] 新建 `manage.py`、`config/settings.py` 和包初始化文件，复用项目虚拟环境及 PostgreSQL 的 PG 环境变量。
- [x] 在 `training/models.py` 使用 Django 用户标识关联考试成绩，并实现跨学期资格查询。生成 `training/migrations/0001_initial.py`。
- [x] 在 `training/management/commands/record_training_score.py` 接收学生、学期及成绩。一次调用登记一次成绩；同一学生同一学期可多次补考。
- [x] 在 `training/tests.py` 经成绩录入入口验证上表三种情形，另核对学生之间的资格隔离。
- [x] 测试及评审后同步故事 1.1 的开发状态。

## 验证

执行 `.\.venv\Scripts\python.exe manage.py test training --verbosity 2`，记录实际测试库名及结果。迁移由 Django 测试运行器应用到独立测试库。

## 实现记录

## 规格变更记录

## 评审记录

- 功能审查：已增加逐笔学期断言。
- 验证审查：已核对春秋两学期与对应成绩的持久化结果。
- 边界审查：并发删除正在登记成绩的账号可能导致命令收到外键异常；数据库会拒绝写入。此低频管理操作保留数据库现有保护。
- PostgreSQL 测试库 test_proctoring_dev：2 项测试通过，覆盖全部三个验收场景和学生隔离。

### 2026-12-12 · 提交 8fa64ba 的验收审查

结论：故事 1.1 通过。FR-001 规定根据每次考试成绩判定，达 90 分自动授予跨学期资格，补考次数不限。原故事卡与 FR-001 均未指定学生自行线上考试或录入成绩。受信任的管理命令逐笔登记成绩；资格查询按学生匹配任一次达标成绩，跨学期生效。

在 PostgreSQL 测试库 `test_proctoring_dev` 复跑 `.\.venv\Scripts\python.exe manage.py test training --verbosity 2`，2 项通过。第一项对 89、75、89 分逐次断言无资格，补考 90 分立即有资格，春季再考 89 分仍有资格，并逐笔核对学期及分数。第二项断言首考 91 分的学生有资格，同时另一学生无资格。检查模型及命令确认没有尝试次数上限。

非阻塞观察：干净检出后的依赖安装缺少清单，本次复测使用项目已有虚拟环境。并发删除学生账号的边界见上条评审记录。
