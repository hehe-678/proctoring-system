# 高校监考资格认证与场次申请系统

## 项目分工

**song** 负责需求分析与业务规则确认、架构方案选择、功能开发、测试验证和文档整理。

## 项目简介

本系统面向高校监考管理，支持培训资格认证、考试场次发布、报名与候补、出勤登记和监考学时统计。

[定稿 PRD](_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md) · [架构 ADR](_bmad-output/planning-artifacts/architecture/architecture-proctoring-system-2026-12-11/architecture.md) · [项目上下文](_bmad-output/project-context.md) · [15 张故事卡及验收记录索引](_bmad-output/planning-artifacts/epics.md) · [决策日志](decision-log.md)

## AI 使用声明

我在 VS Code 中使用 AI 辅助开发，业务规则和关键技术方案由我确认。

| 工具或模型 | 项目使用的版本 |
| --- | --- |
| BMAD Method | 6.12.1（Core、BMM） |
| OpenAI Codex | VS Code 会话记录中的 CLI 版本为 `0.176.0-alpha.10` |
| OpenAI 模型 | 主要使用 `gpt-6.2-astra`，部分会话使用 `gpt-6.3-astra` |

## 与 BMAD 智能体的交互过程

| 阶段 | BMAD 工作流 | 交互与决策 |
| --- | --- | --- |
| 需求分析 | `bmad-product-brief` | 智能体提出由教师登记或审核培训证明，我改为按考试成绩判定资格。 |
| 产品规划 | `bmad-prd` | 我纠正了统一按 0.5 学时计量的建议，明确教师按 0.5 学时登记，系统减半后保留到 0.25 学时。 |
| 架构设计 | `bmad-architecture`、`bmad-project-context` | 我比较候选方案，确认五项架构决策，再由智能体整理为开发规范。 |
| 任务拆分 | `bmad-create-epics-and-stories`、`bmad-sprint-planning` | 我和智能体将需求拆为 3 个 Epic、15 个用户故事，逐项明确验收条件并安排迭代。 |
| 开发与审查 | `bmad-build`、`bmad-code-review` | 我按故事推进开发和测试，根据审查结果修正问题，例如核对并发报名时能否保证一个名额只录用一人。 |

## 项目文件结构

以下列出仓库中的主要文件和目录。可直接查看[项目演示录屏](./project-recording.mp4)、[AI 对话记录](./ai-conversations/)和[实验 A 复盘](./retrospective.md)。

```text
proctoring-system/
├── README.md                       # 项目说明与运行指南
├── project-recording.mp4           # 项目演示录屏
├── decision-log.md                 # 人机决策日志
├── retrospective.md                # 实验 A 的五项度量、结论与证据索引
├── ai-conversations/               # 需求、架构、开发与审查的 AI 对话记录
├── manage.py                       # Django 管理命令入口
├── requirements.txt                # Python 依赖
├── .gitignore                      # Git 忽略规则
├── config/                         # Django 配置、路由和本机演示设置
├── training/                       # 培训成绩录入与资格判定
│   └── management/commands/        # 培训成绩录入命令
├── exams/                          # 教师发布场次、登记出勤与查看统计
│   └── templates/admin/exams/      # 教师端管理页面模板
├── registrations/                  # 学生报名与监考记录
│   ├── models.py                   # 学生档案、报名、出勤与学时数据模型
│   ├── services.py                 # 报名、候补递补、名单锁定与学时计算
│   ├── views.py                    # 学生端场次目录、报名与结果查询
│   ├── templates/registrations/    # 学生端页面模板
│   ├── static/registrations/       # 学生端样式 student.css
│   └── management/commands/        # 缺席记录核对命令
└── _bmad-output/
    ├── project-context.md          # 技术栈与开发规范
    ├── planning-artifacts/
    │   ├── briefs/                 # 产品简报
    │   ├── prds/                   # 产品需求文档
    │   ├── architecture/           # 架构设计与决策记录（ADR）
    │   ├── epics.md                # Epic 与故事索引
    │   └── stories/                # 用户故事
    └── implementation-artifacts/
        ├── epic-*-context.md       # Epic 上下文
        ├── spec-*.md               # 实施规格与验证记录
        └── sprint-status.yaml      # 迭代进度与故事状态
```

## 运行指南

### 1. 环境要求

以下步骤适用于 Windows PowerShell。已验证的环境为 Python 3.11.8、Django 5.2.20、psycopg 和 psycopg-binary 3.3.10、PostgreSQL 17.12。

请准备 Python 3.11 启动器 `py` 和 PostgreSQL 17 命令行工具，在仓库根目录的同一个 PowerShell 窗口中依次执行命令。演示使用独立的本地数据库实例。

### 2. 安装依赖

pip 默认连接 PyPI。如本机访问 PyPI 超时，可先在当前 PowerShell 设置镜像 `$env:PIP_INDEX_URL = 'https://pypi.tuna.tsinghua.edu.cn/simple'`，再执行下列安装命令。

```powershell
py -3.11 -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw '依赖安装失败' }
& $python -m pip check
```

