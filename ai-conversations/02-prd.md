# 编写监考系统 PRD

> 请启动 `bmad-prd` 工作流，读取我已确认的产品简报 `_bmad-output/planning-artifacts/briefs/brief-proctoring-system-2026-12-11/brief.md`，用简体中文编写本项目的 PRD。 &#x20;
>
> 请保留简报中已确认的规则，尤其是通过培训考试自动取得资格、每场一个学生名额、按报名顺序自动录用、候补递补、开考前 24 小时锁定名单、空缺场次可继续报名至开考时刻，以及实际监考时长和认定学时分别记录。 &#x20;
>
> 请给功能需求编号，写明范围外事项，至少设计两条可测试的非功能需求：① 并发报名不会超额录用；② 教师只能查看自己发布场次的记录，学生只能查看本人的记录。请先列出会影响验收、但简报尚未明确的规则，逐项向我确认。

<details><summary>2 previous messages</summary>

> 我会按 `bmad-prd` 工作流读取已确认的简报，先列出会改变验收结果的待定规则，再逐项与你确认。
>
> <details><summary>Created a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+21 -0)
>
> </details>
</details>

Song，已启动 `bmad-prd` 并读取[已确认的产品简报](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/briefs/brief-proctoring-system-2026-12-11/brief.md>)。你强调的资格取得、单场名额、顺序录用与递补、24 小时锁定、空缺报名截止时刻，以及两类时长分别记录，均作为定稿依据。两条可测试的非功能需求已写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)。以下事项逐项确认后，再补齐带编号的功能需求和范围外事项。

| 序号 | 待确认规则 | 会改变验收结果的情形 |
|---|---|---|
| 1 | 培训考试如何判定通过，未通过能否补考 | 学生何时自动取得资格，首次未通过后能否再次取得资格 |
| 2 | 同时报名的先后与重复提交 | 两人争最后一个名额时谁被录用，同一学生重复点击是否占用候补位置 |
| 3 | 场次时间冲突与跨队列递补 | 首尾相接或提前到场时间重叠是否算冲突，一名学生同时在两个重叠场次候补时如何递补 |
| 4 | 满额场次锁定后的候补状态 | 到达开考前 24 小时，已有候补如何显示，满额场次是否继续接受候补 |
| 5 | 首次缺席后“下一场”的认定 | 教师未按场次先后确认出勤，或学生在下一场迟到时，哪一场认定为零学时 |
| 6 | 第二次缺席时已有报名如何处理 | 取消后续报名资格时，学生此前已录用或仍在候补的未来场次如何处理 |
| 7 | 实际时长和认定学时的计量 | 提前离场如何记时，迟到减半按什么基数计算，结果保留到什么精度 |
| 8 | 出勤确认后的更正 | 教师误记缺席后能否更正，相关学时、缺席次数及报名资格是否随之重算 |
| 9 | 已发布场次的改期与取消 | 是否纳入本期范围，若纳入，已有录用、候补及锁定时间如何处理 |

**先确认第 1 项：系统依据什么结果自动授予监考资格？** 如果由本系统按分数判定，请给出及格线，并说明恰好达到该分数是否通过；如果已有培训考试直接给出“通过／未通过”，请说明以该结果为准。未通过的学生能否补考，是否有次数限制？

> 按分数判定，及格线90分，未通过学生可补考，无次数限制

<details><summary>2 previous messages</summary>

> 我会把“90 分及以上通过、未通过可不限次数补考”写入 PRD，并补上及格线的验收用例。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已将第 1 项写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-001**。首次考试和补考均以 90 分为及格线，恰好 90 分即自动取得跨学期监考资格。低于 90 分可继续补考，次数不限。

**第 2 项：同时报名和重复提交，是否按以下规则处理？**

- **同时报名**：以系统接收有效报名的先后为准。即使两笔报名显示同一时间，系统也为每笔有效报名分配唯一顺序。场次尚有空缺时，排在前面的学生自动录用，后一名进入候补。
- **重复提交**：同一学生在同一场次已有有效报名时，再次提交只返回原有状态，保留首次报名顺序。已录用者仍为录用，候补者保留原位。

