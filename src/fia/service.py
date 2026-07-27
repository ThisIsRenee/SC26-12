from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Iterable

from .config import METRIC_BY_ID, SUPPORTED_YEAR_MAX, SUPPORTED_YEAR_MIN
from .database import FinancialRepository
from .excel_export import export_standardized_workbook, verify_standardized_workbook
from .mineru_reader import suggested_pdf_worker_limit
from .models import Candidate, SourceDocument, decimal_text
from .parser import choose_candidates, extract_document_candidates, inspect_document
from .quality import ValidationIssue, validate_financials


LOGGER = logging.getLogger(__name__)
DISPLAY_ORDER = (
    "revenue",
    "profit_total",
    "net_profit",
    "deducted_net_profit",
    "operating_cash_flow",
    "net_assets",
    "total_assets",
    "share_capital",
    "basic_eps",
    "diluted_eps",
    "deducted_eps",
    "roe",
    "deducted_roe",
)


def _process_path(path: Path) -> tuple[SourceDocument, list[Candidate]]:
    started = time.perf_counter()
    LOGGER.info("单份 PDF 开始处理：file=%s path=%s", path.name, path)
    try:
        document = inspect_document(path)
        LOGGER.info(
            "PDF 元数据检查完成：file=%s company=%s year=%s pages=%s annual=%s warnings=%d",
            path.name,
            document.company_name,
            document.report_year,
            document.page_count,
            document.annual_report,
            len(document.warnings),
        )
        extracted = extract_document_candidates(document) if document.annual_report else []
    except Exception:
        LOGGER.exception(
            "单份 PDF 处理失败：file=%s elapsed=%.1fs",
            path.name,
            time.perf_counter() - started,
        )
        raise
    LOGGER.info(
        "单份 PDF 处理完成：file=%s candidates=%d warnings=%d elapsed=%.1fs",
        path.name,
        len(extracted),
        len(document.warnings),
        time.perf_counter() - started,
    )
    return document, extracted


def _quantize(value: Decimal, digits: str = "0.01") -> Decimal:
    return value.quantize(Decimal(digits), rounding=ROUND_HALF_UP)


def _display_value(value: Decimal, kind: str) -> str:
    if kind == "amount":
        converted = _quantize(value / Decimal("100000000"))
        return f"{converted:,.2f} 亿元"
    if kind == "eps":
        return f"{_quantize(value):,.2f} 元/股"
    return f"{_quantize(value):,.2f}%"


def _change(current: Candidate, previous: Candidate | None, kind: str) -> tuple[str | None, str, bool, str]:
    if previous is None:
        return None, "—", False, "缺少上年同口径基数"
    if kind == "percent":
        value = current.value - previous.value
        sign = "+" if value > 0 else ""
        return decimal_text(value), f"{sign}{_quantize(value):.2f} 个百分点", True, ""
    if previous.value == 0:
        return None, "—", False, "上年值为0，无法计算同比"
    value = (current.value - previous.value) / abs(previous.value) * Decimal("100")
    sign = "+" if value > 0 else ""
    reason = "本期与上期数值跨零，同比仅供参考" if current.value * previous.value < 0 else ""
    return decimal_text(value), f"{sign}{_quantize(value):.2f}%", True, reason


def _alternative_payload(candidate: Candidate) -> dict[str, Any]:
    return {
        "value": decimal_text(candidate.value),
        "raw_value": candidate.raw_value,
        "report_year": candidate.report_year,
        "restatement_status": candidate.restatement_status,
        "source_section": candidate.evidence.section,
        "file_name": candidate.evidence.file_name,
        "page_number": candidate.evidence.page_number,
    }


