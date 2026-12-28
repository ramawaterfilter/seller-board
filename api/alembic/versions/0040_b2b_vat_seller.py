"""WP-31 / CC-002: B2B documents for VAT_SELLER entities (tax regime per entity, tax.vat_rate
master, VAT columns on invoices and credit notes, widened GST-only checks, view + vat column).
Additive; the downgrade restores the GST-only checks only while no VAT document exists."""

from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0040_b2b_vat_seller"
down_revision = "0039_b2b_return_condition"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    conn = op.get_bind()
    vat_docs = conn.execute(
        text("SELECT count(*) FROM b2b.invoice WHERE supply_type = 'vat'")
    ).scalar_one()
    if vat_docs:  # additive policy: data stays; re-upgrade is idempotent
        return
    # No VAT document: re-tighten the GST-only rules (columns and the master stay, additive).
    op.execute("""
        ALTER TABLE b2b.invoice DROP CONSTRAINT IF EXISTS ck_invoice_supply_type;
        ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_supply_type
          CHECK (supply_type IN ('intra_state','inter_state','export_lut','export_igst',
                                 'sez_lut','sez_igst'));
        ALTER TABLE b2b.invoice DROP CONSTRAINT IF EXISTS ck_invoice_currency;
        ALTER TABLE b2b.invoice ADD CONSTRAINT ck_invoice_currency
          CHECK (doc_type = 'export_invoice' OR currency = 'INR');
    """)
