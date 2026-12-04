"""In-memory stand-in for Odoo, built from data/catalogue.json, so the tools can be tested without Docker.

It only understands the calls tools.py makes (search_read with simple domains, create, action_confirm).
"""
import itertools
import json
from pathlib import Path

CATALOGUE = Path(__file__).resolve().parent.parent / "data" / "catalogue.json"


class FakeOdoo:
    def __init__(self):
        self.db: dict[str, dict[int, dict]] = {m: {} for m in (
            "product.template", "product.product", "product.template.attribute.value", "res.partner", "sale.order")}
        self.ids = itertools.count(1)
        catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
        for p in catalogue["products"]:
            tid = self._add("product.template", {"name": p["name"], "list_price": p["price"], "sale_ok": True,
                                                 "categ_id": [1, f"Mobilis / {p['category']}"]})
            ptav = {}
            for attr, values in p["attributes"].items():
                for val in values:
                    ptav[(attr, val)] = self._add("product.template.attribute.value",
                                                  {"name": val, "attribute_id": [0, attr], "product_tmpl_id": tid})
            combos = itertools.product(*[[(a, v) for v in vals] for a, vals in p["attributes"].items()])
            for combo in combos:
                key = " / ".join(v for _, v in combo)
                price = p["price"] + sum(p["attributes"][a][v] for a, v in combo)
                self._add("product.product", {
                    "product_tmpl_id": tid, "lst_price": price,
                    "free_qty": p["stock"].get(key, p["default_stock"]),
                    "product_template_attribute_value_ids": [ptav[c] for c in combo],
                })

    def _add(self, model: str, values: dict) -> int:
        rid = next(self.ids)
        self.db[model][rid] = {"id": rid, **values}
        return rid

    @staticmethod
    def _match(rec: dict, domain: list) -> bool:
        for field, op, value in domain:
            actual = rec.get(field)
            if op == "=" and actual != value:
                return False
            if op == "in" and actual not in value:
                return False
        return True

    def search_read(self, model, domain, fields, limit=None, **_):
        rows = [dict(r) for r in self.db[model].values() if self._match(r, domain)]
        return rows[:limit] if limit else rows

    def create(self, model, values, **_):
        if model == "sale.order":
            line = values["order_line"][0][2]
            product = self.db["product.product"][line["product_id"]]
            values = {**values, "name": f"S{len(self.db['sale.order']) + 1:05d}",
                      "amount_total": product["lst_price"] * line["product_uom_qty"], "state": "draft"}
        return self._add(model, values)

    def call(self, model, method, ids, **_):
        if (model, method) == ("sale.order", "action_confirm"):
            for oid in ids:
                order = self.db["sale.order"][oid]
                line = order["order_line"][0][2]
                self.db["product.product"][line["product_id"]]["free_qty"] -= line["product_uom_qty"]
                order["state"] = "sale"
            return True
        raise NotImplementedError(f"{model}.{method}")
