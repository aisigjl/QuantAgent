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
