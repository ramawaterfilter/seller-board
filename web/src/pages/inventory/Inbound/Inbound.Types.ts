export interface InboundProps {
  workspace: string;
  preview: boolean;
  onSessionExpired: () => void;
}

export interface InboundLine { id: string; sku: string; discrepancy: number | null }
export interface Shipment { id: string; number: string; supplier: string; warehouse: string; status: string;
  expected_on: string | null; lines: InboundLine[]; shipped_units: number; received_units: number; pct_received: string | null }
