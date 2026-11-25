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
