# 青汀触读课堂

教师编订触读练习，学员按固定题版领提示并交答。短时断联时，练习台可兑现已装载离线单；教师台在补齐实揭记录后，按正式原执封存收课件。

## 运行

使用 Python 3.11 标准库。在项目根目录运行完整正常回归和演示。

```sh
python3 -B check_project.py
python3 -B -m tests.test_workflow
```

演示在测试临时目录创建两个 SQLite 库，通过本机 HTTP 办理课堂流程，最后打印含实际计算及原件复领结果的 `POINTWISE_SCENARIO`。各节点也可以在项目根目录分别运行。

```sh
python3 -B -m practice.http --db practice.sqlite --desk desk-a --port 8081
python3 -B -m teacher.http --db teacher.sqlite --desk desk-a --practice-port 8081 --port 8080
```

需要从练习台发起双端校对确认时，练习台另加 `--teacher-port 8080`（默认即 8080）。

两端只绑定 `127.0.0.1`，供信任的本机课堂操作者使用。固定单由操作者从教师台交给练习台，学员使用练习台的装载确认和揭示应答。重开时使用相同数据库和练习台编号。样例可用教师台 `/seed` 初始化，也可在服务启动前运行 `python3 -B -m lessons.seed --db teacher.sqlite`。重复初始化保留已有草稿、题版和题次。

## 教师台 JSON HTTP

所有入口使用 POST 和 JSON 对象。样例题版为 `touch-v1`，草稿为 `touch`，选项依次是甲、乙、丙、丁。`ab` 保留甲乙，`abc` 保留甲乙丙，`acd` 保留甲丙丁，`abd` 保留甲乙丁，`ad` 保留甲丁。

| 路径 | 请求字段 | 结果 |
| --- | --- | --- |
| `/seed` | `{}` | 返回新补齐的草稿和题版编号 |
| `/draft/save` | `draft` | 保存草稿对象，字段为 `draft_id,title,answers,correct,hints`，`hints` 以提示号为键，值含 `text,candidates` |
| `/draft/read`、`/proof` | `draft_id` | 读取草稿或生成校样 |
| `/publish` | `draft_id,edition_id` | 按校样发行固定版本。相同内容和版号可复领 |
| `/edition` | `edition_id` | 读取教师使用的固定题版 |
| `/start` | `attempt_id,learner_id,edition_id` | 开题并固定学员和版号 |
| `/history` | `attempt_id` | 读取题次、原题版和正式作答 |
| `/issue` | `attempt_id,offer_id,desk_id,options` | 核对两项提示后签出 `ticket`，`options` 为两个不同的提示号 |
| `/hint` | `attempt_id,request_id,hint_id` | `issued`、`pending` 或 `rejected`，正式首执字段为 `receipt`，教师可读 `branches` 核对本次计算 |
| `/offer` | `attempt_id,offer_id` | 读取该单在教师台的 `pending` 或 `resolved` 状态 |
| `/reconcile` | `attempt_id,offer_id` | 向绑定练习台查询并采纳已经固定的结果 |
| `/return` | `attempt_id,offer_id,request_id` | 向练习台办理交回，返回正式 `outcome` 或 `pending` |
| `/answer` | `attempt_id,answer_id` | 首次正式交答或同参复领 |
| `/seal` | `attempt_id,request_id` | `pending` 或 `sealed`，每题次一份收课件 |
| `/lookup` | `attempt_id,request_id` | 按原号读取在线、依原单查询、归还或收课结果 |

## 练习台 JSON HTTP

| 路径 | 请求字段 | 结果 |
| --- | --- | --- |
| `/load` | `ticket` | 幂等装载，确认只含原题次、原单号和两个提示号 |
| `/reveal` | `attempt_id,offer_id,request_id,hint_id` | 产生或复领所选提示的原实揭和内容 |
| `/result` | `attempt_id,offer_id` | 读取教师核对用的固定结果，尚无结果时为 `pending` |
| `/surrender` | `attempt_id,offer_id` | 已实揭时交还原实揭，否则固定未揭归还 |

开课时可先向 `/seed` 送 `{}`，再用 `attempt_id=t1, learner_id=learner-1, edition_id=touch-v1` 开题。给 `/issue` 送题次 `t1`、单号 `o1`、台号 `desk-a`、两项 `abc,acd`，取应答里的 `ticket` 并装载。尚未查实实揭时申请在线提示 `abd`，两支分别保留甲乙和甲丁，应直接签出。练习台揭示 `acd`，教师用 `/reconcile` 查实。交答后用 `/seal` 收课，用相同题次和收课号查询。这套请求也由演示实际执行。

## 双端校对 HTTP（未交答题次）

学员在离线练习台改了草答、教师台仍持上次核对答案时，教师先为该未交答题次开办双端校对：教师台把**不含判分**的固定题版装载件经 HTTP 转交指定练习台，两端各用原库保存本端可编辑草答与修订；首次确认可从任一端发起，但必须带上核对过的两端修订，确认后才定卷。校对题次仍是原 `attempt_id`，判定始终按开题时绑定的原题版 `edition_id`。

教师台新增路由：

