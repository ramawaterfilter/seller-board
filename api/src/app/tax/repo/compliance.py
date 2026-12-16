# ruff: noqa: E501
"""Inputs of the CALC-102 compliance reminders: posted B2B invoices with the entity's IRN and
e-way bill thresholds and the HSN codes of their lines (read only)."""

from sqlalchemy import text


def posted_invoices(conn, workspace):
    return conn.execute(
        text("""
        SELECT i.id, i.doc_no, i.doc_date, i.grand_total, i.currency, i.irn, i.ewb_no,
               i.legal_entity_id, c.legal_name AS customer, s.aato_cr,
               COALESCE(s.ewb_threshold, 50000) AS ewb_threshold,
               COALESCE(s.irn_required_aato_cr, 5) AS irn_req, COALESCE(s.irn_late_aato_cr, 10) AS irn_late,
               COALESCE(s.irn_report_days, 30) AS irn_days,
               ARRAY(SELECT l.hsn FROM b2b.invoice_line l WHERE l.invoice_id = i.id) AS hsn
        FROM b2b.invoice i JOIN b2b.customer c ON c.id = i.customer_id
        LEFT JOIN tax.entity_setting s ON s.legal_entity_id = i.legal_entity_id
        WHERE i.workspace_id = :ws AND i.status = 'posted' ORDER BY i.doc_date DESC LIMIT 500"""),
        {"ws": workspace},
    ).mappings()