> 是

<details><summary>2 previous messages</summary>

> 我会把已确认的报名排序和重复提交规则写入草稿，再继续确认场次冲突的判定边界。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

第 2 项已写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)。**FR-002** 规定按系统接收有效报名的唯一顺序录用和候补，**FR-003** 规定重复提交保留原状态和顺序。

**第 3 项先确认时间边界：判定两场监考是否冲突时，是否把要求提前到场的时间算入？**

例如，学生已录用的 A 场在 10:00 结束，想报名的 B 场在 10:00 开考，要求 09:45 到场。请选择一种口径：

- **A．按考试时间判定。** 两场首尾相接，允许报名 B 场。
- **B．按要求在场的时间判定。** 09:45 至 10:00 重叠，禁止报名或候补 B 场。若 B 场要求 10:00 到场，则允许报名。

> B

<details><summary>2 previous messages</summary>

> 我会把“按要求在场的时间判定冲突”写入 PRD，并保留提前到场时间重叠和两场恰好衔接的验收示例。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已将选项 B 写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-004**。冲突从要求到场时刻算起，包含提前到场时间；前一场结束时刻恰好等于后一场要求到场时刻时，允许报名。

**第 3 项还需确认跨场候补规则。** 假设甲、乙两场的在场时间重叠，距开考均超过 24 小时。学生正在候补甲场，尚未录用，又申请候补乙场。你希望系统怎样处理？

- **A．允许同时候补。** 一旦学生在其中一场递补录用，系统自动撤销其在另一场的候补，其余学生保持原有顺序。即使两场同时出现空缺，该生也只能被一场录用。
- **B．只能候补一场。** 学生保留甲场候补时，系统拒绝其候补乙场。学生可先退出甲场，再按新的报名顺序申请乙场。

> A

<details><summary>2 previous messages</summary>

> 我会把允许跨场候补、录用后自动撤销冲突候补的规则写入草稿。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+2 -0)
>
> </details>
</details>

已将 A 写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-005**。学生可以同时候补时间冲突的场次。一场递补录用后，系统自动撤销该生在其他冲突场次的候补，其他学生的相对顺序保持不变。即使两场同时出现空缺，该生也最多被一场录用。

**第 4 项：已满额的场次，在距开考恰好 24 小时锁定名单时，如何处理候补？**

建议从锁定时刻起停止接受新候补，将已有候补标记为“候补结束（名单已锁定）”，学生仍可查看本人的报名结果。锁定时仍有空缺的场次，继续按简报规则接受报名，直至名额录满或到达开考时刻。

是否确认这一处理方式？

> 确认

<details><summary>2 previous messages</summary>

> 我会把满额场次锁定后的候补状态写入草稿，然后确认首次缺席后“下一场”的认定口径。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+2 -0)
>
> </details>
</details>

已将第 4 项写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-006**。距开考恰好 24 小时时，满额场次关闭候补，已有候补者可查看本人的“候补结束（名单已锁定）”结果。空缺场次继续接受报名，录满或开考即关闭。

**第 5 项：首次缺席后的“下一场”，是否按学生承担监考的场次开考时间认定？**

例如，学生周一首次缺席，周三合规退出一场，周五实际到场但迟到。即使周五的教师先确认出勤，周一的教师随后才登记缺席，建议仍将**周五认定为“下一场”**。周三合规退出不计入；周五保留迟到状态和实际监考时长，认定学时计 0。若周五已按迟到记了半学时，系统在周一缺席登记后将周五的认定学时更新为 0。

是否确认这一口径？

> 是

<details><summary>2 previous messages</summary>

> 我会记录按开考时间认定“下一场”的规则，以及教师补登记缺席时对认定学时的更正。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已将第 5 项写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-007**。首次缺席后的“下一场”按开考时间认定，跳过合规退出的场次。教师补登记缺席时，系统将下一场的认定学时更新为 0，并保留真实出勤状态和实际监考时长。

