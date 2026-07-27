"""Run one PDF through the exact local MinerU integration with a dedicated log."""

from __future__ import annotations

import argparse
import importlib.metadata
import logging
import os
import platform
import sys
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from fia.logging_config import configure_logging
from fia.mineru_reader import _read_mineru_cached, _target_page_range, read_mineru_document
from run_app_with_mineru import (
    API_HOST,
    _api_health,
    _available_api_port,
    _configure_environment,
    _start_api,
    _stop_api,
    _wait_for_api,
)


LOGGER = logging.getLogger("mineru.diagnostic")


def _version(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def run(pdf_path: Path) -> Path:
    configure_logging(PROJECT_ROOT)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = PROJECT_ROOT / "logs" / f"mineru_diagnostic_{pdf_path.stem}_{stamp}.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s.%(msecs)03d | %(levelname)s | pid=%(process)d thread=%(threadName)s | "
        "%(name)s | %(filename)s:%(lineno)d | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    logging.getLogger().addHandler(handler)

    owned_api = None
    try:
        pdf_path = pdf_path.resolve()
        stat = pdf_path.stat()
        LOGGER.info("DIAG phase=environment project=%s pdf=%s size=%d", PROJECT_ROOT, pdf_path, stat.st_size)
        LOGGER.info(
            "DIAG phase=versions os=%s python=%s mineru=%s pdfplumber=%s pypdf=%s",
            platform.platform(),
            sys.version.replace("\n", " "),
            _version("mineru"),
            _version("pdfplumber"),
            _version("pypdf"),
        )

        port = _available_api_port()
        api_url = f"http://{API_HOST}:{port}"
        api_command, config_path = _configure_environment(api_url)
        diagnostic_root = PROJECT_ROOT / "data" / "working" / "mineru-diagnostics" / stamp
        os.environ["FIA_MINERU_CACHE_DIR"] = str(diagnostic_root / "cache")
        os.environ["MINERU_API_OUTPUT_ROOT"] = str(diagnostic_root / "api")
        LOGGER.info(
            "DIAG phase=configuration api_url=%s api_command=%s config=%s backend=%s "
            "method=%s model_source=%s cache=%s api_output=%s",
            api_url,
            api_command,
            config_path,
            os.environ.get("FIA_MINERU_BACKEND"),
            os.environ.get("FIA_MINERU_METHOD"),
            os.environ.get("MINERU_MODEL_SOURCE"),
            os.environ["FIA_MINERU_CACHE_DIR"],
            os.environ["MINERU_API_OUTPUT_ROOT"],
        )

        start_page, end_page, reason = _target_page_range(pdf_path)
        LOGGER.info(
            "DIAG phase=page-selection start_zero_based=%d end_zero_based=%d "
            "pages_one_based=%d-%d count=%d reason=%s",
            start_page,
            end_page,
            start_page + 1,
            end_page + 1,
            end_page - start_page + 1,
            reason,
        )

        owned_api = _start_api(api_command, api_url, port)
        health = _wait_for_api(owned_api, api_url)
        LOGGER.info("DIAG phase=api-ready health=%s", health)

        _read_mineru_cached.cache_clear()
        document, error = read_mineru_document(pdf_path)
        if error or document is None:
            raise RuntimeError(error or "MinerU returned no document")
        LOGGER.info(
            "DIAG phase=result status=success content_list=%s pages=%d blocks=%d tables=%d api_health=%s",
            document.content_list_path,
            document.page_count,
            len(document.blocks),
            len(document.table_blocks()),
            _api_health(api_url),
        )
        return log_path
    except Exception:
        LOGGER.exception("DIAG phase=failure status=failed")
        raise
    finally:
        if owned_api is not None:
            _stop_api(owned_api)
        LOGGER.info("DIAG phase=cleanup status=complete log=%s", log_path)
        handler.flush()
        logging.getLogger().removeHandler(handler)
        handler.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    try:
        log_path = run(args.pdf)
    except Exception as exc:
        print(f"MinerU diagnostic failed: {exc}", file=sys.stderr)
        return 1
    print(log_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
