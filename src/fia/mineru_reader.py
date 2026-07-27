from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable

import pdfplumber


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class MinerUBlock:
    page_index: int
    block_type: str
    bbox: tuple[float, float, float, float]
    text: str = ""
    table_html: str = ""


@dataclass(frozen=True)
class MinerUDocument:
    source_path: Path
    content_list_path: Path
    blocks: tuple[MinerUBlock, ...]

    @property
    def page_count(self) -> int:
        return max((block.page_index for block in self.blocks), default=-1) + 1

    def page_blocks(self, page_index: int) -> tuple[MinerUBlock, ...]:
        return tuple(block for block in self.blocks if block.page_index == page_index)

    def page_text(self, page_index: int) -> str:
        parts: list[str] = []
        for block in self.page_blocks(page_index):
            if block.text:
                parts.append(block.text)
            if block.table_html:
                parts.extend(
                    cell or ""
                    for row in html_table_rows(block.table_html)
                    for cell in row
                )
        return "\n".join(parts)

    def table_blocks(self, page_indexes: Iterable[int] | None = None) -> tuple[MinerUBlock, ...]:
        allowed = set(page_indexes) if page_indexes is not None else None
        return tuple(
            block
            for block in self.blocks
            if block.block_type == "table"
            and block.table_html
            and (allowed is None or block.page_index in allowed)
        )


@dataclass(frozen=True)
class _HtmlCell:
    text: str
    rowspan: int
    colspan: int


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_HtmlCell]] = []
        self._row: list[_HtmlCell] | None = None
        self._cell_parts: list[str] | None = None
        self._rowspan = 1
        self._colspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            values = {key.casefold(): value for key, value in attrs}
            self._cell_parts = []
            self._rowspan = _positive_int(values.get("rowspan"), 1)
            self._colspan = _positive_int(values.get("colspan"), 1)
        elif tag == "br" and self._cell_parts is not None:
            self._cell_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in {"td", "th"} and self._row is not None and self._cell_parts is not None:
            text = " ".join("".join(self._cell_parts).split())
            self._row.append(_HtmlCell(text, self._rowspan, self._colspan))
            self._cell_parts = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def _positive_int(value: str | None, default: int) -> int:
    try:
        parsed = int(value or default)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def html_table_rows(table_html: str) -> list[list[str | None]]:
    """Convert MinerU's table HTML into a rectangular matrix.

    Repeating the value across merged columns is intentional: a year heading
    with ``colspan=2`` must remain visible to both value columns.
    """
    parser = _TableParser()
    parser.feed(table_html or "")
    parser.close()

    expanded: list[list[str | None]] = []
    active_rowspans: dict[int, tuple[int, str]] = {}
    max_width = 0
    for source_row in parser.rows:
        occupied: dict[int, str] = {}
        next_active: dict[int, tuple[int, str]] = {}
        for column, (remaining, value) in active_rowspans.items():
            occupied[column] = value
            if remaining > 1:
                next_active[column] = (remaining - 1, value)

        column = 0
        for cell in source_row:
            while column in occupied:
                column += 1
            for offset in range(cell.colspan):
                target = column + offset
                occupied[target] = cell.text
                if cell.rowspan > 1:
                    next_active[target] = (cell.rowspan - 1, cell.text)
            column += cell.colspan

        width = max(occupied, default=-1) + 1
        max_width = max(max_width, width)
        expanded.append([occupied.get(index, "") for index in range(width)])
        active_rowspans = next_active

    for row in expanded:
        row.extend([""] * (max_width - len(row)))
    return expanded


def _flatten_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(part for item in value if (part := _flatten_text(item)))
    if isinstance(value, dict):
        preferred = (
            "content",
            "text",
            "title_content",
            "paragraph_content",
            "table_caption",
            "table_footnote",
        )
        return "\n".join(
            part for key in preferred if key in value and (part := _flatten_text(value[key]))
        )
    return ""