| 路径 | 请求字段 | 结果 |
| --- | --- | --- |
| `/review/open` | `attempt_id,desk_id[,review_id][,teacher_answer]` | 开办会话并自动把装载件 `load`（同件另以 `ticket`、`package` 返回）HTTP 转交练习台；成功 `status=opened,handoff=loaded`；转交结局未明返回 **202** 并带回装载件，可同参重开续办或手工复领 |
| `/review/draft/save` | `attempt_id,answer_id,revision` | 凭教师台本端当前修订存草答；基线不符 409；每次成功修订 +1，答案改回同一个也前进 |
| `/review/status` | `attempt_id` | 只读会话、本端 `teacher_revision/teacher_answer` 与已成立首执；不发起 HTTP、不推进 |
| `/review/confirm`（别名 `/review/finalize` 等） | `attempt_id,request_id,teacher_revision,practice_revision,selected_end` | 核对两端修订 → 练习台条件冻结 → 教师台同事务写入正式答卷并定卷；成功 `{status:'confirmed',receipt}`；结局未明 **202** `{status:'pending',reason}` |
| `/lookup` | `attempt_id,request_id` | 确认号以 `review-confirm` 类型绑定，只读返回首执或 `pending/conflict` 台账 |

练习台新增路由：

| 路径 | 请求字段 | 结果 |
| --- | --- | --- |
| `/review/load` | `load`（或 `package`/`ticket`，也可直接提交装载件本体） | 幂等装载无 `correct` 字段的固定题版；同件复领，异件 409 `review_load_changed`，他台件 409 |
| `/review/draft/save` | `attempt_id,answer_id,revision` | 只写练习台原库，教师台断联也能保存；CAS 不符 409，已定卷 409 `review_drafts_closed` |
| `/review/status` | `attempt_id` | 只读本机装载、`practice_revision/practice_answer` 与冻结状态 |
| `/review/attest` | `attempt_id,request_id,receipt` | 教师台确认编排的对端条件冻结；两端修订与草答不符 409 `review_revision_conflict`；同号同件幂等复领 |
| `/review/confirm` | 同教师台确认字段 | 从练习台发起首次确认：本机登记后经 HTTP 转发教师台定卷；转发结局未明落本机台账并返回 **202**；`/review/lookup` 只读该台账 |

确认首执 `receipt` 写明：`teacher:{revision,answer_id}`、`practice:{revision,answer_id}`（并平铺 `teacher_revision`、`practice_revision`）、`selected_end`（`teacher` 或 `practice`，即采用哪一端的当前草答）、`answer_id`（所选端草答）、`edition_id` 与 `correct`（按题次原题版的 `correct` 判定）。演示序列见 `tests/test_review.py` 的 `r1` 场景。

双端校对规则：

* 开办只接受尚无正式答卷的题次，否则 409 `attempt_already_answered`；`desk_id` 必须与教师台注册的练习台一致，否则 422 `unregistered_desk`。
* 任一确认所凭修订落后于该端当前修订时（含任一端先存新版、哪怕改回同一答案），旧确认一律 409 `review_revision_conflict`，旧确认号在 `/lookup` 留下 conflict 台账；正式答卷保持空白，仍可改稿并凭新修订用新请求号重新核对。
* 确认先成立（教师台提交定卷事务且练习台已凭同对修订冻结）后，两端都不得再接受新稿，存稿返回 409 `review_drafts_closed`；同号同参重投复领同一份首执，异参 409 `confirm_arguments_changed`。
* 失答或重开后同号同参可续办或复领；跨端结局未明用 HTTP 202 表达，`/lookup`、`/review/status`、`/review/lookup` 均为只读查询，不推进状态。
* 存在 `open` 校对会话时，原 `/answer` 一律 409 `review_requires_confirmation`，不得抢先交卷；定卷后 `/history` 照常读取答卷，原 `/seal` 仍按在线申请号、离线原单号的原提示规则核齐，通过后在 `summary.confirmation`（同时附 `summary.review`、`summary.confirm_receipt`）挂载确认首执；校对未定时 `/seal` 返回 409 `review_not_finalized`。
* 没有校对会话的普通题次、以及此前封存的旧收课件，接口与文档形状保持不变。

## 状态与错误

* 校样拒绝未知、空或遗漏正确答案的候选，重复编号只计一次。候选始终按固定题版顺序给出。已正式揭示的提示共同约束后续签发。未结离线单的每项实揭选择独立检查，各支都至少保留两个候选时签出，部分满足时待核，均不满足时拒绝。无未结单时检查正式提示与当前申请。
* 每题次同时最多一张未结单。单据提交后才可交付，未装载的离线单可先复领并装载，再办理实揭或归还。离线单实揭与未揭归还互斥，归还后重装载仍不能首次揭示。教师台收到匹配的正式结果才结清，普通未揭观测或断联保持待核。
* 原号在题次内按业务类型绑定。待核的在线申请同参重投会重新核对，已签或已拒的原申请保留原结果；业务条件变化后可另号申请。首次交答后停止新提示签发，已有正式首执仍可复领，待核在线申请终止，离线单仍须结清。收课只列正式在线和实揭原件，在线按申请号、离线按原单号分别排序。
* 业务办理状态使用 HTTP 200。字段、题库内容或选择不合法为 422，记录未知为 404，原号异参、已有另一张在办单或操作违反固定结果为 409。查单可读原件或待核状态。错误应答含 `status` 和 `error`。
* 双端校对的跨端交接结局未明（断联、应答丢失、进程重开）时返回 HTTP 202 与 `status=pending` 台账文档；它不是失败终态，同号同参重试续办或复领，只读查询不触发交接。校对相关 409 错误码包括 `review_revision_conflict`（旧修订确认 / 过期存稿）、`review_drafts_closed`（定卷后存稿）、`review_requires_confirmation`（未定卷用原 `/answer`）、`review_not_finalized`（未定卷收课）、`review_already_confirmed`、`confirm_arguments_changed`、`review_load_changed`、`review_load_for_another_desk`；422 包括 `both_end_revisions_required`、`missing_selected_end`、`invalid_selected_end`、`revision_required` 等。