**第 6 项：教师确认学生累计第二次缺席时，如何处理该生已有的未来报名？** 简报已明确，第二次缺席跨学期累计，此后禁止新报名。建议按名单是否已锁定处理：

- **仍在候补**：撤销该生的候补，其他学生保持原有顺序。
- **已录用，距开考超过 24 小时**：撤销录用，按顺序递补首位合格候补；没有合格候补时，重新开放该名额。
- **已录用，距开考不超过 24 小时且尚未开考**：保留已锁定的录用，该生仍须履约，教师照常记录出勤。

是否确认这三种处理方式？

> 是

<details><summary>2 previous messages</summary>

> 我会把第二次缺席后对候补、未锁定录用和已锁定录用的处理分别写入草稿。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+6 -0)
>
> </details>
</details>

已将第 6 项写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-008**。教师确认学生累计第二次缺席后，系统禁止该生新报名并撤销其候补。未锁定的录用名额按序递补，无合格候补时重新开放；已锁定的录用保留，学生仍须履约。

**第 7 项先确认提前离场如何计量。** 例如，一场考试为 09:00–11:00，学生按时到场，从 09:00 开始监考，10:30 提前离场。实际监考时长记为 **90 分钟**。这场的**认定学时**应按什么规则计算？

> 与迟到规则相同

<details><summary>2 previous messages</summary>

> 我会把提前离场按迟到规则认定，并核对简报中“减半”的计算口径。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-009**。提前离场与迟到一样，按**该场标准学时的一半**认定，实际监考时长单独记录。例如，标准学时为 2，学生实际监考 90 分钟后提前离场，则记录 90 分钟、认定 1 学时。若该场属于首次缺席后的下一场，认定学时仍为 0。

**同一场既迟到又提前离场时，是否只减半一次？** 例如，标准学时为 2，学生 09:10 到场、10:30 提前离场，两种情况都如实记录，实际监考 80 分钟，认定仍为 1 学时。

> 按未到处理

<details><summary>2 previous messages</summary>

> 我会把“同场既迟到又提前离场”写成单独的缺席判定，并保留实际监考时长。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-010**。同一场既迟到又提前离场，按未到处理，计一次缺席，认定 **0 学时**，并适用累计缺席规则。实际监考时长仍如实记录。上例中，09:10 到场、10:30 离场，实际监考 **80 分钟**。

**第 7 项还需确认计量精度。** 建议实际监考时长按整分钟记录，场次标准学时最多保留一位小数，减半后的认定学时精确保留至两位小数。例如，标准学时为 1.5，仅迟到或仅提前离场时认定为 0.75 学时。是否采用这个口径？

> 实际监考时长以老师发布的监考信息为准，一般两小时认定为三学时

我理解老师发布场次时会分别填写**监考起止时间**和**标准学时**。例如，09:00–11:00 的场次通常设为 3 学时，具体学时以该场发布值为准。学生全程监考，记录 2 小时、认定 3 学时；仅迟到或仅提前离场，认定 1.5 学时；两者同时发生，按未到处理，认定 0 学时。

**还需确认部分出勤时，“实际监考时长”记多少。** 例如上述场次，学生 09:00 到场、10:30 提前离场，认定学时为 1.5。此时实际监考时长采用哪种口径？

- **A．记 2 小时**，取老师发布的场次时长。
- **B．记 1.5 小时**，以老师发布的起止时间为基准，扣除未在场的 30 分钟。

> A.记2小时（3学时），但是由于迟到/早退，时长减半（1.5学时）

<details><summary>2 previous messages</summary>

> 我会按这个例子修正草稿中的两处时长示例，区分老师发布的场次时长和出勤后认定的学时。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+3 -3)
>
> </details>
</details>

已修正 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)。以老师发布的 **2 小时、3 学时**场次为例，学生仅迟到或仅早退时，**实际监考时长记 2 小时，认定学时记 1.5 学时**。其他场次按各自发布的标准学时减半。

**下一项确认缺席时的时长记录。** 对于同一场次，全程未到和“既迟到又早退、按未到处理”均已确定认定为 **0 学时**。这两种情况下，学生的**实际监考时长**是否也都记 **0 小时**？

