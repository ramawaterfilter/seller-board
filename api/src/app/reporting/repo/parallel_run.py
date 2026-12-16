# ruff: noqa: E501
"""Parallel run rows (WP-34, F-B16, REQ-083): rep.parallel_run, _import, _value, _tolerance and
_result. Sync functions for run_sync connections. Results are appended per comparison; the
latest run_at set is current (LATEST)."""

from sqlalchemy import text

RUN_COLUMNS = """r.id, r.store_id, s.name AS store_name, s.currency, s.timezone, r.name, r.starts_on,
  r.ends_on, r.settings_profile, r.status, r.exit_criteria, r.created_by, cu.email AS created_by_email,
  su.email AS signed_off_by_email, r.signed_off_at, r.revision"""
RUN_FROM = """rep.parallel_run r JOIN ws.store s ON s.id = r.store_id
  JOIN ws."user" cu ON cu.id = r.created_by LEFT JOIN ws."user" su ON su.id = r.signed_off_by"""
LATEST = """r.parallel_run_id = :run AND r.run_at = (SELECT max(run_at) FROM rep.parallel_run_result
  WHERE parallel_run_id = :run)"""
RESULT_FILTER = {
    "all": "",
    "out": "AND NOT r.within_tolerance",
    "unexplained": "AND NOT r.within_tolerance AND (r.explained_by IS NULL OR r.reviewed_at IS NULL)",
}


def summary(conn, run_id):
    return (
        conn.execute(
            text(f"""
            SELECT (SELECT count(*) FROM rep.parallel_run_import WHERE parallel_run_id = :run) AS imports,
              count(r.id) AS results, count(*) FILTER (WHERE r.within_tolerance) AS within,
              count(*) FILTER (WHERE NOT r.within_tolerance) AS out_of_tolerance,
              count(*) FILTER (WHERE NOT r.within_tolerance AND (r.explained_by IS NULL OR r.reviewed_at IS NULL)) AS unexplained
            FROM rep.parallel_run_result r WHERE {LATEST}"""),
            {"run": run_id},
        )
        .mappings()
        .one()
    )


def get(conn, workspace, run_id):
    return (
        conn.execute(
            text(f"SELECT {RUN_COLUMNS} FROM {RUN_FROM} WHERE r.id = :id AND r.workspace_id = :ws"),
            {"id": run_id, "ws": workspace},
        )
        .mappings()
        .one_or_none()
    )


def list_runs(conn, workspace):
    return conn.execute(
        text(
            f"SELECT {RUN_COLUMNS} FROM {RUN_FROM} WHERE r.workspace_id = :ws ORDER BY r.created_at DESC"
        ),
        {"ws": workspace},
    ).mappings()


def imports(conn, run_id):
    return conn.execute(
        text("""SELECT id, file_name, export_kind, period_from, period_to, row_count, status, errors,
                       ignored_columns, imported_at FROM rep.parallel_run_import
                WHERE parallel_run_id = :run ORDER BY imported_at DESC"""),
        {"run": run_id},
    ).mappings()


def insert_run(conn, params: dict):
    """params: ws, store, name, starts, ends, profile, user -> new run id."""
    return conn.execute(
        text("""INSERT INTO rep.parallel_run(workspace_id, store_id, name, starts_on, ends_on, settings_profile, created_by)
                VALUES (:ws, :store, :name, :starts, :ends, :profile, :user) RETURNING id"""),
        params,
    ).scalar_one()


def import_by_sha(conn, run_id, sha):
    return conn.execute(
        text(
            "SELECT id FROM rep.parallel_run_import WHERE parallel_run_id = :run AND file_sha256 = :sha"
        ),
        {"run": run_id, "sha": sha},
    ).scalar_one_or_none()


def insert_import(conn, params: dict):
    """params: ws, run, name, sha, kind, pf, pt, rows, status, errors, ignored, user."""
    return (
        conn.execute(
            text("""INSERT INTO rep.parallel_run_import(workspace_id, parallel_run_id, file_name, file_sha256,
                      export_kind, period_from, period_to, row_count, status, errors, ignored_columns, imported_by)
                    VALUES (:ws, :run, :name, :sha, :kind, :pf, :pt, :rows, :status,
                            CAST(:errors AS jsonb), CAST(:ignored AS jsonb), :user)
                    RETURNING id, imported_at"""),
            params,
        )
        .mappings()
        .one()
    )


def insert_value(conn, params: dict) -> None:
    """params: ws, imp, grain, key, metric, amount, ccy."""
    conn.execute(
        text("""INSERT INTO rep.parallel_run_value(workspace_id, import_id, grain, grain_key, metric_code, amount, currency)
                    VALUES (:ws, :imp, :grain, :key, :metric, :amount, :ccy)"""),
        params,
    )


def saved_tolerances(conn, workspace):
    return conn.execute(
        text("""SELECT metric_code, grain, abs_tolerance, pct_tolerance, currency, revision
                    FROM rep.parallel_run_tolerance WHERE workspace_id = :ws"""),
        {"ws": workspace},
    ).mappings()


