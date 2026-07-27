"""Start the local MinerU API and FinancialReportAssistant in one console."""

from __future__ import annotations

import json
import logging
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib import error, request


PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from fia.logging_config import configure_logging


LOGGER = logging.getLogger("mineru.stack")
API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8000


@dataclass
class _OwnedApiProcess:
    process: subprocess.Popen[str]
    relay_thread: threading.Thread
    stopping: threading.Event


def _append_no_proxy() -> None:
    existing = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    entries = [item.strip() for item in existing.split(",") if item.strip()]
    for host in ("127.0.0.1", "localhost"):
        if host not in entries:
            entries.append(host)
    value = ",".join(entries)
    os.environ["NO_PROXY"] = value
    os.environ["no_proxy"] = value


def _available_api_port(start: int = DEFAULT_API_PORT, attempts: int = 100) -> int:
    """Select a private port; never reuse an unrelated or stale MinerU API."""
    stop = min(start + attempts, 65536)
    for port in range(start, stop):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((API_HOST, port))
            except OSError:
                continue
            return port
    raise RuntimeError(f"未找到可用的 MinerU API 端口（{start}-{stop - 1}）。")


def _configure_environment(api_url: str) -> tuple[Path, Path]:
    mineru_command = PROJECT_ROOT / ".mineru-venv" / "Scripts" / "mineru.exe"
    mineru_api_command = PROJECT_ROOT / ".mineru-venv" / "Scripts" / "mineru-api.exe"
    config_path = PROJECT_ROOT / "data" / "models" / "mineru" / "mineru.json"
    api_output = PROJECT_ROOT / "data" / "working" / "mineru-api"
    cache_dir = PROJECT_ROOT / "data" / "working" / "mineru"
    api_output.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    required = (mineru_command, mineru_api_command, config_path)
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("MinerU 部署文件缺失：" + "; ".join(missing))

    try:
        config_payload = json.loads(config_path.read_text(encoding="utf-8"))
        model_root = Path(str(config_payload.get("models-dir", {}).get("pipeline", "")))
        LOGGER.info(
            "MinerU 部署检查：cli=%s api=%s config=%s model_root=%s model_root_exists=%s",
            mineru_command,
            mineru_api_command,
            config_path,
            model_root,
            model_root.is_dir(),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        LOGGER.warning("无法读取 MinerU 模型目录配置：config=%s", config_path, exc_info=True)

    _append_no_proxy()
    defaults = {
        "MINERU_MODEL_SOURCE": "local",
        "MINERU_TOOLS_CONFIG_JSON": str(config_path),
        "MINERU_API_MAX_CONCURRENT_REQUESTS": "1",
        "MINERU_API_OUTPUT_ROOT": str(api_output),
        "MINERU_PDF_RENDER_THREADS": "2",
        "FIA_PDF_READER": "mineru",
        "FIA_MINERU_COMMAND": str(mineru_command),
        "FIA_MINERU_API_URL": api_url,
        "FIA_MINERU_BACKEND": "pipeline",
        "FIA_MINERU_METHOD": "auto",
        "FIA_MINERU_LANGUAGE": "ch",
        "FIA_MINERU_MAX_WORKERS": "1",
        "FIA_MINERU_TIMEOUT": "3600",
        "FIA_MINERU_PROGRESS_INTERVAL": "30",
        "FIA_MINERU_FALLBACK_PAGES": "30",
        "FIA_MINERU_CACHE_DIR": str(cache_dir),
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)
    os.environ["FIA_MINERU_API_URL"] = api_url
    return mineru_api_command, config_path


def _api_health(api_url: str, timeout: float = 3.0) -> dict[str, object] | None:
    opener = request.build_opener(request.ProxyHandler({}))
    try:
        with opener.open(f"{api_url}/health", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, error.URLError):
        return None
    return payload if isinstance(payload, dict) and payload.get("status") == "healthy" else None


def _start_api(command: Path, api_url: str, port: int) -> _OwnedApiProcess:
    LOGGER.info("启动本次应用专用的 MinerU API：command=%s url=%s", command, api_url)
    stopping = threading.Event()
    process = subprocess.Popen(
        [str(command), "--host", API_HOST, "--port", str(port)],
        cwd=PROJECT_ROOT,
        env=os.environ.copy(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    LOGGER.info("MinerU API 子进程已创建：pid=%d port=%d", process.pid, port)

    def relay_output() -> None:
        if process.stdout is not None:
            for raw_line in process.stdout:
                line = raw_line.rstrip()
                if line:
                    LOGGER.info("MinerU API | %s", line)
        return_code = process.wait()
        log_method = LOGGER.info if stopping.is_set() else LOGGER.error
        log_method("MinerU API 进程结束：pid=%d exit_code=%d", process.pid, return_code)

    relay_thread = threading.Thread(
        target=relay_output,
        name=f"mineru-api-output-{process.pid}",
        daemon=True,
    )
    relay_thread.start()
    return _OwnedApiProcess(process=process, relay_thread=relay_thread, stopping=stopping)


def _wait_for_api(
    owned: _OwnedApiProcess, api_url: str, timeout: float = 180.0
) -> dict[str, object]:
    started = time.perf_counter()
    next_progress = started
    while time.perf_counter() - started < timeout:
        health = _api_health(api_url)
        if health is not None:
            LOGGER.info(
                "MinerU API 健康检查通过：pid=%d version=%s max_concurrency=%s elapsed=%.1fs",
                owned.process.pid,
                health.get("version"),
                health.get("max_concurrent_requests"),
                time.perf_counter() - started,
            )
            return health
        if owned.process.poll() is not None:
            raise RuntimeError(f"MinerU API 启动失败，退出码 {owned.process.returncode}")
        now = time.perf_counter()
        if now >= next_progress:
            LOGGER.info("等待 MinerU API 就绪：pid=%d elapsed=%.1fs", owned.process.pid, now - started)
            next_progress = now + 10.0
        time.sleep(1.0)
    raise TimeoutError(f"MinerU API 在 {timeout:.0f} 秒内未通过健康检查")


def _stop_api(owned: _OwnedApiProcess) -> None:
    if owned.process.poll() is not None:
        owned.relay_thread.join(timeout=5)
        return
    owned.stopping.set()
    LOGGER.info("正在停止本次启动的 MinerU API：pid=%d", owned.process.pid)
    owned.process.terminate()
    try:
        owned.process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        LOGGER.warning("MinerU API 未及时退出，执行强制终止：pid=%d", owned.process.pid)
        owned.process.kill()
        owned.process.wait(timeout=10)
    owned.relay_thread.join(timeout=5)


def run() -> None:
    log_dir = configure_logging(PROJECT_ROOT)
    LOGGER.info("MinerU 一体化启动器开始：project=%s logs=%s", PROJECT_ROOT, log_dir)
    LOGGER.info(
        "运行环境：python=%s python_version=%s os=%s cwd=%s console_level=%s",
        sys.executable,
        platform.python_version(),
        platform.platform(),
        Path.cwd(),
        os.environ.get("FIA_CONSOLE_LOG_LEVEL", "INFO"),
    )
    api_port = _available_api_port()
    api_url = f"http://{API_HOST}:{api_port}"
    LOGGER.info("MinerU API 端口已选择：host=%s port=%d", API_HOST, api_port)
    api_command, config_path = _configure_environment(api_url)
    LOGGER.info(
        "MinerU 配置：config=%s backend=%s reader=%s cache=%s",
        config_path,
        os.environ["FIA_MINERU_BACKEND"],
        os.environ["FIA_PDF_READER"],
        os.environ["FIA_MINERU_CACHE_DIR"],
    )

    owned_api: _OwnedApiProcess | None = None
    try:
        owned_api = _start_api(api_command, api_url, api_port)
        _wait_for_api(owned_api, api_url)

        from start_app import run as run_application

        run_application()
    except Exception:
        LOGGER.exception("MinerU 一体化启动失败")
        raise
    finally:
        if owned_api is not None:
            _stop_api(owned_api)
        LOGGER.info("MinerU 一体化启动器结束")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"启动失败：{exc}", file=sys.stderr, flush=True)
        raise SystemExit(1) from exc