### 3. 初始化数据库

将 `$pgBin` 指向本机 PostgreSQL 的 bin 目录。在提示符输入自己设定的数据库密码。初始化会使用该密码创建专用实例的管理角色。Django 测试会在此实例中创建并销毁 `test_proctoring_demo`。

```powershell
$pgBin = 'D:\pgsql\bin'
$pgDir = Join-Path ([IO.Path]::GetTempPath()) ('proctoring-demo-' + [guid]::NewGuid().ToString('N'))
$env:PGHOST = '127.0.0.1'
$socket = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$socket.Start()
$env:PGPORT = [string]$socket.LocalEndpoint.Port
$socket.Stop()
$env:PGUSER = 'demo_owner'
$env:PGDATABASE = 'proctoring_demo'
$env:PGPASSWORD = [Net.NetworkCredential]::new('', (Read-Host '设置本次演示数据库密码' -AsSecureString)).Password
$env:DJANGO_SECRET_KEY = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$pwFile = [IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($pwFile, $env:PGPASSWORD, [Text.UTF8Encoding]::new($false))
    & "$pgBin\initdb.exe" -D $pgDir -U $env:PGUSER --pwfile=$pwFile -A scram-sha-256 --encoding=UTF8 --locale=C
    if ($LASTEXITCODE) { throw '数据库初始化失败' }
} finally { Remove-Item -LiteralPath $pwFile }
& "$pgBin\pg_ctl.exe" -D $pgDir -l "$pgDir\server.log" -o "-h 127.0.0.1 -p $env:PGPORT" -w start
if ($LASTEXITCODE) { throw '数据库启动失败' }
& "$pgBin\createdb.exe" $env:PGDATABASE
if ($LASTEXITCODE) { throw '演示库创建失败' }
& $python manage.py migrate
```

### 4. 创建演示账号

在新演示库执行一次。设置两个本机密码并记住它们。教师只有场次发布和查看权限；学生为硕士，培训命令记录一次 90 分的合格成绩。

```powershell
$env:DEMO_TEACHER_PASSWORD = [Net.NetworkCredential]::new('', (Read-Host '设置教师密码' -AsSecureString)).Password
$env:DEMO_STUDENT_PASSWORD = [Net.NetworkCredential]::new('', (Read-Host '设置学生密码' -AsSecureString)).Password
@'
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import transaction
from registrations.models import StudentProfile
with transaction.atomic():
    users = get_user_model().objects
    teacher = users.create_user("demo_teacher", password=os.environ["DEMO_TEACHER_PASSWORD"], is_staff=True)
    teacher.user_permissions.add(*Permission.objects.filter(content_type__app_label="exams", codename__in=["add_examsession", "view_examsession"]))
    student = users.create_user("demo_student", password=os.environ["DEMO_STUDENT_PASSWORD"])
    StudentProfile.objects.create(user=student, level="masters")
'@ | & $python manage.py shell -c "import sys; exec(sys.stdin.read())"
Remove-Item Env:DEMO_TEACHER_PASSWORD, Env:DEMO_STUDENT_PASSWORD
& $python manage.py record_training_score demo_student demo 90
```

### 5. 运行测试与启动服务

```powershell
& $python manage.py test
```

测试完成后运行本机 HTTP 服务。演示设置使用北京时间和回环地址；`--insecure` 让本地开发服务器提供后台静态文件。端口 8000 需空闲。

```powershell
& $python manage.py runserver 127.0.0.1:8000 --settings=config.demo --insecure --noreload
```

## 功能演示

### 1. 教师发布场次

用普通浏览器窗口打开 [教师后台](http://127.0.0.1:8000/admin/)，以 `demo_teacher` 登录，在 Exam sessions 中新增场次。填写今天的北京时间、距当前约 2 分钟的开考时间和开考后 1 分钟的结束时间，提前到场 0 分钟，地点自定，培养层次选“硕博均可”，标准学时填 1.5。起止时间须在同一天；临近午夜可在次日演练。

### 2. 学生报名

用隐私窗口打开 [学生目录](http://127.0.0.1:8000/student/)，以 `demo_student` 登录，进入该场。此时处于最后 24 小时且名额空缺，阅读“录用后无法变动”并在开考前确认报名，结果应为录用、场内序号 1。

### 3. 教师确认出勤

等到场次实际结束，教师刷新该场详情，选择“开考后到场”“完成全场”“未事先告知”，提交出勤确认。

### 4. 查看学时统计

学生打开“我的报名”，累计应为 0.75；进入明细可见迟到半额。教师从场次列表进入“本人场次统计”，学生行与硕士小计均应为 0.75 学时、迟到 1 次、缺席 0 次。

## 停止服务

演练结束后按 Ctrl+C 关闭 Django，再在同一窗口停止独立数据库实例。数据目录保留在 `$pgDir`。

```powershell
& "$pgBin\pg_ctl.exe" -D $pgDir -m fast -w stop
Remove-Item Env:PGPASSWORD, Env:DJANGO_SECRET_KEY
```