def load_content_list(
    content_list_path: Path,
    source_path: Path | None = None,
    *,
    page_offset: int = 0,
) -> MinerUDocument:
    payload = json.loads(content_list_path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("MinerU content_list.json 顶层必须是数组。")

    blocks: list[MinerUBlock] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            page_index = int(item.get("page_idx", 0)) + page_offset
        except (TypeError, ValueError):
            page_index = 0
        raw_bbox = item.get("bbox")
        if not isinstance(raw_bbox, list) or len(raw_bbox) != 4:
            raw_bbox = [0, 0, 1000, 1000]
        try:
            bbox = tuple(float(value) for value in raw_bbox)
        except (TypeError, ValueError):
            bbox = (0.0, 0.0, 1000.0, 1000.0)

        block_type = str(item.get("type") or "text")
        table_html = str(item.get("table_body") or "") if block_type == "table" else ""
        text_parts = [
            _flatten_text(item.get("text")),
            _flatten_text(item.get("table_caption")),
            _flatten_text(item.get("table_footnote")),
            _flatten_text(item.get("content")),
        ]
        blocks.append(
            MinerUBlock(
                page_index=page_index,
                block_type=block_type,
                bbox=bbox,  # type: ignore[arg-type]
                text="\n".join(part for part in text_parts if part),
                table_html=table_html,
            )
        )

    return MinerUDocument(
        source_path=(source_path or content_list_path).resolve(),
        content_list_path=content_list_path.resolve(),
        blocks=tuple(blocks),
    )


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _reader_mode() -> str:
    value = os.environ.get("FIA_PDF_READER", "auto").strip().casefold()
    return value if value in {"auto", "mineru", "pdfplumber"} else "auto"


def _mineru_executable() -> str | None:
    configured = os.environ.get("FIA_MINERU_COMMAND", "").strip().strip('"')
    if configured:
        path = Path(os.path.expandvars(configured)).expanduser()
        return str(path) if path.is_file() else shutil.which(configured)
    return shutil.which("mineru")


def _cache_directory(
    path: Path,
    backend: str,
    method: str,
    start_page: int,
    end_page: int,
) -> Path:
    stat = path.stat()
    material = (
        f"{path.resolve()}::{stat.st_size}::{stat.st_mtime_ns}::{backend}::{method}::"
        f"pages={start_page}-{end_page}::table=true::formula=false::image=false::v2"
    )
    cache_key = hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]
    configured = os.environ.get("FIA_MINERU_CACHE_DIR", "").strip()
    root = Path(os.path.expandvars(configured)).expanduser() if configured else _project_root() / "data" / "working" / "mineru"
    return root / cache_key


def _compact_text(text: str) -> str:
    return "".join((text or "").split())


def _target_page_range(path: Path) -> tuple[int, int, str]:
    """Locate the annual-report summary and bound expensive MinerU work.

    Text PDFs are narrowed to the heading page plus the following two pages.
    When native text is unavailable (for example, a scanned report), MinerU is
    allowed to inspect only an early prefix instead of the whole document.
    """
    headings = ("主要会计数据和财务指标", "主要财务数据", "主要会计数据")
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        if page_count <= 0:
            return 0, 0, "empty-document"
        LOGGER.info(
            "MinerU 前置定位开始：file=%s locator=pdfplumber pages=%d headings=%s",
            path.name,
            page_count,
            headings,
        )
        for page_index, page in enumerate(pdf.pages):
            try:
                text = page.extract_text() or ""
            except Exception as exc:
                LOGGER.warning(
                    "MinerU 前置定位页文本提取失败：file=%s page=%d error=%s",
                    path.name,
                    page_index + 1,
                    exc,
                )
                text = ""
            compact = _compact_text(text)
            matched = next((heading for heading in headings if heading in compact), None)
            LOGGER.info(
                "MinerU 前置定位扫描：file=%s page=%d chars=%d matched=%s",
                path.name,
                page_index + 1,
                len(text),
                matched or "none",
            )
            if matched:
                end_page = min(page_count - 1, page_index + 2)
                LOGGER.info(
                    "MinerU 前置定位命中：file=%s keyword=%s start_zero_based=%d "
                    "end_zero_based=%d pages_one_based=%d-%d",
                    path.name,
                    matched,
                    page_index,
                    end_page,
                    page_index + 1,
                    end_page + 1,
                )
                return page_index, end_page, f"summary-heading:{matched}"

    try:
        fallback_pages = max(3, int(os.environ.get("FIA_MINERU_FALLBACK_PAGES", "30")))
    except ValueError:
        fallback_pages = 30
    return 0, min(page_count - 1, fallback_pages - 1), "bounded-scan-fallback"


