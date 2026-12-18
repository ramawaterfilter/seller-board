"""SQL fragments for the day a fact posts on and the variant a line counts under (profit reads)."""

LOCAL_DAY = "(({ts}) AT TIME ZONE s.timezone)::date"
# REQ-174 / CALC-024 (GV-025): the day a fact posts on - its store-local day, unless that month
# of its store was closed before the fact was recorded; then the first day of the store's
# earliest later month still open at that time (ws.posted_day, migration 0031). Effective dates
# (COGS) use the local day.
# ws.posted_day is an opaque SQL function (~0.1 ms a row, called up to 3x a row). The CASE asks
# its first question inline - was this fact's own month of its store closed before it was
# recorded? (ws.closed_before) - so only the rows that actually move pay for the call; with no
# closed month that is an index probe on an empty ws.period.
POSTED = (
    "(CASE WHEN EXISTS (SELECT 1 FROM ws.period p0 WHERE p0.workspace_id = s.workspace_id"
    " AND (p0.store_id = s.id OR p0.store_id IS NULL) AND p0.grain = 'month'"
    " AND p0.period_key = to_char({day}, 'YYYY-MM') AND p0.is_closed AND p0.closed_at < {rec})"
    " THEN ws.posted_day(s.workspace_id, s.id, {day}, {rec}) ELSE {day} END)"
)
ORDER_LOCAL = LOCAL_DAY.format(ts="h.order_ts")
ORDER_DAY = POSTED.format(day=ORDER_LOCAL, rec="h.created_at")
REFUND_LOCAL = (  # CALC-082 booking day: refund date or, by store setting, the order date
    f"CASE WHEN s.refund_booking = 'order_date' AND h.id IS NOT NULL THEN {ORDER_LOCAL} "
    f"ELSE {LOCAL_DAY.format(ts='r.posted_ts')} END"
)
REFUND_DAY = POSTED.format(day=REFUND_LOCAL, rec="r.recorded_at")
RETURN_DAY = POSTED.format(day=LOCAL_DAY.format(ts="r.posted_ts"), rec="r.recorded_at")
FEE_DAY = POSTED.format(day=LOCAL_DAY.format(ts="f.posted_ts"), rec="f.recorded_at")
# A restated order's posted difference (ledger.order_restatement d): the order's own day, moved
# to the store's first open month when that month was closed before the restatement.
RESTATED_DAY = POSTED.format(day=ORDER_LOCAL, rec="d.recorded_at")
# Owner decision 2026-12-17 (CALC-087, REQ-085): a merged duplicate's line counts under its target
# (and costs at the target's COGS) from the merge's effective_from on its store-local day; closed
# months keep the line's own variant (cost.effective_variant, migration 0034).
# Same InitPlan short-cut: no live merge in the workspace -> the line's own variant.
ANY_MERGE = "(SELECT EXISTS (SELECT 1 FROM cost.variant_merge m0 WHERE m0.deleted_at IS NULL))"
EFFECTIVE = (
    f"(CASE WHEN {ANY_MERGE} THEN cost.effective_variant({{ws}}, {{v}}, {{day}}) ELSE {{v}} END)"
)
ORDER_VARIANT = EFFECTIVE.format(ws="h.workspace_id", v="l.variant_id", day=ORDER_LOCAL)
RESTATED_VARIANT = EFFECTIVE.format(ws="h.workspace_id", v="d.variant_id", day=ORDER_LOCAL)
# a refund line follows its sale: the order's local day (the refund's when it has no order)
REFUND_VARIANT = EFFECTIVE.format(
    ws="r.workspace_id",
    v="l.variant_id",
    day=f"coalesce({ORDER_LOCAL}, {LOCAL_DAY.format(ts='r.posted_ts')})",
)
