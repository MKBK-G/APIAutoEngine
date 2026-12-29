# TEC 在线复跑
97 条 YAML 用例：31 通过，5 失败，61 跳过。合并本轮只读运行与文本对话、三端注销独立运行。另有 3 条账号检查通过，未计入。跳过原因沿用前置条件记录，未重新执行确认。

## 失败

| 用例 | 结果或原因 |
|---|---|
| [SMK-09-01 企业端_文本对话与历史会话](../tests/testcases/smk/generation/smk_09_01_chat_history.yaml) | CHAT_0014，上游长时间未响应，用量待确认。traceId 20261229154757-8857d6c6 |
| [SMK-23-04 运营端_邮件记录审计核对](../tests/testcases/smk/operations/smk_23_04_mail_log.yaml) | JSONPath [$.data.contentMasked] 不符: 期望 True, 实际 False  |
| [SMK-27-03 企业端_普通员工访问成员管理权限校验](../tests/testcases/smk/permissions/smk_27_03_employee_members.yaml) | 未返回预期拒绝码 403，HTTP 200，业务码 200，数据非空 False |
| [SMK-28-01 政府端_跨机关企业隔离](../tests/testcases/smk/isolation/smk_28_01_agency_companies.yaml) | 跨机关列表为空，详情 HTTP 200、业务码 500、企业不存在，无业务数据。未匹配预设拒绝码，待确认接口约定 |
| [SMK-28-04 企业端_跨企业账单隔离](../tests/testcases/smk/isolation/smk_28_04_company_bills.yaml) | 跨企业筛选返回本企业账单，未按预期拒绝或返回空列表 |

## 跳过