class AnalysisService:
    def __init__(self, result_dir: Path):
        self.result_dir = result_dir
        self.result_dir.mkdir(parents=True, exist_ok=True)

    def analyze_paths(
        self,
        paths: Iterable[Path],
        progress: Callable[[dict[str, Any]], None] | None = None,
        report_type: str = "FY",
    ) -> dict[str, Any]:
        resolved_paths = sorted({Path(item).resolve() for item in paths}, key=lambda item: item.name)
        started = time.perf_counter()
        LOGGER.info("PDF 分析开始：files=%d paths=%s", len(resolved_paths), [str(path) for path in resolved_paths])
        documents: list[SourceDocument] = []
        candidates: list[Candidate] = []

        def report_progress(current: int, message: str, **extra: Any) -> None:
            if progress is not None:
                progress(
                    {
                        "stage": "pdf_analysis",
                        "current": current,
                        "total": len(resolved_paths),
                        "percent": round(current / len(resolved_paths) * 100) if resolved_paths else 100,
                        "message": message,
                        **extra,
                    }
                )

        report_progress(0, f"已取得 {len(resolved_paths)} 份年报，准备定位财务摘要页")

        worker_count = min(
            suggested_pdf_worker_limit(),
            max(1, len(resolved_paths)),
        )
        if worker_count == 1:
            LOGGER.info(
                "PDF 将顺序处理：files=%d worker_count=1（MinerU 单并发模式）",
                len(resolved_paths),
            )
            processed = []
            for index, path in enumerate(resolved_paths, start=1):
                report_progress(
                    index - 1,
                    f"正在处理第 {index}/{len(resolved_paths)} 份年报：{path.name}",
                    file_name=path.name,
                    report_index=index,
                )
                LOGGER.info(
                    "PDF 顺序处理进度：current=%d total=%d file=%s",
                    index,
                    len(resolved_paths),
                    path.name,
                )
                processed.append(_process_path(path))
                report_progress(
                    index,
                    f"已完成第 {index}/{len(resolved_paths)} 份年报：{path.name}",
                    file_name=path.name,
                    report_index=index,
                )
        else:
            LOGGER.info(
                "PDF 将并行处理：files=%d worker_count=%d",
                len(resolved_paths),
                worker_count,
            )
            with ProcessPoolExecutor(max_workers=worker_count) as executor:
                processed = list(executor.map(_process_path, resolved_paths))
            report_progress(len(resolved_paths), f"已完成 {len(resolved_paths)} 份年报解析")
        for document, extracted in processed:
            documents.append(document)
            candidates.extend(extracted)
            LOGGER.info(
                "PDF 解析完成：file=%s company=%s report_year=%s pages=%s annual=%s candidates=%d warnings=%d",
                document.file_name,
                document.company_name,
                document.report_year,
                document.page_count,
                document.annual_report,
                len(extracted),
                len(document.warnings),
            )

        selected, grouped = choose_candidates(candidates)
        validation_issues = validate_financials(selected, grouped)
        blocked_keys = {
            (issue.metric_id, issue.fiscal_year)
            for issue in validation_issues
            if issue.blocks_output and issue.metric_id is not None and issue.fiscal_year is not None
        }
        report_years = sorted(
            {
                document.report_year
                for document in documents
                if SUPPORTED_YEAR_MIN <= document.report_year <= SUPPORTED_YEAR_MAX
            }
        )
        latest_report_year = max(report_years) if report_years else 0
        latest_main_candidates = sorted(
            (
                item for item in candidates
                if item.report_year == latest_report_year
                and item.source_priority >= 100
                and "主要" in item.evidence.section
            ),
            key=lambda item: (
                item.evidence.page_number,
                item.evidence.table_index if item.evidence.table_index is not None else 999,
                item.evidence.row_index if item.evidence.row_index is not None else 999,
            ),
        )
        display_order: list[str] = []
        for item in latest_main_candidates:
            if item.metric_id not in display_order:
                display_order.append(item.metric_id)
        if not display_order:
            display_order = list(DISPLAY_ORDER)
        company_counts = Counter(document.company_name for document in documents if document.company_name)
        company_name = company_counts.most_common(1)[0][0] if company_counts else "未知公司"

        warnings: list[str] = []
        company_keys = {
            re.sub(
                r"(?:股份有限公司|有限责任公司|有限公司)$",
                "",
                re.sub(r"[（(]控股[）)]", "", company.replace(" ", "")),
            )
            for company in company_counts
        }
        if len(company_keys) > 1:
            raise ValueError("检测到多家公司年报，请一次只选择同一家公司的文件。")
        for document in documents:
            warnings.extend(f"{document.file_name}：{item}" for item in document.warnings)
        warnings.extend(issue.message for issue in validation_issues)

        metrics_payload: list[dict[str, Any]] = []
        evidence_index: list[dict[str, Any]] = []
        found_cells = 0
        adjustment_records: list[dict[str, Any]] = []
        for metric_id in display_order:
            definition = METRIC_BY_ID[metric_id]
            values: dict[str, Any] = {}
            for year in report_years:
                candidate = selected.get((metric_id, year))
                if candidate is None:
                    values[str(year)] = {
                        "year": year,
                        "status": "missing",
                        "display_value": "未披露",
                        "change_display": "—",
                        "comparable": False,
                        "reason": "在指定摘要表及允许的补充来源中未可靠定位",
                    }
                    continue
                found_cells += 1
                previous = selected.get((metric_id, year - 1))
                cell_issues = [
                    issue
                    for issue in validation_issues
                    if issue.metric_id == metric_id and issue.fiscal_year == year
                ]
                blocked = (metric_id, year) in blocked_keys
                change_value, change_display, comparable, reason = _change(
                    candidate, previous, definition.kind
                )
                if comparable and (blocked or (metric_id, year - 1) in blocked_keys):
                    review_note = "基于待复核的本年/上年绝对值计算"
                    reason = f"{review_note}；{reason}" if reason else review_note
                options = sorted(grouped[(metric_id, year)], key=lambda item: item.score, reverse=True)
                unique_values = {item.value for item in options}
                supporting_reports = {
                    item.report_year
                    for item in options
                    if item.value == candidate.value
                }
                confidence = Decimal("0.99") if len(supporting_reports) >= 2 else Decimal("0.95")
                if any(issue.severity == "warning" for issue in cell_issues):
                    confidence -= Decimal("0.10")
                if blocked:
                    confidence = min(confidence, Decimal("0.50"))
                has_restatement = any(item.restatement_status == "adjusted" for item in options)
                if len(unique_values) > 1 and not has_restatement:
                    warnings.append(f"{definition.short_label}{year}年存在跨报告差异，已选择优先级最高证据。")
                evidence = candidate.evidence.to_dict()
                evidence_is_same_year = candidate.evidence.report_year == year
                evidence_index.append(
                    {
                        "metric_id": metric_id,
                        "fiscal_year": year,
                        "value": decimal_text(candidate.value),
                        "evidence": evidence,
                    }
                )
                values[str(year)] = {
                    "year": year,
                    "status": "needs_review" if blocked else "ok",
                    "value": decimal_text(candidate.value),
                    "raw_value": candidate.raw_value,
                    "display_value": _display_value(candidate.value, definition.kind),
                    "normalized_unit": candidate.normalized_unit,
                    "source_unit": candidate.source_unit,
                    "change_value": change_value,
                    "change_display": change_display,
                    "change_kind": "percentage_point" if definition.kind == "percent" else "relative_percent",
                    "change_calculated": comparable,
                    "change_basis": (
                        "本年与上年绝对值之差（百分点）"
                        if comparable and definition.kind == "percent"
                        else "依据本年与上年绝对值计算同比"
                        if comparable
                        else None
                    ),
                    "comparable": comparable,
                    "reason": reason,
                    "restatement_status": candidate.restatement_status,
                    "is_fallback": candidate.source_priority < 100,
                    "confidence": float(confidence),
                    "validation": [
                        {
                            "rule_code": issue.rule_code,
                            "severity": issue.severity,
                            "message": issue.message,
                            "blocks_output": issue.blocks_output,
                        }
                        for issue in cell_issues
                    ],
                    "evidence_report_year": candidate.evidence.report_year,
                    "evidence_is_same_year": evidence_is_same_year,
                    "evidence": evidence,
                    "alternatives": [_alternative_payload(item) for item in options[1:]],
                }
                if candidate.restatement_status == "adjusted" and candidate.report_year > year:
                    original = next(
                        (item for item in options if item.report_year == year and item.restatement_status == "current"),
                        None,
                    )
                    adjustment_records.append({
                        "metric_id": metric_id, "metric_label": definition.label, "fiscal_year": year,
                        "original_value": decimal_text(original.value) if original else None,
                        "adjusted_value": decimal_text(candidate.value),
                        "original_file": original.evidence.file_name if original else None,
                        "adjustment_file": candidate.evidence.file_name,
                        "adjustment_report_year": candidate.report_year,
                        "page_number": candidate.evidence.page_number,
                        "column_label": candidate.evidence.column_label,
                        "value_changed": original is None or original.value != candidate.value,
                    })
            metrics_payload.append(
                {
                    "metric_id": metric_id,
                    "label": definition.label,
                    "short_label": definition.short_label,
                    "kind": definition.kind,
                    "display_unit": "亿元" if definition.kind == "amount" else "元/股" if definition.kind == "eps" else "%",
                    "values": values,
                }
            )

        kind = str(report_type or "FY").strip().upper()
        # 季报法定模板通常不要求披露“扣非基本每股收益”和“扣非ROE”。
        # 它们仍会在存在时提取，但不再把未披露误计为解析失败。
        not_required = {"deducted_eps", "deducted_roe"} if kind in {"Q1", "Q3"} else set()
        expected_metric_ids = [item for item in display_order if item not in not_required]
        expected_cells = len(expected_metric_ids) * len(report_years)
        quality_found_cells = sum(
            1
            for metric_id in expected_metric_ids
            for year in report_years
            if (metric_id, year) in selected
        )
        stock_code = next(
            (
                match.group(1)
                for document in documents
                if (match := re.match(r"^(\d{6})_", document.file_name))
            ),
            "unknown",
        )
        database_info: dict[str, Any]
        report_progress(
            len(resolved_paths),
            "正在将 PDF 提取数据写入 SQL 可信数据层",
            stage="sql_persisting",
        )
        try:
            repository = FinancialRepository(self.result_dir)
            try:
                run_id = repository.persist(
                    company_name,
                    documents,
                    candidates,
                    selected,
                    validation_issues,
                    stock_code=stock_code,
                    report_type=kind,
                )
                database_info = {
                    "status": "ok",
                    "engine": repository.engine.dialect.name,
                    "url": repository.safe_url,
                    "analysis_run_id": run_id,
                    "transaction": "committed",
                    "counts": {
                        "documents": len(documents),
                        "extraction_runs": len({
                            (item.evidence.file_id, item.evidence.extraction_method)
                            for item in candidates
                        }),
                        "extracted_cells": len(candidates),
                        "metric_candidates": len(candidates),
                        "canonical_metrics": sum(
                            1 for (_, year) in selected if year in report_years
                        ),
                        "validation_results": len(validation_issues),
                        "catalog_reports": len(documents),
                    },
                    "stages": [
                        {"label": "PDF 表格与单元格提取", "status": "completed"},
                        {"label": "原始单元格及候选值写入 SQL", "status": "completed"},
                        {"label": "跨报告共识与质量校验", "status": "completed"},
                        {"label": "标准化指标写入 SQL", "status": "completed"},
                        {"label": "SQL 事务提交", "status": "completed"},
                    ],
                }
                report_progress(
                    len(resolved_paths),
                    f"SQL 持久化完成：{len(candidates)} 个提取单元格，批次 {run_id[:8]}",
                    stage="sql_committed",
                    analysis_run_id=run_id,
                )
            finally:
                repository.engine.dispose()
        except Exception as exc:
            LOGGER.exception("可信数据层写入失败，继续生成兼容 JSON 结果")
            message = f"可信数据层写入失败：{type(exc).__name__}: {exc}"
            warnings.append(message)
            database_info = {
                "status": "error",
                "transaction": "rolled_back",
                "error": message,
                "stages": [{"label": "SQL 事务提交", "status": "failed"}],
            }
        result = {
            "schema_version": "2.0",
            "stock_code": stock_code,
            "company_name": company_name,
            "years": report_years,
            "latest_year": max(report_years) if report_years else None,
            "accounting_scope": "合并口径",
            "value_policy": "cross_report_consensus_with_validation",
            "display_metric_source": "latest_report_primary_table",
            "display_metric_ids": display_order,
            "adjustment_records": adjustment_records,
            "database": database_info,
            "metrics": metrics_payload,
            "documents": [
                {
                    **asdict(document),
                    "path": str(document.path),
                    "pdf_url": f"/api/files/{document.file_id}",
                }
                for document in documents
            ],
            "quality": {
                "expected_cells": expected_cells,
                "found_cells": quality_found_cells,
                "extracted_cells": found_cells,
                "completeness": round(quality_found_cells / expected_cells, 4) if expected_cells else 0,
                "not_required_metrics": sorted(not_required),
                "warnings": list(dict.fromkeys(warnings)),
                "validation_issue_count": len(validation_issues),
                "blocked_cells": len(blocked_keys),
            },
        }
        result["report_type"] = kind
        self._write_artifacts(result, evidence_index, documents, kind)
        report_progress(len(resolved_paths), "五年财务指标已汇总，正在返回结果", stage="completed")
        LOGGER.info(
            "PDF 分析完成：company=%s years=%s candidates=%d cells=%d/%d warnings=%d elapsed=%.3fs",
            company_name,
            report_years,
            len(candidates),
            found_cells,
            expected_cells,
            len(result["quality"]["warnings"]),
            time.perf_counter() - started,
        )
        return result

    def _write_artifacts(
        self,
        result: dict[str, Any],
        evidence_index: list[dict[str, Any]],
        documents: list[SourceDocument],
        report_type: str = "FY",
    ) -> None:
        viewer_manifest = {
            "schema_version": "1.0",
            "files": [
                {
                    "file_id": document.file_id,
                    "file_name": document.file_name,
                    "report_year": document.report_year,
                    "page_count": document.page_count,
                    "pdf_url": f"/api/files/{document.file_id}",
                }
                for document in documents
            ],
        }
        payloads = {
            "normalized_financials.json": result,
            "pdf_highlights.json": evidence_index,
            "viewer_manifest.json": viewer_manifest,
        }
        for file_name, payload in payloads.items():
            target = self.result_dir / file_name
            target.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            LOGGER.info("结果文件已写入：file=%s", target)
        kind = str(report_type or "FY").strip().upper()
        workbook_path = self.result_dir / f"{result.get('stock_code') or 'unknown'}_{kind}_FIA_results.xlsx"
        export_standardized_workbook(result, workbook_path)
        verify_standardized_workbook(workbook_path)
        LOGGER.info("Excel 结果文件已写入并验证：file=%s", workbook_path)
