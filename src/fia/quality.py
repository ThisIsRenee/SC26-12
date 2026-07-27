from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from .config import METRIC_BY_ID
from .models import Candidate


@dataclass(frozen=True)
class ValidationIssue:
    rule_code: str
    severity: str
    message: str
    metric_id: str | None = None
    fiscal_year: int | None = None
    blocks_output: bool = False


def _relative_gap(left: Decimal, right: Decimal) -> Decimal:
    scale = max(abs(left), abs(right), Decimal("1"))
    return abs(left - right) / scale


def _same_cluster(left: Candidate, right: Candidate) -> bool:
    kind = METRIC_BY_ID[left.metric_id].kind
    tolerance = Decimal("0.0001") if kind == "amount" else Decimal("0.0005")
    return _relative_gap(left.value, right.value) <= tolerance


def consensus_candidates(
    candidates: Iterable[Candidate],
) -> tuple[dict[tuple[str, int], Candidate], dict[tuple[str, int], list[Candidate]]]:
    """Select values by independent-report consensus, then evidence priority.

    A malformed value in the same-year report must not automatically beat the
    same fiscal-year value repeated in later comparative columns.
    """
    grouped: dict[tuple[str, int], list[Candidate]] = {}
    for candidate in candidates:
        grouped.setdefault((candidate.metric_id, candidate.fiscal_year), []).append(candidate)

    selected: dict[tuple[str, int], Candidate] = {}
    for key, options in grouped.items():
        clusters: list[list[Candidate]] = []
        for option in options:
            cluster = next(
                (items for items in clusters if _same_cluster(items[0], option)),
                None,
            )
            if cluster is None:
                clusters.append([option])
            else:
                cluster.append(option)

        def cluster_score(items: list[Candidate]) -> tuple[int, int, int, Decimal, tuple[int, ...]]:
            independent_reports = len({item.report_year for item in items})
            independent_methods = len({item.evidence.extraction_method for item in items})
            adjusted = int(any(item.restatement_status == "adjusted" for item in items))
            parse_quality = max(item.parse_confidence for item in items)
            evidence_score = max(item.score for item in items)
            # A formally restated comparative value is authoritative even when
            # the pre-restatement value appears in more historical reports.
            return adjusted, independent_reports, independent_methods, parse_quality, evidence_score

        winning_cluster = max(clusters, key=cluster_score)
        selected[key] = max(winning_cluster, key=lambda item: (item.parse_confidence, item.score))
    return selected, grouped


def validate_financials(
    selected: dict[tuple[str, int], Candidate],
    grouped: dict[tuple[str, int], list[Candidate]],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    for (metric_id, year), chosen in selected.items():
        definition = METRIC_BY_ID[metric_id]
        options = grouped.get((metric_id, year), [])
        positive_values = [abs(item.value) for item in options if item.value != 0]
        if len(positive_values) > 1 and max(positive_values) / min(positive_values) >= Decimal("100"):
            issues.append(
                ValidationIssue(
                    "candidate_scale_conflict",
                    "warning",
                    f"{definition.short_label}{year}年候选值存在百倍以上数量级冲突，已按跨报告共识选择。",
                    metric_id,
                    year,
                )
            )
        if definition.kind == "percent" and abs(chosen.value) > Decimal("100"):
            issues.append(
                ValidationIssue(
                    "percent_out_of_range",
                    "error",
                    f"{definition.short_label}{year}年超出通常百分比范围，已阻断展示和同比计算。",
                    metric_id,
                    year,
                    True,
                )
            )
        if definition.kind == "eps" and abs(chosen.value) > Decimal("10000"):
            issues.append(
                ValidationIssue(
                    "eps_out_of_range",
                    "error",
                    f"{definition.short_label}{year}年数量级异常，已阻断展示和同比计算。",
                    metric_id,
                    year,
                    True,
                )
            )

        previous = selected.get((metric_id, year - 1))
        if definition.kind in {"amount", "eps"} and previous and chosen.value > 0 and previous.value > 0:
            ratio = max(chosen.value, previous.value) / min(chosen.value, previous.value)
            if ratio >= Decimal("100"):
                issues.append(
                    ValidationIssue(
                        "year_over_year_scale_jump",
                        "error",
                        f"{definition.short_label}{year}年与上年相差{ratio.quantize(Decimal('0.01'))}倍，已阻断同比计算。",
                        metric_id,
                        year,
                        True,
                    )
                )

    years = {year for _, year in selected}
    for year in years:
        total_assets = selected.get(("total_assets", year))
        net_assets = selected.get(("net_assets", year))
        if total_assets and net_assets and total_assets.value > 0 and net_assets.value > total_assets.value:
            issues.append(
                ValidationIssue(
                    "net_assets_exceed_total_assets",
                    "error",
                    f"{year}年归母净资产大于总资产，至少一个数值可能识别错误。",
                    "net_assets",
                    year,
                    True,
                )
            )
            issues.append(
                ValidationIssue(
                    "net_assets_exceed_total_assets",
                    "error",
                    f"{year}年总资产小于归母净资产，至少一个数值可能识别错误。",
                    "total_assets",
                    year,
                    True,
                )
            )
    return issues