def _find_content_list(cache_dir: Path) -> Path | None:
    candidates = sorted(
        (
            path
            for path in cache_dir.rglob("*_content_list.json")
            if not path.name.endswith("_content_list_v2.json")
        ),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    return candidates[0] if candidates else None


def _timeout_seconds() -> int:
    try:
        return max(60, int(os.environ.get("FIA_MINERU_TIMEOUT", "3600")))
    except ValueError:
        return 3600


def _progress_interval_seconds() -> float:
    try:
        return max(5.0, float(os.environ.get("FIA_MINERU_PROGRESS_INTERVAL", "30")))
    except ValueError:
        return 30.0


def _run_logged_command(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    task_label: str,
) -> tuple[int, str]:
    """Run MinerU while streaming every output line to the application logger."""
    started = time.perf_counter()
    output_tail: deque[str] = deque(maxlen=200)
    process = subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    LOGGER.info(
        "MinerU CLI 已启动：task=%s pid=%d timeout=%ds",
        task_label,
        process.pid,
        timeout,
    )

    def relay_output() -> None:
        if process.stdout is None:
            return
        for raw_line in process.stdout:
            line = raw_line.rstrip()
            if not line:
                continue
            output_tail.append(line)
            LOGGER.info("MinerU CLI | task=%s | %s", task_label, line)

    relay_thread = threading.Thread(
        target=relay_output,
        name=f"mineru-cli-output-{process.pid}",
        daemon=True,
    )
    relay_thread.start()
    deadline = started + timeout
    next_progress = started + _progress_interval_seconds()
    try:
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                return_code = process.wait(timeout=min(1.0, remaining))
                break
            except subprocess.TimeoutExpired:
                now = time.perf_counter()
                if now >= next_progress:
                    LOGGER.info(
                        "MinerU 仍在处理：task=%s pid=%d elapsed=%.1fs output_lines=%d",
                        task_label,
                        process.pid,
                        now - started,
                        len(output_tail),
                    )
                    next_progress = now + _progress_interval_seconds()
    except subprocess.TimeoutExpired:
        LOGGER.error(
            "MinerU 处理超时，准备终止：task=%s pid=%d timeout=%ds",
            task_label,
            process.pid,
            timeout,
        )
        process.kill()
        process.wait(timeout=10)
        raise
    finally:
        relay_thread.join(timeout=5)
        if relay_thread.is_alive():
            LOGGER.warning("MinerU 输出读取线程未及时结束：task=%s pid=%d", task_label, process.pid)
        elif process.stdout is not None:
            process.stdout.close()

    LOGGER.info(
        "MinerU CLI 已结束：task=%s pid=%d exit_code=%d elapsed=%.1fs",
        task_label,
        process.pid,
        return_code,
        time.perf_counter() - started,
    )
    return return_code, "\n".join(output_tail)


def _stale_api_failure(return_code: int, output: str, api_url: str) -> bool:
    """Recognize the broken long-lived Windows pipeline service seen in MinerU 3.4."""
    return bool(
        api_url
        and return_code != 0
        and "[Errno 22] Invalid argument" in output
        and '"status": "failed"' in output
    )


@lru_cache(maxsize=16)
def _read_mineru_cached(
    source: str,
    size: int,
    mtime_ns: int,
    mode: str,
    executable: str | None,
    backend: str,
    method: str,
    api_url: str,
    start_page: int,
    end_page: int,
) -> tuple[MinerUDocument | None, str | None]:
    del size, mtime_ns
    path = Path(source)
    cache_dir = _cache_directory(path, backend, method, start_page, end_page)
    LOGGER.info(
        "PDF 读取器开始：file=%s mode=%s backend=%s method=%s pages=%d-%d api=%s cache=%s",
        path.name,
        mode,
        backend,
        method,
        start_page + 1,
        end_page + 1,
        api_url or "temporary-local-api",
        cache_dir,
    )
    cached = _find_content_list(cache_dir) if cache_dir.is_dir() else None
    if cached is not None:
        try:
            document = load_content_list(cached, path, page_offset=start_page)
            LOGGER.info(
                "MinerU 缓存命中：file=%s content_list=%s pages=%d blocks=%d tables=%d",
                path.name,
                cached,
                document.page_count,
                len(document.blocks),
                len(document.table_blocks()),
            )
            return document, None
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning(
                "MinerU 缓存读取失败，将重新解析：file=%s cache=%s error=%s",
                path.name,
                cached,
                exc,
                exc_info=True,
            )
            if mode == "mineru":
                return None, f"MinerU 缓存读取失败：{exc}"

    if executable is None:
        error = "未找到 MinerU CLI；请设置 FIA_MINERU_COMMAND 指向独立 MinerU 环境中的 mineru.exe。"
        log_method = LOGGER.error if mode == "mineru" else LOGGER.info
        log_method("MinerU 未启用：file=%s reason=%s", path.name, error)
        return None, error if mode == "mineru" else None

    cache_dir.mkdir(parents=True, exist_ok=True)
    # MinerU 3.x 在 Windows API/pipeline 中可能因中文输入名或派生临时路径
    # 触发 OSError(22)。使用 ASCII 暂存名，解析证据仍关联原始 PDF。
    staged_input = cache_dir / f"input_{hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:12]}.pdf"
    if not staged_input.is_file() or staged_input.stat().st_size != path.stat().st_size:
        shutil.copy2(path, staged_input)
    command = [
        executable,
        "-p",
        str(staged_input),
        "-o",
        str(cache_dir),
        "-b",
        backend,
        "-m",
        method,
        "-t",
        "true",
        "-f",
        "false",
        "--image-analysis",
        "false",
        "--start",
        str(start_page),
        "--end",
        str(end_page),
    ]
    if backend == "pipeline":
        command.extend(["-l", os.environ.get("FIA_MINERU_LANGUAGE", "ch")])
    if api_url:
        command.extend(["--api-url", api_url])

    LOGGER.info(
        "MinerU 局部解析开始：file=%s pages=%d-%d page_count=%d executable=%s backend=%s method=%s cache=%s",
        path.name,
        start_page + 1,
        end_page + 1,
        end_page - start_page + 1,
        executable,
        backend,
        method,
        cache_dir,
    )
    LOGGER.info("MinerU 完整命令：file=%s command=%s", path.name, subprocess.list2cmdline(command))
    timeout = _timeout_seconds()
    try:
        return_code, output_tail = _run_logged_command(
            command,
            cwd=cache_dir,
            timeout=timeout,
            task_label=path.name,
        )
        if _stale_api_failure(return_code, output_tail, api_url):
            LOGGER.warning(
                "MinerU 常驻 API 返回 Errno 22，改用本次任务临时本地 API 重试：file=%s api=%s",
                path.name,
                api_url,
            )
            retry_command = command[:-2]
            return_code, output_tail = _run_logged_command(
                retry_command,
                cwd=cache_dir,
                timeout=timeout,
                task_label=f"{path.name}（隔离重试）",
            )
    except subprocess.TimeoutExpired as exc:
        error = f"MinerU 解析超时（{timeout}秒），已回退原解析器：{exc}"
        LOGGER.error("%s file=%s", error, path.name, exc_info=True)
        return None, error
    except (OSError, subprocess.SubprocessError) as exc:
        LOGGER.exception("MinerU 启动失败：file=%s executable=%s", path.name, executable)
        return None, f"MinerU 启动失败，已回退原解析器：{exc}"
    if return_code != 0:
        detail = output_tail.strip()[-4000:]
        LOGGER.error(
            "MinerU 解析失败：file=%s exit_code=%d output_tail=%s",
            path.name,
            return_code,
            detail,
        )
        return None, f"MinerU 解析失败（退出码 {return_code}），已回退原解析器：{detail}"

    content_list = _find_content_list(cache_dir)
    if content_list is None:
        LOGGER.error("MinerU 未生成 content_list.json：file=%s cache=%s", path.name, cache_dir)
        return None, "MinerU 已结束但未生成 content_list.json，已回退原解析器。"
    try:
        document = load_content_list(content_list, path, page_offset=start_page)
        LOGGER.info(
            "MinerU 输出加载完成：file=%s content_list=%s pages=%d blocks=%d tables=%d",
            path.name,
            content_list,
            document.page_count,
            len(document.blocks),
            len(document.table_blocks()),
        )
        return document, None
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        LOGGER.exception("MinerU 输出读取失败：file=%s content_list=%s", path.name, content_list)
        return None, f"MinerU 输出读取失败，已回退原解析器：{exc}"


def read_mineru_document(path: Path) -> tuple[MinerUDocument | None, str | None]:
    """Return cached/local MinerU output when enabled, with a safe fallback error."""
    path = path.resolve()
    mode = _reader_mode()
    if mode == "pdfplumber":
        return None, None
    stat = path.stat()
    backend = os.environ.get("FIA_MINERU_BACKEND", "pipeline").strip() or "pipeline"
    method = os.environ.get("FIA_MINERU_METHOD", "auto").strip() or "auto"
    api_url = os.environ.get("FIA_MINERU_API_URL", "").strip().rstrip("/")
    start_page, end_page, range_reason = _target_page_range(path)
    LOGGER.info(
        "MinerU 页码范围已定位：file=%s pages=%d-%d selected=%d reason=%s",
        path.name,
        start_page + 1,
        end_page + 1,
        end_page - start_page + 1,
        range_reason,
    )
    return _read_mineru_cached(
        str(path),
        stat.st_size,
        stat.st_mtime_ns,
        mode,
        _mineru_executable(),
        backend,
        method,
        api_url,
        start_page,
        end_page,
    )


def suggested_pdf_worker_limit(default: int = 4) -> int:
    """Avoid launching several memory-heavy local MinerU jobs by default."""
    mode = _reader_mode()
    if mode == "pdfplumber" or (mode == "auto" and _mineru_executable() is None):
        return default
    try:
        configured = int(os.environ.get("FIA_MINERU_MAX_WORKERS", "1"))
    except ValueError:
        configured = 1
    return max(1, min(default, configured))
