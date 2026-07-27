from __future__ import annotations

import os

from sqlalchemy import create_engine, text


def main() -> int:
    url = os.environ.get("FIA_DATABASE_URL", "").strip()
    if not url:
        print("[ERROR] 请先设置 FIA_DATABASE_URL。")
        return 2
    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as connection:
        run = connection.execute(text("""
            SELECT id, company_name, status, completed_at
            FROM analysis_runs ORDER BY completed_at DESC LIMIT 1
        """)).mappings().first()
        if run is None:
            print("[WARN] 数据库连接正常，但还没有分析记录。")
            return 0
        counts = connection.execute(text("""
            SELECT
              (SELECT COUNT(*) FROM metric_candidates WHERE analysis_run_id=:run_id) AS candidates,
              (SELECT COUNT(*) FROM canonical_metrics WHERE analysis_run_id=:run_id) AS canonical,
              (SELECT COUNT(*) FROM canonical_metrics WHERE analysis_run_id=:run_id AND status='needs_review') AS needs_review,
              (SELECT COUNT(*) FROM validation_results WHERE analysis_run_id=:run_id) AS validations
        """), {"run_id": run["id"]}).mappings().one()
        print(f"最新任务: {run['id']}")
        print(f"公司: {run['company_name']}")
        print(f"状态: {run['status']}")
        print(f"候选值: {counts['candidates']}")
        print(f"可信值: {counts['canonical']}")
        print(f"待复核: {counts['needs_review']}")
        print(f"校验结果: {counts['validations']}")
        issues = connection.execute(text("""
            SELECT severity, rule_code, metric_id, fiscal_year, message
            FROM validation_results
            WHERE analysis_run_id=:run_id
            ORDER BY blocks_output DESC, severity DESC, metric_id, fiscal_year
        """), {"run_id": run["id"]}).mappings()
        for issue in issues:
            print(
                f"[{issue['severity'].upper()}] {issue['rule_code']} "
                f"{issue['metric_id'] or '-'} {issue['fiscal_year'] or '-'}: {issue['message']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
