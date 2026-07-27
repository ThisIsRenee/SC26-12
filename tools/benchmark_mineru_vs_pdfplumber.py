"""Cold-download A/B benchmark for MinerU versus pdfplumber."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT_ROOT), str(PROJECT_ROOT / "src")]

from fia.cninfo import CninfoAnnualReportClient
from fia.logging_config import configure_logging
from fia.mineru_reader import _read_mineru_cached
from fia.service import AnalysisService
from run_app_with_mineru import (
    API_HOST,
    _available_api_port,
    _configure_environment,
    _start_api,
    _stop_api,
    _wait_for_api,
)


LOGGER = logging.getLogger("benchmark.mineru_vs_pdfplumber")
STOCK_CODE = os.getenv("FIA_BENCH_STOCK_CODE", "002345").strip()
REPORT_TYPE = os.getenv("FIA_BENCH_REPORT_TYPE", "Q1").strip().upper()
TARGET_YEAR = int(os.getenv("FIA_BENCH_TARGET_YEAR", "2026"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cells(result: dict[str, Any]) -> dict[tuple[str, int], dict[str, Any]]:
    output: dict[tuple[str, int], dict[str, Any]] = {}
    for metric in result.get("metrics") or []:
        for year_text, entry in (metric.get("values") or {}).items():
            if entry.get("value") is not None:
                output[(metric["metric_id"], int(year_text))] = entry
    return output


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    quality = result["quality"]
    extracted = cells(result)
    methods = Counter(
        entry.get("evidence", {}).get("extraction_method", "unknown")
        for entry in extracted.values()
    )
    return {
        "expected_cells": quality["expected_cells"],
        "found_cells": quality["found_cells"],
        "completeness": quality["completeness"],
        "extracted_cells": quality["extracted_cells"],
        "validation_issue_count": quality["validation_issue_count"],
        "blocked_cells": quality["blocked_cells"],
        "warning_count": len(quality["warnings"]),
        "methods": dict(methods),
        "database": result.get("database"),
    }


def run_analysis(paths: list[Path], result_dir: Path, mode: str) -> tuple[dict[str, Any], float]:
    os.environ["FIA_PDF_READER"] = mode
    os.environ["FIA_MINERU_CACHE_DIR"] = str(result_dir / "mineru-cache")
    os.environ["FIA_DATABASE_URL"] = f"sqlite:///{(result_dir / 'benchmark.db').as_posix()}"
    _read_mineru_cached.cache_clear()
    started = time.perf_counter()
    result = AnalysisService(result_dir).analyze_paths(paths, report_type=REPORT_TYPE)
    return result, time.perf_counter() - started


def markdown(report: dict[str, Any]) -> str:
    a = report["mineru"]
    b = report["pdfplumber"]
    comparison = report["comparison"]
    lines = [
        f"# {STOCK_CODE} {REPORT_TYPE}：MinerU 与 pdfplumber 冷启动对比",
        "",
        f"测试时间：{report['created_at']}",
        "",
        "两组均从空下载状态开始；A组完成后删除其PDF，B组重新从巨潮下载。",
        "",
        "| 指标 | MinerU | pdfplumber |",
        "|---|---:|---:|",
        f"| 下载文件数 | {a['download_count']} | {b['download_count']} |",
        f"| 下载耗时（秒） | {a['download_seconds']:.2f} | {b['download_seconds']:.2f} |",
        f"| 解析耗时（秒） | {a['analysis_seconds']:.2f} | {b['analysis_seconds']:.2f} |",
        f"| 总耗时（秒） | {a['total_seconds']:.2f} | {b['total_seconds']:.2f} |",
        f"| 目标单元格覆盖 | {a['summary']['found_cells']}/{a['summary']['expected_cells']} ({a['summary']['completeness']:.1%}) | {b['summary']['found_cells']}/{b['summary']['expected_cells']} ({b['summary']['completeness']:.1%}) |",
        f"| 全部候选单元格 | {a['summary']['extracted_cells']} | {b['summary']['extracted_cells']} |",
        f"| 校验问题数 | {a['summary']['validation_issue_count']} | {b['summary']['validation_issue_count']} |",
        f"| 阻断/待复核单元格 | {a['summary']['blocked_cells']} | {b['summary']['blocked_cells']} |",
        f"| 警告数 | {a['summary']['warning_count']} | {b['summary']['warning_count']} |",
        f"| 最终证据方法 | `{a['summary']['methods']}` | `{b['summary']['methods']}` |",
        "",
        "## 可验证的准确性指标",
        "",
        f"- 两轮下载文件SHA-256完全一致：{comparison['downloads_identical']}。",
        f"- 两组共同得到的单元格：{comparison['common_cells']}。",
        f"- 共同单元格数值完全一致：{comparison['equal_cells']}。",
        f"- 共同单元格一致率：{comparison['agreement_rate']:.2%}。",
        f"- 仅MinerU组得到：{comparison['mineru_only_cells']}；仅pdfplumber组得到：{comparison['pdfplumber_only_cells']}。",
        "",
        "说明：一致率、覆盖率和质量规则只能衡量可复核性，不能单独替代人工真值。差异项如下。",
        "",
        "| 指标 | 年份 | MinerU值 | pdfplumber值 | MinerU证据 | pdfplumber证据 |",
        "|---|---:|---:|---:|---|---|",
    ]
    for item in comparison["differences"]:
        lines.append(
            f"| {item['metric_id']} | {item['year']} | {item.get('mineru_value', '—')} | "
            f"{item.get('pdfplumber_value', '—')} | {item.get('mineru_evidence', '—')} | "
            f"{item.get('pdfplumber_evidence', '—')} |"
        )
    if not comparison["differences"]:
        lines.append("| — | — | 无差异 | 无差异 | — | — |")
    return "\n".join(lines) + "\n"


def main() -> int:
    configure_logging(PROJECT_ROOT)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    root = PROJECT_ROOT / "data" / "working" / "benchmarks" / f"002345_Q1_{stamp}"
    archive_root = root / "downloads"
    root.mkdir(parents=True)
    log_path = PROJECT_ROOT / "logs" / f"benchmark_002345_Q1_{stamp}.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
    logging.getLogger().addHandler(handler)
    client = CninfoAnnualReportClient(timeout=60)
    owned_api = None
    try:
        LOGGER.info("BENCH phase=A-download mode=mineru root=%s", root)
        start = time.perf_counter()
        paths_a, manifest_a = client.fetch_and_archive(
            STOCK_CODE, archive_root, target_year=TARGET_YEAR, report_type=REPORT_TYPE
        )
        download_a = time.perf_counter() - start
        hashes_a = {path.name: sha256(path) for path in paths_a}

        port = _available_api_port()
        api_url = f"http://{API_HOST}:{port}"
        command, _ = _configure_environment(api_url)
        os.environ["FIA_PDF_READER"] = "mineru"
        owned_api = _start_api(command, api_url, port)
        _wait_for_api(owned_api, api_url)
        LOGGER.info("BENCH phase=A-analysis files=%d api=%s", len(paths_a), api_url)
        result_a, analysis_a = run_analysis(paths_a, root / "mineru", "mineru")
        _stop_api(owned_api)
        owned_api = None

        # Explicitly requested cold second run: remove only the five PDFs just
        # downloaded inside this benchmark's isolated archive directory.
        for path in paths_a:
            resolved = path.resolve()
            if archive_root.resolve() not in resolved.parents:
                raise RuntimeError(f"Refusing to delete outside benchmark archive: {resolved}")
            resolved.unlink()
            LOGGER.info("BENCH phase=between-runs deleted=%s", resolved)

        LOGGER.info("BENCH phase=B-download mode=pdfplumber")
        start = time.perf_counter()
        paths_b, manifest_b = client.fetch_and_archive(
            STOCK_CODE, archive_root, target_year=TARGET_YEAR, report_type=REPORT_TYPE
        )
        download_b = time.perf_counter() - start
        hashes_b = {path.name: sha256(path) for path in paths_b}
        LOGGER.info("BENCH phase=B-analysis files=%d", len(paths_b))
        result_b, analysis_b = run_analysis(paths_b, root / "pdfplumber", "pdfplumber")

        cells_a, cells_b = cells(result_a), cells(result_b)
        common = set(cells_a) & set(cells_b)
        equal = {key for key in common if cells_a[key]["value"] == cells_b[key]["value"]}
        differing_keys = sorted((set(cells_a) | set(cells_b)) - equal)
        differences = []
        for metric_id, year in differing_keys:
            left, right = cells_a.get((metric_id, year)), cells_b.get((metric_id, year))
            differences.append({
                "metric_id": metric_id,
                "year": year,
                "mineru_value": left.get("value") if left else None,
                "pdfplumber_value": right.get("value") if right else None,
                "mineru_evidence": (
                    f"{left['evidence']['file_name']} p.{left['evidence']['page_number']} "
                    f"{left['evidence']['row_label']} [{left['evidence']['extraction_method']}]"
                    if left else None
                ),
                "pdfplumber_evidence": (
                    f"{right['evidence']['file_name']} p.{right['evidence']['page_number']} "
                    f"{right['evidence']['row_label']} [{right['evidence']['extraction_method']}]"
                    if right else None
                ),
            })
        report = {
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "stock_code": STOCK_CODE,
            "report_type": REPORT_TYPE,
            "target_year": TARGET_YEAR,
            "mineru": {
                "download_count": len(paths_a), "download_seconds": download_a,
                "analysis_seconds": analysis_a, "total_seconds": download_a + analysis_a,
                "hashes": hashes_a, "manifest": manifest_a, "summary": summarize(result_a),
            },
            "pdfplumber": {
                "download_count": len(paths_b), "download_seconds": download_b,
                "analysis_seconds": analysis_b, "total_seconds": download_b + analysis_b,
                "hashes": hashes_b, "manifest": manifest_b, "summary": summarize(result_b),
            },
            "comparison": {
                "downloads_identical": hashes_a == hashes_b,
                "common_cells": len(common), "equal_cells": len(equal),
                "agreement_rate": len(equal) / len(common) if common else 0,
                "mineru_only_cells": len(set(cells_a) - set(cells_b)),
                "pdfplumber_only_cells": len(set(cells_b) - set(cells_a)),
                "differences": differences,
            },
            "artifacts": {"root": str(root), "log": str(log_path)},
        }
        json_path = root / "benchmark.json"
        md_path = root / "benchmark.md"
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(markdown(report), encoding="utf-8")
        print(md_path)
        return 0
    finally:
        if owned_api is not None:
            _stop_api(owned_api)
        handler.flush()
        logging.getLogger().removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
