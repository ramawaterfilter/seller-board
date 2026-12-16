"""Manual-rate FX converter (CALC-026): workspace manual rates first (direct, inverse, or
through one pivot currency). The rate ids used are returned as lineage."""

from collections import defaultdict
from datetime import date
from decimal import Decimal


class Fx:
    def __init__(self, rows: list[dict]):
        self.rates: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for row in rows:  # sorted by date; workspace rows win ties over shared rows
            self.rates[(row["base"], row["quote"])].append(row)
        for series in self.rates.values():
            series.sort(key=lambda r: (r["rate_date"], r["own"]))

    def _latest(self, base: str, quote: str, day: date):
        candidates = [r for r in self.rates.get((base, quote), []) if r["rate_date"] <= day]
        return candidates[-1] if candidates else None

    def _hop(self, base: str, quote: str, day: date):
        if base == quote:
            return Decimal(1), []
        if row := self._latest(base, quote, day):
            return row["rate"], [row["id"]]
        if row := self._latest(quote, base, day):
            return Decimal(1) / row["rate"], [row["id"]]
        return None

    def rate(self, base: str, quote: str, day: date):
        """(rate, [currency_rate ids]) or None."""
        if direct := self._hop(base, quote, day):
            return direct
        pivots = {q for b, q in self.rates if b == base} | {b for b, q in self.rates if q == base}
        for pivot in sorted(pivots):
            first, second = self._hop(base, pivot, day), self._hop(pivot, quote, day)
            if first and second:
                return first[0] * second[0], first[1] + second[1]
        return None