def upsert_tolerance(conn, params: dict) -> None:
    """params: ws, metric, grain, abs, pct, ccy, user."""
    conn.execute(
        text("""INSERT INTO rep.parallel_run_tolerance(workspace_id, metric_code, grain, abs_tolerance, pct_tolerance, currency, updated_by)
                VALUES (:ws, :metric, :grain, :abs, :pct, :ccy, :user)
                ON CONFLICT (workspace_id, metric_code, grain) DO UPDATE SET abs_tolerance = EXCLUDED.abs_tolerance,
                  pct_tolerance = EXCLUDED.pct_tolerance, currency = EXCLUDED.currency, updated_by = EXCLUDED.updated_by,
                  updated_at = now(), revision = rep.parallel_run_tolerance.revision + 1"""),
        params,
    )


def latest_values(conn, run_id):
    """(grain, grain_key, metric_code, amount): the newest parsed import's value per key."""
    return conn.execute(
        text("""SELECT DISTINCT ON (v.grain, v.grain_key, v.metric_code) v.grain, v.grain_key, v.metric_code, v.amount
                FROM rep.parallel_run_value v JOIN rep.parallel_run_import i ON i.id = v.import_id
                WHERE i.parallel_run_id = :run AND i.status = 'parsed'
                ORDER BY v.grain, v.grain_key, v.metric_code, i.imported_at DESC"""),
        {"run": run_id},
    ).all()


def latest_explanations(conn, run_id):
    return conn.execute(
        text(f"""SELECT r.grain, r.grain_key, r.metric_code, r.ours, r.theirs, r.explained_by,
                            r.explanation, r.reviewed_by, r.reviewed_at
                     FROM rep.parallel_run_result r WHERE {LATEST}"""),
        {"run": run_id},
    ).mappings()


def insert_result(conn, params: dict) -> None:
    """params: ws, run, grain, key, metric, ours, theirs, diff, pct, ccy, within, eb, ex, rb, ra."""
    conn.execute(
        text("""INSERT INTO rep.parallel_run_result(workspace_id, parallel_run_id, grain, grain_key, metric_code,
                      ours, theirs, diff, diff_pct, currency, within_tolerance, explained_by, explanation, reviewed_by, reviewed_at)
                    VALUES (:ws, :run, :grain, :key, :metric, :ours, :theirs, :diff, :pct, :ccy, :within,
                            :eb, :ex, :rb, :ra)"""),
        params,
    )


def latest_outcomes(conn, run_id):
    return conn.execute(
        text(f"""SELECT r.grain, r.grain_key, r.metric_code, r.within_tolerance, r.explained_by, r.reviewed_at
                 FROM rep.parallel_run_result r WHERE {LATEST}"""),
        {"run": run_id},
    ).mappings()


def mark_running(conn, run_id) -> None:
    conn.execute(
        text("""UPDATE rep.parallel_run SET status = 'running', revision = revision + 1
                WHERE id = :run AND status IN ('planned', 'failed')"""),
        {"run": run_id},
    )


def results(conn, run_id, grain: str, status: str, order: list):
    where = RESULT_FILTER[status]
    return conn.execute(
        text(f"""SELECT r.id, r.grain, r.grain_key, r.metric_code, r.ours, r.theirs, r.diff, r.diff_pct,
                        r.currency, r.within_tolerance, r.explained_by, r.explanation, u.email AS reviewed_by_email,
                        r.reviewed_at
                 FROM rep.parallel_run_result r LEFT JOIN ws."user" u ON u.id = r.reviewed_by
                 WHERE {LATEST} AND r.grain = :grain {where}
                 ORDER BY r.grain_key, array_position(CAST(:order AS text[]), r.metric_code)"""),
        {"run": run_id, "grain": grain, "order": order},
    ).mappings()


def explain(conn, params: dict):
    """params: eb, ex, user, id, run -> the result id, or None if not in the latest set."""
    return conn.execute(
        text(f"""UPDATE rep.parallel_run_result r SET explained_by = :eb, explanation = :ex,
                   reviewed_by = :user, reviewed_at = now()
                 WHERE r.id = :id AND {LATEST} RETURNING r.id"""),
        params,
    ).scalar_one_or_none()


def grain_of(conn, result_id) -> str:
    return conn.execute(
        text("SELECT grain FROM rep.parallel_run_result WHERE id = :id"), {"id": result_id}
    ).scalar_one()


def mark_passed(conn, run_id, user_id, criteria_json: str) -> None:
    conn.execute(
        text("""UPDATE rep.parallel_run SET status = 'passed', signed_off_by = :user, signed_off_at = now(),
                  exit_criteria = CAST(:criteria AS jsonb), revision = revision + 1 WHERE id = :run"""),
        {"user": user_id, "run": run_id, "criteria": criteria_json},
    )
