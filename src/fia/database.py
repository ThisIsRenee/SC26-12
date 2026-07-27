from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    delete,
    create_engine,
)
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .models import Candidate, SourceDocument
from .quality import ValidationIssue


class Base(DeclarativeBase):
    pass


class AnalysisRunRow(Base):
    __tablename__ = "analysis_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(30), index=True)
    parser_version: Mapped[str] = mapped_column(String(30), default="2.0")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentRow(Base):
    __tablename__ = "documents"
    file_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    file_name: Mapped[str] = mapped_column(String(500))
    company_name: Mapped[str] = mapped_column(String(200), index=True)
    report_year: Mapped[int] = mapped_column(Integer, index=True)
    page_count: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(Text)


class ExtractionRunRow(Base):
    __tablename__ = "extraction_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.file_id"), index=True)
    extraction_method: Mapped[str] = mapped_column(String(80), index=True)
    succeeded: Mapped[bool] = mapped_column(Boolean, default=True)


class ExtractedCellRow(Base):
    __tablename__ = "extracted_cells"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    extraction_run_id: Mapped[str] = mapped_column(ForeignKey("extraction_runs.id"), index=True)
    page_number: Mapped[int] = mapped_column(Integer)
    table_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_label: Mapped[str] = mapped_column(Text)
    column_label: Mapped[str] = mapped_column(Text)
    raw_text: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(String(300))


class MetricCandidateRow(Base):
    __tablename__ = "metric_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.file_id"), index=True)
    cell_id: Mapped[int] = mapped_column(ForeignKey("extracted_cells.id"), index=True)
    metric_id: Mapped[str] = mapped_column(String(80), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    raw_value: Mapped[str] = mapped_column(Text)
    normalized_unit: Mapped[str] = mapped_column(String(40))
    source_unit: Mapped[str] = mapped_column(String(40))
    report_year: Mapped[int] = mapped_column(Integer)
    restatement_status: Mapped[str] = mapped_column(String(40))
    source_priority: Mapped[int] = mapped_column(Integer)
    parse_confidence: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    selected: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class CanonicalMetricRow(Base):
    __tablename__ = "canonical_metrics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    metric_id: Mapped[str] = mapped_column(String(80), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    normalized_unit: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.file_id"))


class ValidationResultRow(Base):
    __tablename__ = "validation_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    metric_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    rule_code: Mapped[str] = mapped_column(String(100), index=True)
    severity: Mapped[str] = mapped_column(String(20), index=True)
    message: Mapped[str] = mapped_column(Text)
    blocks_output: Mapped[bool] = mapped_column(Boolean, default=False)