> 是

<details><summary>2 previous messages</summary>

> 我会把两种缺席情形都记为 0 小时、0 学时，并继续确认教师更正出勤后的处理规则。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+2 -2)
>
> </details>
</details>

已更新 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-010**。全程未到，或同场既迟到又早退，均记 **实际监考时长 0 小时、认定学时 0、缺席 1 次**。后一种情况保留迟到和早退的事实，便于师生核对。

**第 8 项：教师确认出勤后发现误记，是否允许发布该场次的教师更正，并由系统重新计算受影响的记录？**

例如，教师把学生误记为首次缺席，导致下一场正常完成后也记了 0 学时。建议允许该教师更正自己场次的出勤；系统随后按开考顺序重算缺席次数、受影响场次的认定学时及报名资格。在这个例子中，下一场恢复标准学时，其发布教师原先确认的出勤事实保持不变。是否确认？

> 是

<details><summary>2 previous messages</summary>

> 我会把出勤更正权限和重算范围写入草稿，再确认更正前已发生的递补如何处理。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -0)
>
> </details>
</details>

已将出勤更正规则写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-011**。只有发布教师可以更正该场出勤。系统据此按开考顺序重算缺席次数、受影响场次的认定学时和报名资格。

**第 8 项还有一个会影响其他学生的情形。** 例如，甲被误记为第二次缺席，系统撤销了甲在未来场次的录用，乙已按候补顺序递补。教师纠错后，建议**恢复甲的报名资格，保留乙的录用**。甲此前被撤销的录用和候补均不自动恢复；对于仍开放报名的场次，甲可重新报名，按新报名时间排序。

是否确认这一处理方式？

> 是

<details><summary>2 previous messages</summary>

> 我会把纠错后恢复报名资格、保留已完成递补的规则写入草稿，再确认场次改期和取消是否属于本期范围。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+2 -0)
>
> </details>
</details>

已将纠错后的报名处理写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-012**。学生恢复资格后可重新报名，按新的报名时间排序。已完成的递补继续有效，此前撤销的录用和候补均不自动恢复。

**第 9 项：教师发布场次后，本期是否支持改期或取消整场考试？**

- **A．两项均列为范围外。** 场次发布时确定考试时间，本期只处理学生报名、退出、递补和出勤。
- **B．仅支持取消整场。** 如需改期，教师取消原场次后另行发布。
- **C．同时支持改期和取消。** 需进一步确认原录用、候补顺序及 24 小时锁定时间如何处理。

> B

<details><summary>2 previous messages</summary>

> 我会把整场取消纳入本期，将改期写为“取消原场后另行发布”，再确认取消操作与名单锁定的时间边界。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+6 -0)
>
> </details>
</details>

已将 B 写入 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>) 的 **FR-013**。本期支持发布教师取消整场考试。直接修改已发布场次的考试时间列为范围外；如需改期，教师须取消原场次后另行发布。

**取消整场的截止时刻，是否定为开考时刻？** 建议只要尚未开考，发布教师就可以取消整场，包括名单已锁定的最后 24 小时；从开考时刻起关闭取消入口。例如，周五 09:00 开考的场次，周五 08:59 仍可取消，09:00 起不能取消。

> 可以

<details><summary>2 previous messages</summary>

> 我会把开考时刻写为整场取消的截止点，并明确最后 24 小时的名单锁定仍允许发布教师取消整场。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+3 -1)
>
> </details>
</details>

已更新 **FR-013**。发布教师在开考前可以取消整场，包括名单已锁定的最后 24 小时；从开考时刻起，系统拒绝取消。 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)

**整场取消后，是否按以下规则处理？**

- 原场次显示“已取消”，立即关闭报名和递补，解除该场对学生的时间占用。教师和学生仍可在各自权限内查看原报名记录及取消结果。
- 该场不计入学生的监考时长、认定学时或缺席次数。若某学生因上次缺席而须在“下一场”计 0 学时，则跳过已取消场次，顺延至其下一场实际承担的监考。
- 教师另行发布新场次后，学生重新报名，按新场次的报名顺序录用和候补。

