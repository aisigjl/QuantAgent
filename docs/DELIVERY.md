# plan2.md 交付记录

按 M1 → M5 顺序实施，每阶段独立提交、测试、推送到 origin 的 codex/financial-agent-platform 分支。原计划文档保持原样，不把已有未跟踪文件混入阶段提交。

| 阶段 | 状态 | 验证 |
|---|---|---|
| M1 平台骨架 | 已完成 | 4 项自动测试通过；前端构建通过；独立 API+worker 任务与成果闭环通过。浏览器自动化在当前设置中禁用，未做截图验收 |
| M2 能力中心 | 已完成 | 16 项平台测试通过；独立 worker 通过兼容模型协议分别真实调用本地 HTTP/MCP 模拟服务，读取结果生成成果、保存调用与用量；Firefox 验收配置、Agent 保存、排队及取消通过 |
| M3 Agent与流程 | 进行中（Agent 基础已接入） | 已有角色/模型/Skill/工具授权与预算配置、运行快照；DAG、拖拽画布、流程发布、条件/并行/确认、重跑尚待实施 |
| M4 金融应用 | 待实施 | 证据、日报、持仓、受限策略与风控 |
| M5 切换与打磨 | 待实施 | 导入、启动、恢复、成本与整体回归 |

## M2 收尾验收（2026-11-26）

- `tests/test_agents.py` 使用本地兼容模型服务器，经真实 HTTP 请求返回工具调用；独立 `platform_app.worker --once` 进程执行已导入并确认、测试、启用的 HTTP/MCP 工具，再把工具证据发给模型生成成果。没有调用真实付费接口。
- 排队后修改 Agent、模型连接、工具连接与 Skill，运行仍使用排队时的冻结版本。
- 覆盖未授权工具、非法参数、Skill 不能扩大权限、工具/模型预算、取消竞争、模型请求状态不明且不自动重发。未知模型费用不记作零元；数值 token 用量保留。
- 平台回归：`.venv/bin/python -m pytest tests/test_agents.py tests/test_platform.py tests/test_platform_model.py tests/test_capabilities.py -q`，16 passed；`frontend` 下 `npm run build` 通过。
- Firefox 操作隔离测试数据库：保存模型连接 → 勾选工具并保存 Agent → 发起任务 → 运行列表查看 → 取消，状态与事件均可见。浏览器验收未调用外部模型；协议调用闭环由上述独立进程测试验证。
- 本次交付不是 M3 完成：流程引擎、发布与重跑等仍需下一阶段实现；旧 Gradio 入口继续保留。