class FinancialReportRow(Base):
    """Long-lived report catalog, independent from individual analysis runs."""

    __tablename__ = "financial_reports"
    stock_code: Mapped[str] = mapped_column(String(6), primary_key=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(200), index=True)
    document_file_id: Mapped[str] = mapped_column(ForeignKey("documents.file_id"), index=True)
    file_name: Mapped[str] = mapped_column(String(500))
    page_count: Mapped[int] = mapped_column(Integer)
    latest_analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class StoredReportCellRow(Base):
    """Raw financial cells retained for future SQL analysis and reprocessing."""

    __tablename__ = "report_extracted_cells"
    __table_args__ = (
        ForeignKeyConstraint(
            ["stock_code", "fiscal_year", "report_type"],
            [
                "financial_reports.stock_code",
                "financial_reports.fiscal_year",
                "financial_reports.report_type",
            ],
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_code: Mapped[str] = mapped_column(String(6), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    report_type: Mapped[str] = mapped_column(String(10), index=True)
    metric_id: Mapped[str] = mapped_column(String(80), index=True)
    value_year: Mapped[int] = mapped_column(Integer, index=True)
    numeric_value: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    raw_text: Mapped[str] = mapped_column(Text)
    normalized_unit: Mapped[str] = mapped_column(String(40))
    source_unit: Mapped[str] = mapped_column(String(40))
    page_number: Mapped[int] = mapped_column(Integer)
    table_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_label: Mapped[str] = mapped_column(Text)
    column_label: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(String(300))
    extraction_method: Mapped[str] = mapped_column(String(80), index=True)


class StoredReportMetricRow(Base):
    """One query-friendly standardized value per report and metric."""

    __tablename__ = "report_metric_values"
    __table_args__ = (
        ForeignKeyConstraint(
            ["stock_code", "fiscal_year", "report_type"],
            [
                "financial_reports.stock_code",
                "financial_reports.fiscal_year",
                "financial_reports.report_type",
            ],
        ),
    )
    stock_code: Mapped[str] = mapped_column(String(6), primary_key=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    metric_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(30, 6))
    normalized_unit: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.file_id"))
    source_report_year: Mapped[int] = mapped_column(Integer)
    source_page_number: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FinancialRepository:
    def __init__(self, result_dir: Path):
        default_db = (result_dir / "financial_trusted.db").resolve().as_posix()
        self.url = os.environ.get("FIA_DATABASE_URL", f"sqlite:///{default_db}")
        self.engine: Engine = create_engine(self.url, pool_pre_ping=True, future=True)
        Base.metadata.create_all(self.engine)
        self._session = sessionmaker(self.engine, expire_on_commit=False)

    @property
    def safe_url(self) -> str:
        return make_url(self.url).render_as_string(hide_password=True)

    def persist(
        self,
        company_name: str,
        documents: Iterable[SourceDocument],
        candidates: Iterable[Candidate],
        selected: dict[tuple[str, int], Candidate],
        issues: Iterable[ValidationIssue],
        *,
        stock_code: str = "unknown",
        report_type: str = "FY",
    ) -> str:
        run_id = str(uuid4())
        now = datetime.now(timezone.utc)
        blocked = {(item.metric_id, item.fiscal_year) for item in issues if item.blocks_output}
        documents = list(documents)
        candidates = list(candidates)
        issues = list(issues)
        report_years = {document.report_year for document in documents if document.report_year}
        extraction_ids: dict[tuple[str, str], str] = {}
        report_type = str(report_type or "FY").strip().upper()
        stock_code = str(stock_code or "unknown").strip()

        with self._session.begin() as session:
            session.add(AnalysisRunRow(
                id=run_id,
                company_name=company_name,
                status="completed_with_review" if blocked else "completed",
                parser_version="2.0",
                started_at=now,
                completed_at=now,
            ))
            for document in documents:
                session.merge(DocumentRow(
                    file_id=document.file_id,
                    file_name=document.file_name,
                    company_name=document.company_name,
                    report_year=document.report_year,
                    page_count=document.page_count,
                    path=str(document.path),
                ))
            # MySQL enforces foreign keys immediately.  Flush the analysis run
            # and document parents before inserting extraction children.
            session.flush()

            # Refresh the long-lived report catalog. Re-searching the same
            # stock/year/type replaces that report's cells atomically instead
            # of creating duplicates, while all other companies remain intact.
            report_keys: set[tuple[str, int, str]] = set()
            for document in documents:
                report_key = (stock_code, document.report_year, report_type)
                report_keys.add(report_key)
                report = session.get(FinancialReportRow, report_key)
                if report is None:
                    report = FinancialReportRow(
                        stock_code=stock_code,
                        fiscal_year=document.report_year,
                        report_type=report_type,
                        company_name=company_name,
                        document_file_id=document.file_id,
                        file_name=document.file_name,
                        page_count=document.page_count,
                        latest_analysis_run_id=run_id,
                        updated_at=now,
                    )
                    session.add(report)
                else:
                    report.company_name = company_name
                    report.document_file_id = document.file_id
                    report.file_name = document.file_name
                    report.page_count = document.page_count
                    report.latest_analysis_run_id = run_id
                    report.updated_at = now
                session.execute(delete(StoredReportCellRow).where(
                    StoredReportCellRow.stock_code == stock_code,
                    StoredReportCellRow.fiscal_year == document.report_year,
                    StoredReportCellRow.report_type == report_type,
                ))
                session.execute(delete(StoredReportMetricRow).where(
                    StoredReportMetricRow.stock_code == stock_code,
                    StoredReportMetricRow.fiscal_year == document.report_year,
                    StoredReportMetricRow.report_type == report_type,
                ))
            session.flush()

            for candidate in candidates:
                method_key = (candidate.evidence.file_id, candidate.evidence.extraction_method)
                extraction_id = extraction_ids.get(method_key)
                if extraction_id is None:
                    extraction_id = str(uuid4())
                    extraction_ids[method_key] = extraction_id
                    session.add(ExtractionRunRow(
                        id=extraction_id,
                        analysis_run_id=run_id,
                        document_id=candidate.evidence.file_id,
                        extraction_method=candidate.evidence.extraction_method,
                        succeeded=True,
                    ))
                    session.flush()
                cell = ExtractedCellRow(
                    extraction_run_id=extraction_id,
                    page_number=candidate.evidence.page_number,
                    table_index=candidate.evidence.table_index,
                    row_index=candidate.evidence.row_index,
                    column_index=candidate.evidence.column_index,
                    row_label=candidate.evidence.row_label,
                    column_label=candidate.evidence.column_label,
                    raw_text=candidate.raw_value,
                    section=candidate.evidence.section,
                )
                session.add(cell)
                session.flush()
                session.add(MetricCandidateRow(
                    analysis_run_id=run_id,
                    document_id=candidate.evidence.file_id,
                    cell_id=cell.id,
                    metric_id=candidate.metric_id,
                    fiscal_year=candidate.fiscal_year,
                    value=candidate.value,
                    raw_value=candidate.raw_value,
                    normalized_unit=candidate.normalized_unit,
                    source_unit=candidate.source_unit,
                    report_year=candidate.report_year,
                    restatement_status=candidate.restatement_status,
                    source_priority=candidate.source_priority,
                    parse_confidence=candidate.parse_confidence,
                    selected=selected.get((candidate.metric_id, candidate.fiscal_year)) is candidate,
                ))
                source_key = (stock_code, candidate.report_year, report_type)
                if source_key in report_keys:
                    session.add(StoredReportCellRow(
                        stock_code=stock_code,
                        fiscal_year=candidate.report_year,
                        report_type=report_type,
                        metric_id=candidate.metric_id,
                        value_year=candidate.fiscal_year,
                        numeric_value=candidate.value,
                        raw_text=candidate.raw_value,
                        normalized_unit=candidate.normalized_unit,
                        source_unit=candidate.source_unit,
                        page_number=candidate.evidence.page_number,
                        table_index=candidate.evidence.table_index,
                        row_index=candidate.evidence.row_index,
                        column_index=candidate.evidence.column_index,
                        row_label=candidate.evidence.row_label,
                        column_label=candidate.evidence.column_label,
                        section=candidate.evidence.section,
                        extraction_method=candidate.evidence.extraction_method,
                    ))

            for key, candidate in selected.items():
                if candidate.fiscal_year not in report_years:
                    continue
                session.add(CanonicalMetricRow(
                    analysis_run_id=run_id,
                    metric_id=candidate.metric_id,
                    fiscal_year=candidate.fiscal_year,
                    value=candidate.value,
                    normalized_unit=candidate.normalized_unit,
                    status="needs_review" if key in blocked else "accepted",
                    source_document_id=candidate.evidence.file_id,
                ))
                session.add(StoredReportMetricRow(
                    stock_code=stock_code,
                    fiscal_year=candidate.fiscal_year,
                    report_type=report_type,
                    metric_id=candidate.metric_id,
                    value=candidate.value,
                    normalized_unit=candidate.normalized_unit,
                    status="needs_review" if key in blocked else "accepted",
                    source_document_id=candidate.evidence.file_id,
                    source_report_year=candidate.evidence.report_year,
                    source_page_number=candidate.evidence.page_number,
                    updated_at=now,
                ))
            for issue in issues:
                session.add(ValidationResultRow(
                    analysis_run_id=run_id,
                    metric_id=issue.metric_id,
                    fiscal_year=issue.fiscal_year,
                    rule_code=issue.rule_code,
                    severity=issue.severity,
                    message=issue.message,
                    blocks_output=issue.blocks_output,
                ))
        return run_id
