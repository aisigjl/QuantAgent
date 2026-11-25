# 本地金融 Agent 平台

新入口独立于旧 Gradio 应用。Python 3.12+，Node.js 20.19+。

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-platform.txt
cd frontend
npm ci
npm run build
cd ..
.venv/bin/python -m uvicorn platform_app.api:app --host 127.0.0.1 --port 8000
```

在第二个终端启动独立工作进程（首期只启动一个）：

```sh
.venv/bin/python -m platform_app.worker
```

浏览器打开 http://127.0.0.1:8000 。开发前端可运行 `npm run dev`，将 `/api` 代理到后台。默认数据库为 `data/platform.sqlite3`，使用 `TRADEAI_DB` 可指定独立路径。不要将数据库与凭据上传 GitHub。

运行验证：`.venv/bin/python -m pytest tests/test_platform.py -q`，前端 `npm run build`。

配置模型连接使用 `/api/v1/connections`（kind=model，base_url，model，credential_ref）；密钥通过 `PUT /api/v1/credentials/{ref}` 写入系统钥匙串。系统凭据库不可用时拒绝保存，不回退到明文。

任务使用 `POST /api/v1/runs` 发起；GET 不执行任务；request_key 在本地数据库内去重。SSE 接口支持 Last-Event-ID 与 after 游标。工具调用和成果持久化，版本记录不可原地修改。

旧版仍可使用 `python main.py --web`。迁移验收前继续保留旧入口。

## M2 能力接入

能力中心支持 SKILL.md / ZIP 文本资料、OpenAPI 3.x JSON/YAML、手工 GET/POST 配置和远程 MCP Streamable HTTP。导入结果为禁用草案，先确认，再使用测试参数调用，成功后启用。连接版本变化后需重新测试。Skill 声明的依赖必须存在且启用；Skill 自身不会授予工具权限。

凭据支持 Bearer、命名请求头和查询参数，值均只从系统凭据库读取。服务返回的凭据字段与已知密钥在持久化前脱敏。导入包仅读取资料，不执行脚本。MCP 通过 initialize/tools/list 验证协议并发现工具，支持会话、分页及 JSON/SSE 响应；不支持需要交互登录的 OAuth 流程。

`examples/guoxin-http.json` 是现有国信 Skill 的查询接口草案。先保存 connection，再将返回 ID 加入 tool.connection_id。具体 searchtype、费用和可用权限需由服务方确定；开发验收只用本地模拟接口，未调用真实付费服务。AI 草案按钮仅在用户点击时请求所选模型，并将结果作为待确认资料保存。

## Agent 调用与 M2 验收

在“Agent 中心”选择模型连接、角色说明、已启用的 Skill 和独立授权的工具，设置模型调用次数、工具调用次数和任务时限，然后保存。试运行使用最新已保存版本，任务进入独立 worker 队列。“运行与成果”可查看模型/工具调用、证据结果、token 用量及最终成果。

API：`GET/POST /api/v1/agents` 管理版本；`POST /api/v1/agents/{id}/runs` 发起任务，支持 `input`、`title` 和去重用的 `request_key`。运行冻结 Agent、Skill、工具与连接配置，后续编辑不影响已排队任务。Skill 只提供参考资料，其依赖必须被 Agent 单独授权。

模型通过 OpenAI 兼容的工具调用协议决定使用哪个工具；返回的调用参数先整体校验，再进入统一审计入口。工具结果保存后传回模型，最终回答与工具证据一起归档。未授权工具不会执行。达到调用或时间预算时状态为 `paused_budget`；当前尚无继续执行按钮，需要调整配置后新建任务。取消会在调用边界检查，在途请求可能仍返回，但不会把已取消任务改成成功。模型失败或结果不明不自动重发，调用记录保留 `unknown`。

费用尚未配置模型价格时为 `null / unpriced`，不等同免费；可读取实际 prompt/completion token 数。M3 将继续补齐流程、发布、人工确认、并行与重跑，M5 补齐恢复及费用展示。

## M3 流程工作室

从节点栏点击添加或拖入节点，拖动端点连线。点击节点可配置角色、工具和输入；点击条件节点的出线，选择“满足/不满足”。两种分支必须都有出口，每条路径最终连接成果输出。选中元素可用 Delete 删除。未完成图可以保存草案，发布时会拒绝循环、孤立节点、非法引用和缺失权限。

节点配置中的 `{"$ref":"input"}` 引用任务输入；`{"$ref":"nodes.tool_node.data"}` 引用上游工具的返回数据。可在对象或列表中嵌套引用，只能读取上游节点。Agent/工具用 `arguments` 传参，条件用 `left/op/right` 比较，成果输出用 `value` 指定内容；未指定 value 时输出实际选中父节点的结果。汇总节点自动收集已选分支，不会等待永远不执行的路径。

保存草案与发布分别调用 `POST /api/v1/workflows`、`POST /api/v1/workflows/{id}/publish`；`GET /api/v1/workflow-versions` 列出固定版本；`POST /api/v1/workflow-versions/{id}/runs` 发起运行。发布时固定 Agent、Skill、工具和连接，改变草案或依赖不修改旧发布。

人工确认在“运行与成果”中处理，可查看上游结果。`POST /api/v1/runs/{id}/approvals/{node_id}` 提交 `{"approved":true/false}`。通过后进入队列，从未完成节点继续，不重发上游模型或工具请求。拒绝后停止。`POST /api/v1/runs/{id}/rerun` 用原快照新建一次任务，默认复用原输入，也可显式提供新 input；重跑会重新执行调用，可能再次产生费用。进程异常恢复和费用定价在 M5 中继续补齐。

## M4 金融应用

“金融应用”提供账户与自选、研究任务、事件日报、持仓方案与复盘、策略实验、证据库。账户按版本保存，任务启动后编辑账户不改变旧任务。CSV 列为 `ticker,quantity,sellable,cost`，可加 `name,sector`；证券代码保留前导零。可卖数量须以账户实际记录填写，不能把当天新增普通股票算作可卖。

三类任务都通过 `/api/v1/finance/runs` 入队，执行仍由独立 worker 完成：

- `daily`：公开财经资料采集 → 可选研究员解读 → 带引用的资料报告。可选账户用于代码/名称关联，关联不表示已证明实际投资影响。
- `portfolio`：冻结账户与标的 → 盘后行情证据 → 指定研究员 JSON 备选方案 → 程序风控 → 人工确认 → 成果。模型格式非法时明确失败，不猜测交易数量。方案是互斥备选项；记录选择与复盘不执行真实交易。
- `strategy`：历史行情 → 中文规则草案 → 人工审阅 → 回测、压力测试、同约束买入持有/现金对照。描述支持“5日均线上穿20日均线买入，下穿卖出”和“突破20日最高收盘价买入，跌破10日最低收盘价卖出”，数字窗口可调整；超出语法范围的要求拒绝解析。

首期规则覆盖普通沪深主板、创业板股票和明确适配的 510300、510500、510050、159919、159915、588000 境内股票型 ETF。暂不支持特殊 ETF、风险警示股、退市整理、科创板个股和北交所个股。ETF 按千分之一报价单位，股票按百分之一；买入 100 股/份单位，卖出限制可卖数量并处理尾数。默认佣金万三、最低五元；普通股票卖出印花税万五及双向过户费十万分之一，ETF 不计这两项，佣金可配置。费率是当前研究规则版本，不承诺覆盖未来变化。

盘后时效采用上海时区：16 点前要求上一工作日，16 点后要求当日，周末回退到周五。尚未接入完整交易日历，因此节假日可能保守拒绝数值方案；不会将过期行情默认为可用。行情涨跌停幅度与已适配规则不符时拒绝（例如新股无涨跌幅限制期）。只有单一公开行情上游，不宣称双源确认。多个证据价格冲突时停止计算。

持仓风险按当前市值估值，扣费后权益计算仓位；买入同时受现金、单标的/总仓位、含双边费用的计划止损损失限制。止损不是成交保证。回测复用这些费用与约束，信号只用当日及此前价格，最早下一交易日开盘执行；期末剩余持仓按市值计，不虚构平仓。未复权价格未计分红/公司行动，历史 ST、停复牌及退市信息不完整，回测始终标为 `research_only`，不能作为收益保证或已验证策略。

证据保存在版本存储中，`GET /api/v1/finance/evidence` 列元信息，`GET /api/v1/finance/evidence/{id}` 读取原文与规范化内容。`GET /api/v1/finance/records/{kind}` 提供 `financial_reports`、`financial_events`、`decisions`、`experiments`、`experiment_results`、`decision_reviews`。选择方案及复盘分别写入 `/finance/decisions/{id}/choice` 和 `/review`。原文、模型解读、程序校验及用户选择分别留痕。