> 是

<details><summary>2 previous messages</summary>

> 我会将整场取消后的记录和递补规则写入 PRD，并对照简报核查完整性。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+18 -0)
>
> </details>
</details>

已将取消后的处理写入 **FR-014**：原场次保留可查，关闭报名和递补，释放学生的时间占用；该场不计时长、学时或缺席，也不占用首次缺席后的“下一场”。另行发布的场次按新报名顺序录用。草稿现已包含 **18 条编号功能需求**、范围外事项，以及并发报名和记录访问权限两条可测试的非功能需求。[查看 PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)

定稿前，第 7 项还有一处精度待确认。此前已确定 **2 小时、3 学时的场次，仅迟到或仅早退时记 2 小时、认定 1.5 学时**。如果教师发布的标准学时本身带小数，是否允许**标准学时最多一位小数，减半后精确保留至两位小数**？例如，标准学时为 1.5 时，认定 0.75 学时，累计也按 0.75 计算。

> 不需要记录实际时长，只记录认定的时长即可；学时最多精确至**两位小数**

<details><summary>2 previous messages</summary>

> 我会按你最新的口径修订 PRD，保留发布场次所需的起止时间，移除个人实际监考时长的记录和统计，并同步更新验收用例。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+13 -13)
>
> </details>
</details>

已更新 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)。学生逐场只记录**认定学时**，个人实际监考时长的记录、展示和统计已列为范围外。教师发布的场次起止时间仍用于排期和出勤判定。例如，09:00–11:00 的场次标准为 3 学时，仅迟到或仅早退时认定 **1.5 学时**。

**还需确认舍入规则。** 标准学时和认定学时均最多保留两位小数。若某场标准为 2.25 学时，减半得 1.125，是否按**逐场四舍五入**记为 **1.13 学时**，并以 1.13 计入累计值？

> 学时最小单位为0.5，不应出现0.25学时

<details><summary>2 previous messages</summary>

> 我会把学时规则改为以 0.5 学时为最小单位，并检查减半计算对验收用例的影响。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+1 -1)
>
> </details>
</details>

已更新 [PRD 草稿](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)：学时以 **0.5** 为最小单位。例如，标准 3 学时的场次，仅迟到或仅早退时认定 **1.5 学时**。

**还需确认标准学时本身带 0.5 时如何减半。** 例如，1.5 学时减半得 0.75，无法直接记入。请选择一种验收口径：

- **A．发布时只允许整数标准学时。** 所有场次都能精确减半，认定结果自然符合 0.5 的步长。
- **B．允许发布 1.5 学时，减半后向下取到 0.5 的整数倍。** 该例认定 **0.5 学时**。
- **C．允许发布 1.5 学时，减半后向上取到 0.5 的整数倍。** 该例认定 **1 学时**。

> 教师登记学时最小单位为0.5，可减半为0.25

<details><summary>2 previous messages</summary>

> 我会分别写明教师登记标准学时和系统认定学时的最小单位，并用 0.5 和 1.5 学时两个例子核对减半与累计结果。
>
> <details><summary>Edited a file</summary>
>
> - Wrote `./_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md` (+4 -2)
>
> </details>
</details>

[《高校监考资格认证与场次申请系统 PRD》已用简体中文定稿。](</D:/1ALZM/proctoring-system/_bmad-output/planning-artifacts/prds/prd-proctoring-system-2026-12-11/prd.md>)

教师登记的**标准学时以 0.5 为最小单位**，系统减半后的**认定学时可精确到 0.25**。例如，两场标准学时分别为 0.5 和 1.5，学生均仅迟到且未触发零学时规则，则分别认定 0.25 和 0.75 学时，累计 1 学时。个人只记录认定学时，实际监考时长的记录与统计已列为范围外。

PRD 包含 **18 条编号功能需求**，覆盖资格取得、录用与候补、24 小时锁定、空缺报名截止、出勤与学时认定。两条非功能需求分别给出了并发报名不超额录用，以及教师和学生记录访问权限的验收用例。
