# SMK 关键字用例

统一使用 [tec 管理端](https://tec.vlanddigital.com/model-hub-admin)，API 根地址为 `https://tec.vlanddigital.com/model-hub-api`。运营账号取自 vland 配置。config.yaml 的 accounts_file 指向本地 accounts.local.yaml，按 company_admin、government_admin 等角色保存 username 和登录密文 password。该文件不提交 Git。企业管理员可通过 VLAND_COMPANY_USERNAME 和 VLAND_COMPANY_PASSWORD 覆盖。设置 SMK_ONLINE=1 后执行 `python -m pytest tests/test_online_business.py -q` 可验证登录和只读查询。

每份 YAML 对应一个原始场景。description 保留人工验收条件，接口只验证实际列出的关键字。设置 `SMK_ONLINE=1` 后，标记 `online_readonly` 的用例直接查询 TEC，不依赖 SMK_DATA。其余场景需要单独准备参数或人工执行。跳过不代表通过。

从 [参数模板](inputs.example.txt) 复制要运行的编号和所需的 accounts 角色到仓库外的本地 YAML。不要把真实密码、令牌提交到 Git。密码按 login.yaml 使用测试环境接受的密文，验证码按环境填写。示例中的状态码和错误码需按环境确认。

```yaml
accounts:
  company_admin: {username: "<填写>", password: "<填写>", code: ""}
  company_employee: {username: "<填写>", password: "<填写>", code: ""}
SMK-11-03:
  step2: {status: 200, error_code: 403}
```

```powershell
$env:SMK_DATA = "D:\smk-data.yaml"
python -m pytest tests/test_smk.py -k smk_11_03 -q
```

仅使用隔离测试环境。step 下的 token 是原始令牌，body 和 query 按 Swagger 类型填写，path 和 expected 是 JSONPath 和期望值，forbidden 是不能出现的数据标识。旧用例仍需自行提供关联编号和恢复参数。现有日志可能记录令牌。

## 公共业务关键字

setup 和 steps 按顺序运行。任一阶段失败后仍会依次尝试 teardown 中的清理步骤。原有仅含 steps 的写法继续有效。

| 关键字 | 参数与结果 |
|---|---|
| login_as | role 取 accounts 中的角色名，写入 token 和角色专属令牌。企业角色同时更新 company_token |
| ensure_company | 按 name 精确查询已有企业，写入 company_id |
| ensure_department | name、可选 parent_id，写入 department_id。显式 create: true 才会创建 |
| ensure_employee | 按 email 查普通员工，可指定 department_id。只有提供 create_body 时才会创建。输出 employee_id 和 employee_user_id |
| save_employee_status / set_employee_status / restore_employee_status | 用 employee_id 保存快照，设置 status 为 DISABLED 或 NORMAL，最后恢复原值 |
| verify_employee_login_success / verify_employee_login_rejected | 默认登录 company_employee，拒绝场景需 status 和 error_code |
| ensure_balance / assert_balance_unchanged | 检查 minimum 并保存 points_balance，后续可核对余额。不会自动调账 |
| ensure_model_access | 按 model_code 检查对话模型权限并保存 model_id，不变更授权 |
| ensure_api_key | 按 user_id 和 name 查可用密钥，输出 api_key_id。创建需 create: true 及 model_ids |
| cleanup_created_resources | 放入 teardown，逆序删除本用例新建的密钥和部门。已有资源保留 |
| upload_file | path 指定本地文件，result_field 默认 url，variable 默认 uploaded_url |
| create_pending_application | body 提供入驻资料和验证码，保存 application_id |
| create_pending_recharge / assert_pending_recharge | 用 amount 和 voucher 提交申请，按返回的 recharge_id 核对两端记录 |

已接入三个场景。SMK-11-03 需要同企业管理员和普通员工，会实际停用并恢复员工。SMK-09-01 使用这两个角色和已授权模型，可能消耗积分。SMK-16-01 使用 company_admin 和 ops_admin，会留下待核对充值单。新建员工、上传文件和入驻申请不会自动删除。Swagger 未明确说明部分整型返回值的含义，当前按新增记录 ID 处理，需在测试环境确认。

| 编号 | 场景 | 类型 |
|---|---|---|
| [SMK-01-01](authentication/smk_01_01_enterprise_login.yaml) | 企业端_统一登录与刷新 | 接口步骤 |
| [SMK-01-02](authentication/smk_01_02_operations_login.yaml) | 运营端_统一登录与刷新 | 接口步骤 |
| [SMK-01-03](authentication/smk_01_03_government_login.yaml) | 政府端_统一登录与刷新 | 接口步骤 |
| [SMK-02-01](authentication/smk_02_01_wrong_password.yaml) | 多端场景_错误密码登录拦截 | 接口步骤 |
| [SMK-02-02](authentication/smk_02_02_frozen_account.yaml) | 多端场景_停用或冻结账号登录拦截 | 接口步骤 |
| [SMK-02-03](authentication/smk_02_03_verification_code.yaml) | 多端场景_忘记密码仅获取验证码 | 接口步骤 |
| [SMK-02-04](authentication/smk_02_04_password_reset.yaml) | 多端场景_忘记密码重置与旧会话失效 | 接口步骤 |
| [SMK-03-01](onboarding/smk_03_01_submit_application.yaml) | 多端场景_企业自主申请与运营待审 | 接口步骤 |
| [SMK-03-02](onboarding/smk_03_02_required_fields.yaml) | 企业端_入驻必填项拦截 | 接口步骤 |
| [SMK-03-03](onboarding/smk_03_03_agreement.yaml) | 企业端_入驻协议未勾选拦截 | 人工核验 |
| [SMK-04-01](onboarding/smk_04_01_pending_application.yaml) | 企业端_查询审核中申请 | 接口步骤 |
| [SMK-04-02](onboarding/smk_04_02_resubmit.yaml) | 企业端_驳回申请重新提交 | 接口步骤 |
| [SMK-04-03](onboarding/smk_04_03_unknown_application.yaml) | 企业端_查询不存在的申请 | 接口步骤 |
| [SMK-05-01](onboarding/smk_05_01_approve_and_login.yaml) | 多端场景_入驻审核通过与管理员首次登录 | 接口步骤 |
| [SMK-06-01](generation/smk_06_01_workspace.yaml) | 企业端_工作台能力入口 | 接口步骤 |
| [SMK-07-01](generation/smk_07_01_image_download.yaml) | 企业端_图片生成与下载 | 接口步骤 |
| [SMK-07-02](generation/smk_07_02_image_charge.yaml) | 多端场景_图片生成计费核对 | 接口步骤 |
| [SMK-08-01](generation/smk_08_01_video_download.yaml) | 企业端_视频生成与下载 | 接口步骤 |
| [SMK-08-02](generation/smk_08_02_video_charge.yaml) | 多端场景_视频生成计费核对 | 接口步骤 |
| [SMK-09-01](generation/smk_09_01_chat_history.yaml) | 企业端_文本对话与历史会话 | 接口步骤 |
| [SMK-10-01](generation/smk_10_01_insufficient_balance.yaml) | 企业端_余额不足拦截 | 接口步骤 |
| [SMK-10-02](generation/smk_10_02_double_click.yaml) | 企业端_生成按钮防重复提交 | 人工核验 |
| [SMK-10-03](works/smk_10_03_image_collection.yaml) | 企业端_图片加入我的作品及移除 | 人工核验 |
| [SMK-10-04](works/smk_10_04_video_collection.yaml) | 企业端_视频加入我的作品及移除 | 人工核验 |
| [SMK-11-01](organization/smk_11_01_add_employee.yaml) | 企业端_新增员工与首次登录 | 接口步骤 |
| [SMK-11-02](organization/smk_11_02_reset_password.yaml) | 企业端_员工重置密码 | 接口步骤 |
| [SMK-11-03](organization/smk_11_03_toggle_employee.yaml) | 企业端_员工停用及启用 | 接口步骤 |
| [SMK-12-01](organization/smk_12_01_edit_department.yaml) | 企业端_新建与编辑部门 | 接口步骤 |
| [SMK-12-02](organization/smk_12_02_department_models.yaml) | 企业端_部门模型授权撤销与恢复 | 接口步骤 |
| [SMK-13-01](quotas/smk_13_01_employee_limit.yaml) | 企业端_个人月额度拦截与解除 | 接口步骤 |
| [SMK-13-02](quotas/smk_13_02_department_limit.yaml) | 企业端_部门月额度拦截与解除 | 接口步骤 |
| [SMK-14-01](api_keys/smk_14_01_issue_keys.yaml) | 企业端_批量开通API Key与员工查看 | 接口步骤 |
| [SMK-14-02](api_keys/smk_14_02_reset_key.yaml) | 企业端_API Key重置与本人状态同步 | 接口步骤 |
| [SMK-14-03](api_keys/smk_14_03_disable_key.yaml) | 企业端_API Key停用与本人状态同步 | 接口步骤 |
| [SMK-15-01](gateway/smk_15_01_shared_credits.yaml) | 企业端_网关调用与共享积分扣费 | 人工核验 |
| [SMK-15-02](gateway/smk_15_02_unauthorized_model.yaml) | 企业端_未授权模型调用拦截 | 人工核验 |
| [SMK-15-03](gateway/smk_15_03_disabled_key.yaml) | 企业端_已停用Key调用拦截 | 人工核验 |
| [SMK-16-01](recharge/smk_16_01_request_recharge.yaml) | 多端场景_企业充值申请与待核对状态 | 接口步骤 |
| [SMK-17-01](recharge/smk_17_01_duplicate_credit.yaml) | 多端场景_充值到账和重复入账拦截 | 接口步骤 |
| [SMK-18-01](recharge/smk_18_01_rejection_reason.yaml) | 运营端_充值驳回原因必填 | 接口步骤 |
| [SMK-18-02](recharge/smk_18_02_resubmit_receipt.yaml) | 多端场景_充值驳回后原单重提 | 接口步骤 |
| [SMK-19-01](finance/smk_19_01_adjust_credits.yaml) | 多端场景_积分调增与恢复 | 接口步骤 |
| [SMK-19-02](finance/smk_19_02_call_logs.yaml) | 运营端_调用流水页面巡检 | 接口步骤 |
| [SMK-19-03](finance/smk_19_03_reconciliation.yaml) | 运营端_对账管理页面巡检 | 接口步骤 |
| [SMK-19-04](finance/smk_19_04_gross_profit.yaml) | 运营端_毛利分析页面巡检 | 接口步骤 |
| [SMK-19-05](finance/smk_19_05_expense_center.yaml) | 企业端_费用中心页面巡检 | 接口步骤 |
| [SMK-19-06](finance/smk_19_06_usage.yaml) | 企业端_用量分析页面巡检 | 接口步骤 |
| [SMK-20-01](accounts/smk_20_01_create_agency.yaml) | 运营端_机关建档与账号开通 | 接口步骤 |
| [SMK-20-02](accounts/smk_20_02_duplicate_company.yaml) | 运营端_企业创建与信用代码判重 | 接口步骤 |
| [SMK-20-03](accounts/smk_20_03_toggle_company.yaml) | 多端场景_企业停用与恢复 | 接口步骤 |
| [SMK-21-01](models/smk_21_01_model_filter.yaml) | 运营端_模型管理列表筛选与分页 | 接口步骤 |
| [SMK-21-02](models/smk_21_02_model_status.yaml) | 多端场景_模型管理下架与恢复 | 接口步骤 |
| [SMK-21-03](models/smk_21_03_model_allowlist.yaml) | 多端场景_模型管理企业白名单 | 接口步骤 |
| [SMK-21-04](models/smk_21_04_model_price.yaml) | 运营端_模型管理调价留痕 | 接口步骤 |
| [SMK-21-05](models/smk_21_05_api_model_filter.yaml) | 运营端_API模型管理列表筛选与分页 | 接口步骤 |
| [SMK-21-06](models/smk_21_06_api_model_status.yaml) | 多端场景_API模型管理下架与恢复 | 接口步骤 |
| [SMK-21-07](models/smk_21_07_api_model_allowlist.yaml) | 多端场景_API模型管理企业白名单 | 接口步骤 |
| [SMK-21-08](models/smk_21_08_api_model_price.yaml) | 运营端_API模型管理调价留痕 | 接口步骤 |
| [SMK-22-01](rate_limits/smk_22_01_save_rules.yaml) | 运营端_限流规则保存 | 接口步骤 |
| [SMK-22-02](rate_limits/smk_22_02_throttling.yaml) | 多端场景_超限返回429且不预扣 | 人工核验 |
| [SMK-23-03](operations/smk_23_03_audit_log.yaml) | 运营端_操作记录审计核对 | 人工核验 |
| [SMK-23-04](operations/smk_23_04_mail_log.yaml) | 运营端_邮件记录审计核对 | 接口步骤 |
| [SMK-24-01](government/smk_24_01_dashboard_range.yaml) | 政府端_大盘时间范围切换 | 接口步骤 |
| [SMK-24-02](government/smk_24_02_dashboard_metrics.yaml) | 政府端_大盘趋势指标切换 | 接口步骤 |
| [SMK-25-01](government/smk_25_01_company_details.yaml) | 政府端_企业信息只读详情 | 接口步骤 |
| [SMK-25-02](government/smk_25_02_company_export.yaml) | 政府端_导出企业名录 | 接口步骤 |
| [SMK-25-03](government/smk_25_03_add_member.yaml) | 政府端_新增机关成员 | 接口步骤 |
| [SMK-25-04](government/smk_25_04_model_usage.yaml) | 政府端_模型用量统计汇总核对 | 接口步骤 |
| [SMK-25-05](government/smk_25_05_expenses.yaml) | 政府端_费用概览汇总核对 | 接口步骤 |
| [SMK-25-06](government/smk_25_06_protect_status.yaml) | 政府端_唯一机关管理员停用保护 | 接口步骤 |
| [SMK-25-07](government/smk_25_07_protect_role.yaml) | 政府端_唯一机关管理员降权保护 | 人工核验 |
| [SMK-25-08](government/smk_25_08_protect_delete.yaml) | 政府端_唯一机关管理员删除保护 | 接口步骤 |
| [SMK-26-01](sessions/smk_26_01_anonymous.yaml) | 多端场景_未登录接口拦截 | 接口步骤 |
| [SMK-26-02](sessions/smk_26_02_enterprise_page.yaml) | 企业端_未登录内页拦截 | 人工核验 |
| [SMK-26-03](sessions/smk_26_03_enterprise_logout.yaml) | 企业端_退出后旧会话失效 | 接口步骤 |
| [SMK-26-04](sessions/smk_26_04_operations_page.yaml) | 运营端_未登录内页拦截 | 人工核验 |
| [SMK-26-05](sessions/smk_26_05_operations_logout.yaml) | 运营端_退出后旧会话失效 | 接口步骤 |
| [SMK-26-06](sessions/smk_26_06_government_page.yaml) | 政府端_未登录内页拦截 | 人工核验 |
| [SMK-26-07](sessions/smk_26_07_government_logout.yaml) | 政府端_退出后旧会话失效 | 接口步骤 |
| [SMK-27-01](permissions/smk_27_01_enterprise_operator.yaml) | 多端场景_企业管理员访问运营账号管理权限校验 | 接口步骤 |
| [SMK-27-02](permissions/smk_27_02_government_operator.yaml) | 多端场景_政府账号访问运营账号管理权限校验 | 接口步骤 |
| [SMK-27-03](permissions/smk_27_03_employee_members.yaml) | 企业端_普通员工访问成员管理权限校验 | 接口步骤 |
| [SMK-27-04](permissions/smk_27_04_employee_expenses.yaml) | 企业端_普通员工访问费用中心权限校验 | 接口步骤 |
| [SMK-27-05](permissions/smk_27_05_employee_keys.yaml) | 企业端_普通员工访问API管理权限校验 | 接口步骤 |
| [SMK-27-06](permissions/smk_27_06_member_accounts.yaml) | 政府端_政府非管理员访问账号管理权限校验 | 接口步骤 |
| [SMK-28-01](isolation/smk_28_01_agency_companies.yaml) | 政府端_跨机关企业隔离 | 接口步骤 |
| [SMK-28-02](isolation/smk_28_02_page_health.yaml) | 多端场景_三端页面健康检查 | 人工核验 |
| [SMK-28-03](isolation/smk_28_03_company_calls.yaml) | 企业端_跨企业调用记录隔离 | 接口步骤 |
| [SMK-28-04](isolation/smk_28_04_company_bills.yaml) | 企业端_跨企业账单隔离 | 接口步骤 |
| [SMK-28-05](isolation/smk_28_05_company_keys.yaml) | 企业端_跨企业API Key隔离 | 接口步骤 |
| [SMK-28-06](isolation/smk_28_06_colleague_works.yaml) | 企业端_同企业其他员工访问员工个人作品隔离 | 人工核验 |
| [SMK-28-07](isolation/smk_28_07_admin_works.yaml) | 企业端_企业管理员访问员工个人作品隔离 | 人工核验 |
| [SMK-28-08](isolation/smk_28_08_operator_works.yaml) | 多端场景_运营账号访问员工个人作品隔离 | 人工核验 |
| [SMK-28-09](isolation/smk_28_09_government_works.yaml) | 多端场景_政府账号访问员工个人作品隔离 | 人工核验 |
