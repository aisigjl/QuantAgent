"""One local entry point supervising both API and durable worker."""
import argparse
import importlib.metadata
import os
from pathlib import Path
import signal
import socket
import sys

ROOT = Path(__file__).resolve().parent.parent


def check(ui="classic"):
    if sys.version_info < (3,12):
        raise ValueError('需要 Python 3.12 或更新版本')
    if os.name != 'posix':
        raise ValueError('当前本机工作进程锁支持 macOS/Linux')
    versions={name:importlib.metadata.version(name) for name in ('fastapi','uvicorn','pydantic','httpx','keyring','jsonschema','PyYAML','pandas','numpy')}
    if ui == 'classic':
        versions.update({name:importlib.metadata.version(name) for name in ('openai','python-dotenv','plotly','rich','matplotlib','requests')})
    if not (ROOT/'frontend/dist/index.html').is_file():
        raise ValueError('前端尚未构建，请先运行 npm ci --prefix frontend 和 npm run build --prefix frontend')
    return versions


def main(argv=None):
    parser=argparse.ArgumentParser(description='启动 QuantAgent 本地平台（API + 后台任务线程）')
    parser.add_argument('--port',type=int,default=8000)
    parser.add_argument('--db',default=str(ROOT/'data/platform.sqlite3'))
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--ui',choices=('classic','studio'),default='classic',help='兼容原启动参数，统一打开 QuantAgent')
    args=parser.parse_args(argv)
    try:
        versions=check(args.ui)
        if args.check:
            print('运行环境与前端构建可用：'+', '.join(f'{k} {v}' for k,v in versions.items()))
            return 0
        if not 1024<=args.port<=65535:
            raise ValueError('端口需在 1024—65535 之间')
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('127.0.0.1',args.port))
        os.environ.update(TRADEAI_DB=str(Path(args.db).resolve()), TRADEAI_PORT=str(args.port))
        import uvicorn
        # Uvicorn re-raises SIGTERM after completing its graceful shutdown.
        previous = signal.signal(signal.SIGTERM, lambda *_: None)
        try:
            uvicorn.run("platform_app.api:create_integrated_app",factory=True,host="127.0.0.1",port=args.port,access_log=False)
        finally:
            signal.signal(signal.SIGTERM, previous)
        return 0
    except (ValueError,OSError,importlib.metadata.PackageNotFoundError) as exc:
        print('无法启动：'+str(exc),file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
