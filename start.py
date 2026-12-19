"""Start the FastAPI backend and Vue development server together."""
from __future__ import annotations

import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

PROJECT_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
API_URL = "http://127.0.0.1:8000/health"
APP_URL = "http://127.0.0.1:5173"


def wait_for_api(timeout: int = 60) -> bool:
    """Wait until the local API responds before opening the frontend."""
    deadline = time.monotonic() + timeout
    last_notice = 0.0
    while time.monotonic() < deadline:
        try:
            with urlopen(API_URL, timeout=1) as response:
                if response.status == 200:
                    return True
        except URLError:
            now = time.monotonic()
            if now - last_notice >= 10:
                remaining = int(deadline - now)
                print(f"后端启动中（首次导入模型依赖可能较慢），剩余等待约 {remaining} 秒...")
                last_notice = now
            time.sleep(0.5)
    return False


def stop_process(process: subprocess.Popen | None) -> None:
    """Terminate a child process without leaving the local servers running."""
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


def main() -> int:
    if not FRONTEND_DIR.is_dir():
        print("未找到 frontend 目录。")
        return 1
    npm_executable = shutil.which("npm.cmd") if sys.platform == "win32" else shutil.which("npm")
    if not npm_executable:
        print("未找到 npm。请先安装 Node.js，然后重新运行此脚本。")
        return 1

    backend = None
    frontend = None
    try:
        print("正在启动 FastAPI 后端：http://127.0.0.1:8000")
        backend = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend:api", "--port", "8000"],
            cwd=PROJECT_DIR,
        )

        if not wait_for_api():
            print("后端在 30 秒内未成功启动，请检查终端中的错误信息。")
            return 1

        print("正在启动 Vue 前端：http://127.0.0.1:5173")
        frontend = subprocess.Popen(
            [npm_executable, "run", "dev", "--", "--host", "127.0.0.1"],
            cwd=FRONTEND_DIR,
        )
        time.sleep(1)
        if frontend.poll() is not None:
            print("前端未能启动。若首次运行，请先在 frontend 目录执行 npm install。")
            return 1

        print(f"知识库已启动：{APP_URL}")
        webbrowser.open(APP_URL)
        print("按 Ctrl+C 可停止前后端服务。")

        while backend.poll() is None and frontend.poll() is None:
            time.sleep(0.5)
        return 1
    except KeyboardInterrupt:
        print("\n正在停止服务...")
        return 0
    finally:
        stop_process(frontend)
        stop_process(backend)


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    raise SystemExit(main())
