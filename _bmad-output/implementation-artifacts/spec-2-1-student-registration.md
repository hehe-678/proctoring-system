---
title: 合格学生报名并取得席位或候补顺序
type: feature
created: '2026-12-12'
status: done
baseline_commit: 93a54a1b88208644d6cdf3c6d32c04f3b3dc6304
route: dispatch
review_loop_iteration: 0
context:
  - _bmad-output/planning-artifacts/stories/story-2.1.md
  - _bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md
  - _bmad-output/planning-artifacts/architecture/architecture-proctoring-system-2026-12-11/architecture.md
  - _bmad-output/project-context.md
---

<frozen-after-approval>

## 学生操作

建议学生用现有 Django 用户名和密码从学生登录页进入场次目录，无需管理站点权限。目录展示考试名称、地点、起止及要求到场时间、培养层次和标准学时。选择场次后通过带 CSRF 保护的 POST 表单报名。学生身份取自登录会话；学生档案由可信人员预置，保存硕士或博士层次及跨学期累计缺席数，学生不能从报名表修改这些值。缺席数作为本故事的判定输入，出勤确认和重算留给相应故事。

成功后重定向至本人报名结果，显示场次、录用或候补状态和场内序号；再次登录可查看本人记录。拒绝时显示原因且无有效报名。目录只展示场次信息。本故事验收距开考超过 24 小时的常规窗口，锁定期交互按故事 2.5 交付。

## 受理与验收

1. 在同一事务中按一致顺序锁住场次和学生，复用 TrainingAttempt.is_qualified 和 ExamSession。持锁校验通过才分配场内单调序号，首位录用、其后候补。数据库保证场内序号唯一、每场最多一条录用及每场每生最多一条有效报名。
2. 从实际页面分别提交未通过培训、硕士申请仅博士场、累计缺席两次以及已有录用占用的学生。重叠判定区间是［要求到场，结束）；若只因提前到场而重叠，空场和满场均拒绝；前场结束恰等于后场要求到场时允许。验证不同层次的合格学生可成功报名。
3. PostgreSQL TransactionTestCase 预先提交一个距开考超过 24 小时的空场、两名合格学生及各自的登录会话。两个线程各用独立客户端与数据库连接向同一场次 POST。在两个请求执行争取场次行锁的 SQL 前用有超时的屏障会合，同时放行；通过请求连接的 PostgreSQL 后端 PID 确认连接不同。等待两个请求返回且事务提交后，用独立查询按序读取：恰好两条有效记录、两名学生各一条、序号不同、小号录用、大号候补，且各自页面与数据库一致。
4. 另用事件暂停先发请求在取锁前，让后发请求先提交，再恢复先发请求，断言后发录用、先发候补。同步点仅用于测试，不用 sleep 猜测顺序。直接写入重复场内序号或第二条录用须被数据库拒绝；事务内写入后注入异常，回滚后无该报名。

</frozen-after-approval>

## 代码与任务

- [x] 在 registrations/models.py 与迁移中建立学生档案和报名记录，关联现有账号及场次。
- [x] 在 registrations/services.py 实现持锁校验、占用区间比较、分号与事务写入。
- [x] 在 config/urls.py、registrations/views.py 和对应模板接入学生登录、场次选择、报名和本人结果；在 config/settings.py 注册应用。
- [x] 在 registrations/tests.py 经学生入口验证上述场景，在独立 PostgreSQL 测试库运行项目虚拟环境的 manage.py test registrations exams training --verbosity 2。
- [x] 记录实际测试库名、结果及本地提交，按工作流同步故事状态。

## 实现记录

## 规格变更记录

## 评审记录

已核对学生登录、目录、提交及本人结果入口，使用两个独立 PostgreSQL 后端连接测试同时争取场次锁及逆请求顺序取锁，两个事务提交后核对数据库和各学生页面。test_story21_f778a166c7 中 registrations、exams、training 共 10 项通过，迁移检查通过。