| 用例 | 结果或原因 |
|---|---|
| [SMK-02-01 多端场景_错误密码登录拦截](../tests/testcases/smk/authentication/smk_02_01_wrong_password.yaml) | 无专用错误密码或冻结账号，避免触发账号锁定 |
| [SMK-02-02 多端场景_停用或冻结账号登录拦截](../tests/testcases/smk/authentication/smk_02_02_frozen_account.yaml) | 无专用错误密码或冻结账号，避免触发账号锁定 |
| [SMK-02-03 多端场景_忘记密码仅获取验证码](../tests/testcases/smk/authentication/smk_02_03_verification_code.yaml) | 需要真实邮件或密码变更，模拟流程不计入在线 |
| [SMK-02-04 多端场景_忘记密码重置与旧会话失效](../tests/testcases/smk/authentication/smk_02_04_password_reset.yaml) | 需要真实邮件或密码变更，模拟流程不计入在线 |
| [SMK-03-01 多端场景_企业自主申请与运营待审](../tests/testcases/smk/onboarding/smk_03_01_submit_application.yaml) | 入驻申请或审核可能创建账号、发送通知，缺隔离验证码及收件服务 |
| [SMK-03-02 企业端_入驻必填项拦截](../tests/testcases/smk/onboarding/smk_03_02_required_fields.yaml) | 入驻申请或审核可能创建账号、发送通知，缺隔离验证码及收件服务 |
| [SMK-03-03 企业端_入驻协议未勾选拦截](../tests/testcases/smk/onboarding/smk_03_03_agreement.yaml) | 按要求保留人工场景 |
| [SMK-04-02 企业端_驳回申请重新提交](../tests/testcases/smk/onboarding/smk_04_02_resubmit.yaml) | 入驻申请或审核可能创建账号、发送通知，缺隔离验证码及收件服务 |
| [SMK-05-01 多端场景_入驻审核通过与管理员首次登录](../tests/testcases/smk/onboarding/smk_05_01_approve_and_login.yaml) | 入驻申请或审核可能创建账号、发送通知，缺隔离验证码及收件服务 |
| [SMK-07-01 企业端_图片生成与下载](../tests/testcases/smk/generation/smk_07_01_image_download.yaml) | 生成请求可能产生费用，未发起 |
| [SMK-07-02 多端场景_图片生成计费核对](../tests/testcases/smk/generation/smk_07_02_image_charge.yaml) | 缺可核验的同笔任务、预扣、实扣和释放流水，不能新建付费任务 |
| [SMK-08-01 企业端_视频生成与下载](../tests/testcases/smk/generation/smk_08_01_video_download.yaml) | 生成请求可能产生费用，未发起 |
| [SMK-08-02 多端场景_视频生成计费核对](../tests/testcases/smk/generation/smk_08_02_video_charge.yaml) | 缺可核验的同笔任务、预扣、实扣和释放流水，不能新建付费任务 |
| [SMK-10-01 企业端_余额不足拦截](../tests/testcases/smk/generation/smk_10_01_insufficient_balance.yaml) | 企业余额和员工额度需分开验证，未执行余额清空 |
| [SMK-10-02 企业端_生成按钮防重复提交](../tests/testcases/smk/generation/smk_10_02_double_click.yaml) | 按要求保留人工场景 |
| [SMK-10-03 企业端_图片加入我的作品及移除](../tests/testcases/smk/works/smk_10_03_image_collection.yaml) | 按要求保留人工场景 |
| [SMK-10-04 企业端_视频加入我的作品及移除](../tests/testcases/smk/works/smk_10_04_video_collection.yaml) | 按要求保留人工场景 |
| [SMK-11-01 企业端_新增员工与首次登录](../tests/testcases/smk/organization/smk_11_01_add_employee.yaml) | 涉及员工创建、密码重置或账号停用，无独立可销毁账号 |
| [SMK-11-02 企业端_员工重置密码](../tests/testcases/smk/organization/smk_11_02_reset_password.yaml) | 涉及员工创建、密码重置或账号停用，无独立可销毁账号 |
| [SMK-11-03 企业端_员工停用及启用](../tests/testcases/smk/organization/smk_11_03_toggle_employee.yaml) | 指定停用账号为独立企业管理员，不能替代普通员工 |
| [SMK-12-01 企业端_新建与编辑部门](../tests/testcases/smk/organization/smk_12_01_edit_department.yaml) | 场景包含设置主管，无法排除角色权限变化 |
| [SMK-12-02 企业端_部门模型授权撤销与恢复](../tests/testcases/smk/organization/smk_12_02_department_models.yaml) | 涉及授权或额度变更和计费请求 |
| [SMK-13-01 企业端_个人月额度拦截与解除](../tests/testcases/smk/quotas/smk_13_01_employee_limit.yaml) | 涉及授权或额度变更和计费请求 |
| [SMK-13-02 企业端_部门月额度拦截与解除](../tests/testcases/smk/quotas/smk_13_02_department_limit.yaml) | 涉及授权或额度变更和计费请求 |
| [SMK-14-01 企业端_批量开通API Key与员工查看](../tests/testcases/smk/api_keys/smk_14_01_issue_keys.yaml) | 创建、重置或停用密钥超出本轮范围 |
| [SMK-14-02 企业端_API Key重置与本人状态同步](../tests/testcases/smk/api_keys/smk_14_02_reset_key.yaml) | 创建、重置或停用密钥超出本轮范围 |
| [SMK-14-03 企业端_API Key停用与本人状态同步](../tests/testcases/smk/api_keys/smk_14_03_disable_key.yaml) | 创建、重置或停用密钥超出本轮范围 |
| [SMK-15-01 企业端_网关调用与共享积分扣费](../tests/testcases/smk/gateway/smk_15_01_shared_credits.yaml) | 按要求保留人工场景 |
| [SMK-15-02 企业端_未授权模型调用拦截](../tests/testcases/smk/gateway/smk_15_02_unauthorized_model.yaml) | 按要求保留人工场景 |
| [SMK-15-03 企业端_已停用Key调用拦截](../tests/testcases/smk/gateway/smk_15_03_disabled_key.yaml) | 按要求保留人工场景 |
| [SMK-16-01 多端场景_企业充值申请与待核对状态](../tests/testcases/smk/recharge/smk_16_01_request_recharge.yaml) | 已切换至 recharge.jpg，未确认隔离账务，不提交交易 |
| [SMK-17-01 多端场景_充值到账和重复入账拦截](../tests/testcases/smk/recharge/smk_17_01_duplicate_credit.yaml) | 已切换至 recharge.jpg，未确认隔离账务，不提交交易 |
| [SMK-18-01 运营端_充值驳回原因必填](../tests/testcases/smk/recharge/smk_18_01_rejection_reason.yaml) | 已切换至 recharge.jpg，未确认隔离账务，不提交交易 |
| [SMK-18-02 多端场景_充值驳回后原单重提](../tests/testcases/smk/recharge/smk_18_02_resubmit_receipt.yaml) | 已切换至 recharge.jpg，未确认隔离账务，不提交交易 |
| [SMK-19-01 多端场景_积分调增与恢复](../tests/testcases/smk/finance/smk_19_01_adjust_credits.yaml) | 调整会留下积分流水，无法确认与真实交易完全隔离 |
| [SMK-20-01 运营端_机关建档与账号开通](../tests/testcases/smk/accounts/smk_20_01_create_agency.yaml) | 创建实体或停用共享企业可能影响账号和通知 |
| [SMK-20-02 运营端_企业创建与信用代码判重](../tests/testcases/smk/accounts/smk_20_02_duplicate_company.yaml) | 创建实体或停用共享企业可能影响账号和通知 |
| [SMK-20-03 多端场景_企业停用与恢复](../tests/testcases/smk/accounts/smk_20_03_toggle_company.yaml) | 历史分项通过，本轮跳过，完整场景仍未执行。专用企业停用、旧会话查询拒绝、重新登录及恢复后余额核验通过。未验证普通员工发起新任务。 |
| [SMK-21-02 多端场景_模型管理下架与恢复](../tests/testcases/smk/models/smk_21_02_model_status.yaml) | 上下架影响共享模型且完整验证需要付费调用 |
| [SMK-21-03 多端场景_模型管理企业白名单](../tests/testcases/smk/models/smk_21_03_model_allowlist.yaml) | 历史分项通过，本轮跳过，完整场景仍未执行。应用模型限制为企业A可见及恢复已验证，未执行两企业真实推理。 |
| [SMK-21-04 运营端_模型管理调价留痕](../tests/testcases/smk/models/smk_21_04_model_price.yaml) | 用户明确禁止调价 |
| [SMK-21-06 多端场景_API模型管理下架与恢复](../tests/testcases/smk/models/smk_21_06_api_model_status.yaml) | 上下架影响共享模型且完整验证需要付费调用 |
| [SMK-21-07 多端场景_API模型管理企业白名单](../tests/testcases/smk/models/smk_21_07_api_model_allowlist.yaml) | 历史分项通过，本轮跳过，完整场景仍未执行。API模型限制为企业A可见及恢复已验证，未执行双企业网关调用。 |
| [SMK-21-08 运营端_API模型管理调价留痕](../tests/testcases/smk/models/smk_21_08_api_model_price.yaml) | 用户明确禁止调价 |
| [SMK-22-01 运营端_限流规则保存](../tests/testcases/smk/rate_limits/smk_22_01_save_rules.yaml) | 历史分项通过，本轮跳过，完整场景仍未执行。模型规则备注保存、列表与详情回查、恢复通过。未核验节点并发保护页，渠道分页返回404。 |
| [SMK-22-02 多端场景_超限返回429且不预扣](../tests/testcases/smk/rate_limits/smk_22_02_throttling.yaml) | 按要求保留人工场景 |
| [SMK-23-03 运营端_操作记录审计核对](../tests/testcases/smk/operations/smk_23_03_audit_log.yaml) | 按要求保留人工场景 |
| [SMK-25-03 政府端_新增机关成员](../tests/testcases/smk/government/smk_25_03_add_member.yaml) | 涉及新增成员、停用或删除唯一管理员 |
| [SMK-25-06 政府端_唯一机关管理员停用保护](../tests/testcases/smk/government/smk_25_06_protect_status.yaml) | 涉及新增成员、停用或删除唯一管理员 |
| [SMK-25-07 政府端_唯一机关管理员降权保护](../tests/testcases/smk/government/smk_25_07_protect_role.yaml) | 按要求保留人工场景 |
| [SMK-25-08 政府端_唯一机关管理员删除保护](../tests/testcases/smk/government/smk_25_08_protect_delete.yaml) | 涉及新增成员、停用或删除唯一管理员 |
| [SMK-26-02 企业端_未登录内页拦截](../tests/testcases/smk/sessions/smk_26_02_enterprise_page.yaml) | 按要求保留人工场景 |
| [SMK-26-04 运营端_未登录内页拦截](../tests/testcases/smk/sessions/smk_26_04_operations_page.yaml) | 按要求保留人工场景 |
| [SMK-26-06 政府端_未登录内页拦截](../tests/testcases/smk/sessions/smk_26_06_government_page.yaml) | 按要求保留人工场景 |
| [SMK-28-02 多端场景_三端页面健康检查](../tests/testcases/smk/isolation/smk_28_02_page_health.yaml) | 按要求保留人工场景 |
| [SMK-28-06 企业端_同企业其他员工访问员工个人作品隔离](../tests/testcases/smk/isolation/smk_28_06_colleague_works.yaml) | 按要求保留人工场景 |
| [SMK-28-07 企业端_企业管理员访问员工个人作品隔离](../tests/testcases/smk/isolation/smk_28_07_admin_works.yaml) | 按要求保留人工场景 |
| [SMK-28-08 多端场景_运营账号访问员工个人作品隔离](../tests/testcases/smk/isolation/smk_28_08_operator_works.yaml) | 按要求保留人工场景 |
| [SMK-28-09 多端场景_政府账号访问员工个人作品隔离](../tests/testcases/smk/isolation/smk_28_09_government_works.yaml) | 按要求保留人工场景 |
| [企业入驻全流程](../tests/testcases/company_onboarding.yaml) | 涉及短信、审批和首次登录凭据，离线模拟不计入 |
| [企业端_应用生文模型调用](../tests/testcases/company_chat_model_call.yaml) | 全量模型数超过单用例三次上限，未把抽样计为全量通过 |

