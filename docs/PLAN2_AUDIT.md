# plan2 完成度核查

核查日期：2026-11-26。范围为仓库 `plan2.md`，不以 `plannext.md` 扩大或替换主线。

本表区分代码/自动验证与用户界面验收。M1—M3 曾通过 Firefox 操作验收；M4/M5 新页面暂无法访问 Firefox 窗口，因此计划尚未整体完成，旧 Gradio 仍保留兼容入口。不能用测试数量代替未完成的页面验收。

| plan2 要求 | 当前实现与可复查证据 | 核查结果 |
|---|---|---|
| React/TypeScript/React Flow 工作台、FastAPI、本地 SQLite、独立工作进程 | `frontend/src`、`platform_app/api.py`、`store.py`、`worker.py`；`test_launcher_starts_and_stops_both_processes` 实际启动 API+worker 并保存成果 | 后端/构建通过；M4/M5 页面待补 |
| 工作台直接发起 Agent、工具或已发布流程 | `frontend/src/main.tsx` 的执行方式选择；所有任务进入同一队列，API GET 不执行模型 | 实现完成；新选择入口页面待补 |
| Agent 角色、模型、Skill、授权工具和预算 | `agents.py`、`Agents.tsx`；独立模型/HTTP/MCP 进程测试及权限/预算测试 | 已验证 |
| Skill Markdown/ZIP 资料、参考文件、禁用包内脚本、缺失依赖 | `capabilities.import_skill` 仅读文本类型，路径/大小检查；Skill 需确认/测试/启用，Agent 另行授权工具 | 自动测试与 M2 页面已验证 |
| 文档 → AI 草案 → 依赖/连接要求 → 确认 → 测试 → 启用 | Skill 文字草案与 HTTP 配置草案由 worker 生成；`http_drafts.py` 核对选中连接后整批导入禁用工具；`tests/test_http_drafts.py` 走完后续门槛 | API/调用通过；新 HTTP 草案页面待补 |
| 手工 HTTP、OpenAPI JSON/YAML、路径/查询/头/认证/响应映射 | `validate_tool`、`import_openapi`、`http_call`；国信样例保留，实际网络用本地模拟服务验证 | 已验证；真实国信权限/费用不作推断 |
| MCP Streamable HTTP 发现、用户选择启用 | 初始化、会话、分页、JSON/SSE；长连接、多行 SSE 测试确认结果到达即可返回 | 已验证 |
| 凭据库引用，说明/上下文/日志不带已知凭据值 | `security.py`、连接认证、文档导入脱敏、迁移脱敏；默认源码凭据移除；导入草案不允许明文认证头 | 代码与模拟验证；个人系统凭据库是否解锁由本机状态决定 |
| 七类节点与 DAG 发布前连线/参数/依赖/权限校验 | `workflows.py`、`Workflows.tsx`；循环、孤立节点、非法引用、缺失工具/分支测试 | 已验证 |
| 条件预设比较，无任意表达式执行；未选路径跳过 | `OPS` 固定表、分支运行与汇总测试 | 已验证 |
| 三节点并行、输入/权限隔离、汇总等待实际分支 | 真实线程屏障测试、共享调用预算测试、单/多确认恢复测试 | 已验证 |
| 运行冻结 Agent/Skill/工具/连接/流程版本，编辑不改变旧任务 | 队列和发布快照、原版本重跑；修改连接/角色/Skill 后独立 worker 仍读旧快照 | 已验证（配置版本；代码升级仍需重新验收） |
| 采集/抽取/归并/分析/发布分阶段执行 | 日报 DAG：news → extract → 可选 analyst → report → output；原文陈述附字符位置与证据 ID | 已实现并测试 |
| 原始资料、来源、时间、版本；区分转载/同一事实/进展 | 完整正文精确归并；原文句子重合或网页变化仅为候选；人工关系确认绑定来源版本，可记录冲突/无关 | API/不误合并测试通过；关系页面待补 |
| 调用结果先保存；相同已完成请求复用 | 请求指纹、完成记录、成果槽位去重；强制退出后恢复不新增模型请求及费用 | 已验证 |
| 结果不明不自动重发 | pending→unknown；恢复拒绝；手动重跑要求明确确认；HTTP 超时/限流/非法返回测试 | 已验证 |
| 失败/取消/预算/中断保留节点状态 | 运行与节点事件、进程锁、恢复 API、取消竞争测试 | 已验证 |
| `/api/v1`、SSE 游标、统一结果和成果引用 | SSE after/Last-Event-ID；大结果引用、运行范围内读取、Agent 有限预览、流程按需解析 | 自动测试通过 |
| 金融应用：事件与日报、持仓条件方案、中文策略实验 | `finance/` 服务和金融 DAG，真实公开资料 API+worker 验收记录见 DELIVERY | API/数据闭环通过；页面待补 |
| 程序风控/成交规则，T+1/单位/费用/可卖数量不能被模型覆盖 | `finance/rules.py`、`strategy.py`；10万/30万/50万场景、扣费后仓位、不可卖、资金不足、涨跌停测试 | 已验证；明确范围外品种拒绝 |
| 旧 JSON 与 Skill 一次性导入，旧报告不冒充新证据 | `migration.py` 内容指纹、原文件保留、凭据可迁入钥匙串、历史未验证标签、未启用 Skill | 测试通过；迁移页面待补 |
| 安装/启动/恢复/成本展示 | 锁定依赖、新环境 pip check/测试、npm ci/build、双进程启动退出、冻结价格/多币种/未知费用 | 自动与进程验证通过；费用页面待补 |
| 新平台覆盖旧核心场景后停止维护旧界面 | 旧技术指标/价格行为已有真实证据适配；新入口为默认，旧入口 `--legacy-web` | 最终切换仍待页面验收，不提前宣告结束 |
| 默认本机、免费资料优先、模型费用单列；不扩展多用户/循环/自动实盘 | 本机访问限制、固定公共数据采集、人工确认与研究记录，无券商下单入口 | 代码核查通过 |

## 仍须完成的验收

1. 在可访问的 Firefox 窗口验证金融任务、事实摘录/事件关系、AI HTTP 配置导入、迁移、费用与恢复界面，并修复发现的问题。
2. 对照旧界面核心场景完成最终切换记录，再决定把旧界面明确标为停止维护。
3. 完成以上主线后，再参考可选的 `plannext.md`。

## 复现测试

```sh
.venv/bin/python -m pytest tests/test_platform.py tests/test_platform_model.py tests/test_capabilities.py tests/test_agents.py tests/test_workflows.py tests/test_finance.py tests/test_operations.py tests/test_http_drafts.py tests/test_news_events.py -q
npm run build --prefix frontend
```
