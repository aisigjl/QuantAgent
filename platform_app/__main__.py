"""One local entry point supervising both API and durable worker."""
import argparse
import importlib.metadata
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent


def check(ui="classic"):
    if sys.version_info < (3,12):
        raise ValueError('需要 Python 3.12 或更新版本')
    if os.name != 'posix':
        raise ValueError('当前本机工作进程锁支持 macOS/Linux')
    versions={name:importlib.metadata.version(name) for name in ('fastapi','uvicorn','pydantic','httpx','keyring','jsonschema','PyYAML','pandas','numpy')}
    if ui == 'classic':
        versions.update({name:importlib.metadata.version(name) for name in ('gradio','openai','python-dotenv','plotly','rich','matplotlib','requests')})
    if not (ROOT/'frontend/dist/index.html').is_file():
        raise ValueError('前端尚未构建，请先运行 npm ci --prefix frontend 和 npm run build --prefix frontend')
    return versions


def main(argv=None):
    parser=argparse.ArgumentParser(description='启动 QuantAgent 本地平台（API + 独立工作进程）')
    parser.add_argument('--port',type=int,default=8000)
    parser.add_argument('--db',default=str(ROOT/'data/platform.sqlite3'))
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--ui',choices=('classic','studio'),default='classic',help='默认保留原界面；studio 单独显示扩展工作台')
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
        env={**os.environ,'TRADEAI_DB':str(Path(args.db).resolve()),'TRADEAI_PORT':str(args.port),'TRADEAI_UI':args.ui,'PYTHONDONTWRITEBYTECODE':'1'}
        children=[]
        def stop(signum,frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM,stop)
        try:
            api=subprocess.Popen([sys.executable,'-m','uvicorn','platform_app.api:create_integrated_app','--factory','--host','127.0.0.1','--port',str(args.port),'--no-access-log'],cwd=ROOT,env=env)
            children.append(api)
            worker=subprocess.Popen([sys.executable,'-m','platform_app.worker'],cwd=ROOT,env=env)
            children.append(worker)
            print(f'QuantAgent 已启动：http://127.0.0.1:{args.port}；Ctrl+C 同时停止服务与工作进程。',flush=True)
            while all(p.poll() is None for p in children):
                time.sleep(.3)
            print('一个平台进程已退出，正在停止其余进程。',file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 0
        finally:
            for p in children:
                if p.poll() is None:p.terminate()
            for p in children:
                try:p.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    p.kill();p.wait()
    except (ValueError,OSError,importlib.metadata.PackageNotFoundError) as exc:
        print('无法启动：'+str(exc),file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