## 通过

| 用例 | 结果或原因 |
|---|---|
| [SMK-01-01 企业端_统一登录与刷新](../tests/testcases/smk/authentication/smk_01_01_enterprise_login.yaml) | 本轮在线接口断言通过 |
| [SMK-01-02 运营端_统一登录与刷新](../tests/testcases/smk/authentication/smk_01_02_operations_login.yaml) | 本轮在线接口断言通过 |
| [SMK-01-03 政府端_统一登录与刷新](../tests/testcases/smk/authentication/smk_01_03_government_login.yaml) | 本轮在线接口断言通过 |
| [SMK-04-01 企业端_查询审核中申请](../tests/testcases/smk/onboarding/smk_04_01_pending_application.yaml) | 本轮在线接口断言通过 |
| [SMK-04-03 企业端_查询不存在的申请](../tests/testcases/smk/onboarding/smk_04_03_unknown_application.yaml) | 本轮在线接口断言通过 |
| [SMK-06-01 企业端_工作台能力入口](../tests/testcases/smk/generation/smk_06_01_workspace.yaml) | 本轮在线接口断言通过 |
| [SMK-19-02 运营端_调用流水页面巡检](../tests/testcases/smk/finance/smk_19_02_call_logs.yaml) | 本轮在线接口断言通过 |
| [SMK-19-03 运营端_对账管理页面巡检](../tests/testcases/smk/finance/smk_19_03_reconciliation.yaml) | 本轮在线接口断言通过 |
| [SMK-19-04 运营端_毛利分析页面巡检](../tests/testcases/smk/finance/smk_19_04_gross_profit.yaml) | 本轮在线接口断言通过 |
| [SMK-19-05 企业端_费用中心页面巡检](../tests/testcases/smk/finance/smk_19_05_expense_center.yaml) | 本轮在线接口断言通过 |
| [SMK-19-06 企业端_用量分析页面巡检](../tests/testcases/smk/finance/smk_19_06_usage.yaml) | 本轮在线接口断言通过 |
| [SMK-21-01 运营端_模型管理列表筛选与分页](../tests/testcases/smk/models/smk_21_01_model_filter.yaml) | 本轮在线接口断言通过 |
| [SMK-21-05 运营端_API模型管理列表筛选与分页](../tests/testcases/smk/models/smk_21_05_api_model_filter.yaml) | 本轮在线接口断言通过 |
| [SMK-24-01 政府端_大盘时间范围切换](../tests/testcases/smk/government/smk_24_01_dashboard_range.yaml) | 本轮在线接口断言通过 |
| [SMK-24-02 政府端_大盘趋势指标切换](../tests/testcases/smk/government/smk_24_02_dashboard_metrics.yaml) | 本轮在线接口断言通过 |
| [SMK-25-01 政府端_企业信息只读详情](../tests/testcases/smk/government/smk_25_01_company_details.yaml) | 本轮在线接口断言通过 |
| [SMK-25-02 政府端_导出企业名录](../tests/testcases/smk/government/smk_25_02_company_export.yaml) | 本轮在线接口断言通过 |
| [SMK-25-04 政府端_模型用量统计汇总核对](../tests/testcases/smk/government/smk_25_04_model_usage.yaml) | 本轮在线接口断言通过 |
| [SMK-25-05 政府端_费用概览汇总核对](../tests/testcases/smk/government/smk_25_05_expenses.yaml) | 本轮在线接口断言通过 |
| [SMK-26-01 多端场景_未登录接口拦截](../tests/testcases/smk/sessions/smk_26_01_anonymous.yaml) | 本轮在线接口断言通过 |
| [SMK-26-03 企业端_退出后旧会话失效](../tests/testcases/smk/sessions/smk_26_03_enterprise_logout.yaml) | 本轮在线接口断言通过 |
| [SMK-26-05 运营端_退出后旧会话失效](../tests/testcases/smk/sessions/smk_26_05_operations_logout.yaml) | 本轮在线接口断言通过 |
| [SMK-26-07 政府端_退出后旧会话失效](../tests/testcases/smk/sessions/smk_26_07_government_logout.yaml) | 本轮在线接口断言通过 |
| [SMK-27-01 多端场景_企业管理员访问运营账号管理权限校验](../tests/testcases/smk/permissions/smk_27_01_enterprise_operator.yaml) | 本轮在线接口断言通过 |
| [SMK-27-02 多端场景_政府账号访问运营账号管理权限校验](../tests/testcases/smk/permissions/smk_27_02_government_operator.yaml) | 本轮在线接口断言通过 |
| [SMK-27-04 企业端_普通员工访问费用中心权限校验](../tests/testcases/smk/permissions/smk_27_04_employee_expenses.yaml) | 本轮在线接口断言通过 |
| [SMK-27-05 企业端_普通员工访问API管理权限校验](../tests/testcases/smk/permissions/smk_27_05_employee_keys.yaml) | 本轮在线接口断言通过 |
| [SMK-27-06 政府端_政府非管理员访问账号管理权限校验](../tests/testcases/smk/permissions/smk_27_06_member_accounts.yaml) | 本轮在线接口断言通过 |
| [SMK-28-03 企业端_跨企业调用记录隔离](../tests/testcases/smk/isolation/smk_28_03_company_calls.yaml) | 本轮在线接口断言通过 |
| [SMK-28-05 企业端_跨企业API Key隔离](../tests/testcases/smk/isolation/smk_28_05_company_keys.yaml) | 本轮在线接口断言通过 |
| [管理员登录成功](../tests/testcases/login.yaml) | 本轮在线接口断言通过 |
