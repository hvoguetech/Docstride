"""CI flakiness rollup view (test_case_stats).

Delta on top of 0002. The ci_runs / test_cases / test_results tables and all the
CI-config columns are SQLAlchemy models and so are already in the 0001 baseline;
autogenerate cannot see a VIEW, so the flakiness rollup is created here.

Per-test_case over all runs: run_count, fail_count, fail_rate, and a same-commit
flaky flag (passed AND failed on the same commit_sha). See
docs/ci-cd-quality-gates-plan.md §4.4.

Revision ID: 0003
Revises: 0002
"""

from alembic import op


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


_CREATE_VIEW = """
CREATE OR REPLACE VIEW test_case_stats AS
WITH per_result AS (
    SELECT tr.test_case_id,
           tc.repository_id,
           cr.commit_sha,
           tr.status,
           tr.ci_run_id,
           tr.created_at
    FROM test_results tr
    JOIN ci_runs cr ON cr.id = tr.ci_run_id
    JOIN test_cases tc ON tc.id = tr.test_case_id
),
commit_flaky AS (
    SELECT test_case_id
    FROM per_result
    WHERE commit_sha IS NOT NULL
    GROUP BY test_case_id, commit_sha
    HAVING bool_or(status = 'passed')
       AND bool_or(status IN ('failed', 'error'))
)
SELECT
    pr.test_case_id,
    pr.repository_id,
    COUNT(DISTINCT pr.ci_run_id) AS run_count,
    COUNT(*) FILTER (WHERE pr.status IN ('failed', 'error')) AS fail_count,
    ROUND(
        COUNT(*) FILTER (WHERE pr.status IN ('failed', 'error'))::numeric
        / NULLIF(COUNT(DISTINCT pr.ci_run_id), 0),
        4
    ) AS fail_rate,
    EXISTS (
        SELECT 1 FROM commit_flaky cf WHERE cf.test_case_id = pr.test_case_id
    ) AS same_commit_flaky,
    MAX(pr.created_at) AS last_seen_at
FROM per_result pr
GROUP BY pr.test_case_id, pr.repository_id;
"""


def upgrade() -> None:
    op.execute(_CREATE_VIEW)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS test_case_stats;")
