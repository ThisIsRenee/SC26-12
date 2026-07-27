from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill, Side, Border
from openpyxl.utils import get_column_letter


NAVY, BLUE, PALE_BLUE = "17365D", "1F4E78", "D9EAF7"
GRAY, GREEN, YELLOW, RED = "F2F4F7", "E2F0D9", "FFF2CC", "FCE4D6"
WHITE, TEXT = "FFFFFF", "1F2937"


def _number(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def _title(ws, last_column: int, text: str) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_column)
    cell = ws.cell(1, 1, text)
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.font = Font(name="Microsoft YaHei", size=16, bold=True, color=WHITE)
    cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 30


def _header(ws, row: int, count: int) -> None:
    for cell in ws[row][:count]:
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.font = Font(name="Microsoft YaHei", bold=True, color=WHITE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(bottom=Side(style="medium", color=NAVY))


def _widths(ws, values: list[float]) -> None:
    for column, width in enumerate(values, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width


def _standardized_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    ws = workbook.active
    ws.title = "标准化指标"
    ws.sheet_view.showGridLines = False
    years = [int(year) for year in result.get("years", [])]
    _title(ws, 3 + len(years), f"{result.get('company_name') or '公司'} 标准化财务指标")
    metadata = [
        ("会计口径", result.get("accounting_scope", "")),
        ("覆盖年度", "、".join(map(str, years))),
        ("数据策略", result.get("value_policy", "")),
        ("导出时间", datetime.now().replace(microsecond=0)),
    ]
    for row, (label, value) in enumerate(metadata, start=2):
        ws.cell(row, 1, label).font = Font(name="Microsoft YaHei", bold=True, color=NAVY)
        ws.cell(row, 2, value)
    ws.cell(5, 2).number_format = "yyyy-mm-dd hh:mm:ss"
    headers = ["指标代码", "指标名称", "单位", *years]
    for column, value in enumerate(headers, start=1):
        ws.cell(7, column, value)
    _header(ws, 7, len(headers))
    for row, metric in enumerate(result.get("metrics", []), start=8):
        kind = metric.get("kind")
        for column, value in enumerate(
            [metric.get("metric_id"), metric.get("label"), metric.get("display_unit")], start=1
        ):
            ws.cell(row, column, value)
        for column, year in enumerate(years, start=4):
            payload = (metric.get("values") or {}).get(str(year)) or {}
            value = _number(payload.get("value"))
            if value is not None and kind == "amount":
                value /= 100_000_000
            elif value is not None and kind == "percent":
                value /= 100
            cell = ws.cell(row, column, value)
            cell.number_format = (
                '#,##0.00;[Red](#,##0.00);-' if kind == "amount"
                else '0.0000;[Red](0.0000);-' if kind == "eps"
                else '0.00%;[Red](0.00%);-'
            )
            if payload.get("status") != "ok":
                cell.fill = PatternFill("solid", fgColor=YELLOW if value is not None else RED)
        if row % 2 == 0:
            for cell in ws[row]:
                if cell.fill.fill_type is None:
                    cell.fill = PatternFill("solid", fgColor=GRAY)
        for cell in ws[row]:
            cell.font = Font(name="Microsoft YaHei", size=10, color=TEXT)
            cell.alignment = Alignment(vertical="center", wrap_text=cell.column == 2)
    last_row = 7 + len(result.get("metrics", []))
    ws.auto_filter.ref = f"A7:{get_column_letter(len(headers))}{last_row}"
    ws.freeze_panes = "D8"
    _widths(ws, [24, 44, 12, *([16] * len(years))])


def _evidence_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    ws = workbook.create_sheet("证据明细")
    ws.sheet_view.showGridLines = False
    headers = [
        "指标代码", "指标名称", "年度", "状态", "标准化数值", "标准化单位", "原始数值",
        "来源单位", "置信度", "报告文件", "报告年度", "PDF页码", "章节/表格",
        "原始行标签", "原始列标签", "提取方法", "校验说明",
    ]
    _title(ws, len(headers), f"{result.get('company_name') or '公司'} 指标证据明细")
    for column, value in enumerate(headers, start=1):
        ws.cell(3, column, value)
    _header(ws, 3, len(headers))
    row = 4
    for metric in result.get("metrics", []):
        for year in result.get("years", []):
            payload = (metric.get("values") or {}).get(str(year)) or {}
            evidence = payload.get("evidence") or {}
            values = [
                metric.get("metric_id"), metric.get("label"), int(year), payload.get("status", "missing"),
                _number(payload.get("value")), payload.get("normalized_unit") or metric.get("display_unit"),
                payload.get("raw_value"), payload.get("source_unit"), _number(payload.get("confidence")),
                evidence.get("file_name"), evidence.get("report_year"), evidence.get("page_number"),
                evidence.get("section"), evidence.get("row_label"), evidence.get("column_label"),
                evidence.get("extraction_method"),
                "；".join(item.get("message", "") for item in payload.get("validation") or []),
            ]
            for column, value in enumerate(values, start=1):
                ws.cell(row, column, value)
            ws.cell(row, 5).number_format = '#,##0.0000;[Red](#,##0.0000);-'
            ws.cell(row, 9).number_format = '0.0%'
            row += 1
    last_row = row - 1
    ws.auto_filter.ref = f"A3:Q{last_row}"
    ws.freeze_panes = "E4"
    # 空结果只有三行标题；D4:D3 是倒置的非法范围，会令 openpyxl
    # 抛出 MultiCellRange 类型异常。仅对真实数据行应用条件格式。
    if last_row >= 4:
        status_range = f"D4:D{last_row}"
        ws.conditional_formatting.add(status_range, FormulaRule(formula=['D4="ok"'], fill=PatternFill("solid", fgColor=GREEN)))
        ws.conditional_formatting.add(status_range, FormulaRule(formula=['D4<>"ok"'], fill=PatternFill("solid", fgColor=RED)))
    _widths(ws, [24, 42, 10, 14, 20, 14, 22, 12, 12, 42, 12, 12, 32, 46, 30, 26, 56])
    if last_row >= 4:
        for cells in ws.iter_rows(min_row=4, max_row=last_row):
            for cell in cells:
                cell.font = Font(name="Microsoft YaHei", size=9, color=TEXT)
                cell.alignment = Alignment(vertical="top", wrap_text=cell.column in {2, 10, 13, 14, 15, 17})


def _quality_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    ws = workbook.create_sheet("质量与来源")
    ws.sheet_view.showGridLines = False
    _title(ws, 7, f"{result.get('company_name') or '公司'} 数据质量与来源")
    quality = result.get("quality") or {}
    cards = [
        ("目标单元格", quality.get("expected_cells", 0)), ("已生成单元格", quality.get("found_cells", 0)),
        ("完整率", quality.get("completeness", 0)), ("校验问题", quality.get("validation_issue_count", 0)),
        ("阻断单元格", quality.get("blocked_cells", 0)),
    ]
    for row, (label, value) in enumerate(cards, start=3):
        ws.cell(row, 1, label).font = Font(name="Microsoft YaHei", bold=True, color=NAVY)
        ws.cell(row, 2, value).fill = PatternFill("solid", fgColor=PALE_BLUE)
    ws.cell(5, 2).number_format = "0.00%"
    ws.cell(9, 1, "质量警告")
    _header(ws, 9, 1)
    warnings = quality.get("warnings") or []
    for row, warning in enumerate(warnings or ["无"], start=10):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
        ws.cell(row, 1, warning).alignment = Alignment(wrap_text=True, vertical="center")
        ws.cell(row, 1).fill = PatternFill("solid", fgColor=YELLOW if warnings else GRAY)
        ws.row_dimensions[row].height = 32
    source_row = max(13, 11 + len(warnings))
    headers = ["报告年度", "文件名", "页数", "是否完整年报", "文件路径", "PDF访问路径", "文档警告"]
    for column, value in enumerate(headers, start=1):
        ws.cell(source_row, column, value)
    _header(ws, source_row, len(headers))
    for row, document in enumerate(result.get("documents", []), start=source_row + 1):
        values = [document.get("report_year"), document.get("file_name"), document.get("page_count"),
                  "是" if document.get("annual_report") else "否", document.get("path"),
                  document.get("pdf_url"), "；".join(document.get("warnings") or [])]
        for column, value in enumerate(values, start=1):
            ws.cell(row, column, value)
    last_row = source_row + len(result.get("documents", []))
    ws.auto_filter.ref = f"A{source_row}:G{last_row}"
    ws.freeze_panes = f"A{source_row + 1}"
    _widths(ws, [18, 48, 12, 16, 68, 28, 56])


def _adjustment_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    ws = workbook.create_sheet("调整记录")
    ws.sheet_view.showGridLines = False
    headers = ["指标代码", "指标名称", "数据年度", "原始值", "调整后值", "数值是否变化",
               "原报告", "调整来源报告", "调整披露年度", "PDF页码", "来源列名"]
    _title(ws, len(headers), f"{result.get('company_name') or '公司'} 历史数据调整记录")
    for column, value in enumerate(headers, start=1):
        ws.cell(3, column, value)
    _header(ws, 3, len(headers))
    for row, item in enumerate(result.get("adjustment_records") or [], start=4):
        values = [item.get("metric_id"), item.get("metric_label"), item.get("fiscal_year"),
                  _number(item.get("original_value")), _number(item.get("adjusted_value")),
                  "是" if item.get("value_changed") else "否", item.get("original_file"),
                  item.get("adjustment_file"), item.get("adjustment_report_year"),
                  item.get("page_number"), item.get("column_label")]
        for column, value in enumerate(values, start=1):
            ws.cell(row, column, value)
    last_row = max(3, 3 + len(result.get("adjustment_records") or []))
    ws.auto_filter.ref = f"A3:K{last_row}"
    ws.freeze_panes = "D4"
    _widths(ws, [22, 40, 12, 20, 20, 14, 34, 34, 14, 12, 32])


def export_standardized_workbook(result: dict[str, Any], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    _standardized_sheet(workbook, result)
    _evidence_sheet(workbook, result)
    _adjustment_sheet(workbook, result)
    _quality_sheet(workbook, result)
    workbook.save(target)


def verify_standardized_workbook(path: Path) -> None:
    workbook = load_workbook(path, read_only=False, data_only=False)
    try:
        expected = ["标准化指标", "证据明细", "调整记录", "质量与来源"]
        if workbook.sheetnames != expected:
            raise ValueError(f"Excel 工作表结构异常：{workbook.sheetnames}")
        if workbook["标准化指标"]["A7"].value != "指标代码":
            raise ValueError("Excel 标准化指标表头缺失")
        if workbook["证据明细"]["A3"].value != "指标代码":
            raise ValueError("Excel 证据明细表头缺失")
    finally:
        workbook.close()
