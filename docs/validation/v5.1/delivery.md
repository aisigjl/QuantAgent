# V5.1 集成交付记录

## 分支与范围

- 基线：`7fe4e63`（已 fetch 并核对 origin/main）。
- B：`feat/ui-polish-pwa` / `6cd2245`。
- C：`feat/multi-asset-quant` / `bc14cd0`。
- A：`feat/agent-collab-alert` / `b77deca`。
- 集成分支：`feat/v5.1-integration`，按 B → C → A 顺序集成，不直接推 main。
- 用户现有 PPT、PNG 和 Office 临时文件未修改、未提交。

## 功能

- 个股四节点协作 DAG：真实并行提议、确定性评分与代码风控、阶段耗时/引用、模型与规则模式。
- 预警中心：价格红线、重要资讯、仓位超限、已读与去重、站内弹窗、可选浏览器通知、飞书/钉钉演示发送及状态查询。
- PWA：manifest、图标、移动端控件、仅缓存静态壳的 Service Worker 与明确升级生命周期。
- 跨资产：指定 ETF/港美股种子、市场筛选、原币报价/行情缓存/研究/人工记录；不支持的撮合显式禁用。
- 情感：有否定词处理的确定性金融词典、去重新闻温度计、公开关注热度、首次观测时间约束。
- 量化：累计/年化收益、Sharpe、最大回撤、明确口径的超额收益、日胜率与成交笔数、ICIR、带零轴分层图、AST 防未来函数演示。

## 验证方法

- `pytest -q` 全套回归：**238 passed，零警告**（锁定 Web 栈临时验收环境）；测试收集使用仓库 pytest.ini，修复父目录同名 web/tests 包遮蔽。
- `node --test scripts/test_service_worker.cjs`：5 项缓存边界行为测试通过。
- `npm run build --prefix frontend`：通过、零构建警告、最大 JS chunk 351.62 kB（未压缩），低于 500 kB。
- 独立临时数据库、固定行情与规则样本的无头 Chromium UI 检查：六个主页面、事件地图、研判 DAG、演示预警在 1440px 与 390px 均无页面横向溢出；移动端导航自身允许水平滚动。
- 同一浏览器检查港美股原币记录、DAG 拒绝人民币仓位、AST 静态拦截；未发生 JavaScript 未捕获异常。
- 浏览器中实际安装 Service Worker，核对缓存只含静态文件、不含 `/api/`；断网后 `/chat` 仍能打开应用壳。
- Webhook 测试采用替身验证成功/失败/密钥脱敏，不向真实群机器人发送消息。真实模型和外部行情可用性不以固定样本验收代替。

## 验收环境

主机 Python 的 FastAPI / Starlette 与项目锁文件版本不一致，并缺少锁文件已有的 `httpx2==2.16.2` / `httpcore2==2.16.2`。最终验收在临时目录使用锁定的 `fastapi==0.165.0`、`starlette==1.10.0` `opentelemetry-api==1.45.0` 以及上述 HTTP 客户端，将其安装在 `/tmp/quantagent-v51-test-deps` 临时目录，使用：

```sh
env PYTHONPATH=/tmp/quantagent-v51-test-deps:. pytest -q
```

没有修改全局 Python 环境，也没有屏蔽警告。项目代码中的 pandas 隐式降型警告通过显式数值转换修复。正常部署应使用项目依赖锁文件。

## 证据

- [视口、PWA 与 AST 检查结果](browser-report.json)
- [流水线桌面截图](pipeline-desktop.png)
- [预警手机截图](alerts-mobile.png)
- [AST 手机截图](ast-mobile.png)

截图为 UI 验收固定样本，不是真实投资结果。

## 演示入口与限制

1. 个股作战室 → 启动多智能体研判：观察两个提议节点并行、评分节点、风控裁决；未连接有效模型时显示规则模式。
2. 顶栏铃铛 → 模拟触发预警：先验证站内弹窗；只有配置了机器人地址才会发送演示消息。当前自动扫描只覆盖人民币持仓与自选，港美股暂未接入预警。
3. 策略与因子 → 因子工坊 → 自定义公式 → 测试未来函数拦截 → 回测：在获取行情前返回 AST 拦截说明。
4. 搜索港美股 → 打开作战室 → 记持仓：按原币保存；不计入人民币总资产。
5. PWA 已具备安装资源和离线壳。当前服务器仍按既有规则仅供本机访问；手机真机安装需要另行部署可访问的 HTTPS 地址。本次验收为浏览器手机视口与离线壳验证，未声称已完成远程部署或真机安装。
