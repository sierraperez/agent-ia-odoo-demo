"""Fills the local Odoo with the fictitious store from data/catalogue.json.

Run from the project folder:  python -m scripts.seed_odoo
Safe to run twice: existing records are reused, stock is set (not added).
"""
import json
from pathlib import Path

from agent.odoo_client import Odoo

CATALOGUE = Path(__file__).resolve().parent.parent / "data" / "catalogue.json"


def get_or_create(odoo: Odoo, model: str, domain: list, values: dict) -> int:
    found = odoo.search_read(model, domain, ["id"], limit=1)
    return found[0]["id"] if found else odoo.create(model, values)


def seed(odoo: Odoo, catalogue: dict) -> None:
    company = catalogue["company"]
    odoo.write("res.company", [1], {"name": company["name"], "city": company["city"]})

    # A French store sells in euros: activate EUR and use it for the company and the price lists.
    eur = odoo.search_read("res.currency", [("name", "=", "EUR"), ("active", "in", [True, False])], ["id"], limit=1)[0]["id"]
    odoo.write("res.currency", [eur], {"active": True})
    odoo.write("res.company", [1], {"currency_id": eur})
    pricelists = [p["id"] for p in odoo.search_read("product.pricelist", [], ["id"])]
    if pricelists:
        odoo.write("product.pricelist", pricelists, {"currency_id": eur})

    root = get_or_create(odoo, "product.category", [("name", "=", "Mobilis"), ("parent_id", "=", False)], {"name": "Mobilis"})
    stock_location = odoo.search_read("stock.warehouse", [], ["lot_stock_id"], limit=1)[0]["lot_stock_id"][0]

    for p in catalogue["products"]:
        categ = get_or_create(
            odoo, "product.category", [("name", "=", p["category"]), ("parent_id", "=", root)],
            {"name": p["category"], "parent_id": root},
        )

        # Attributes (Couleur, Capacité...) and their values. Each combination becomes a variant.
        lines = []
        for attr_name, values in p["attributes"].items():
            attr = get_or_create(odoo, "product.attribute", [("name", "=", attr_name)],
                                 {"name": attr_name, "create_variant": "always"})
            value_ids = [
                get_or_create(odoo, "product.attribute.value", [("name", "=", v), ("attribute_id", "=", attr)],
                              {"name": v, "attribute_id": attr})
                for v in values
            ]
            lines.append((0, 0, {"attribute_id": attr, "value_ids": [(6, 0, value_ids)]}))

        existing = odoo.search_read("product.template", [("name", "=", p["name"])], ["id"], limit=1)
        if existing:
            tmpl = existing[0]["id"]
        else:
            tmpl = odoo.create("product.template", {
                "name": p["name"],
                "list_price": p["price"],
                "type": "consu",
                "is_storable": True,  # Odoo 18: track stock for this product
                "categ_id": categ,
                "description_sale": f"Marque : {p['brand']}",
                "attribute_line_ids": lines,
            })
        # Catalogue prices are already TTC: no extra sales tax on top.
        odoo.write("product.template", [tmpl], {"taxes_id": [(6, 0, [])]})

        # Price added by some values (e.g. +250 € for 512 Go).
        extras = {v: extra for values in p["attributes"].values() for v, extra in values.items() if extra}
        for ptav in odoo.search_read("product.template.attribute.value", [("product_tmpl_id", "=", tmpl)], ["name"]):
            if ptav["name"] in extras:
                odoo.write("product.template.attribute.value", [ptav["id"]], {"price_extra": extras[ptav["name"]]})

        # Stock per variant. The key is the values in the catalogue's attribute order: "256 Go / Noir".
        order = list(p["attributes"])
        for variant in odoo.search_read("product.product", [("product_tmpl_id", "=", tmpl)],
                                        ["product_template_attribute_value_ids"]):
            ptavs = odoo.search_read("product.template.attribute.value",
                                     [("id", "in", variant["product_template_attribute_value_ids"])],
                                     ["name", "attribute_id"])
            by_attr = {v["attribute_id"][1]: v["name"] for v in ptavs}
            key = " / ".join(by_attr[a] for a in order if a in by_attr)
            qty = p["stock"].get(key, p["default_stock"])
            quant = odoo.create("stock.quant", {
                "product_id": variant["id"], "location_id": stock_location, "inventory_quantity": qty,
            }, context={"inventory_mode": True})
            odoo.call("stock.quant", "action_apply_inventory", [quant])

        print(f"ok  {p['name']}")


if __name__ == "__main__":
    seed(Odoo.from_env(), json.loads(CATALOGUE.read_text(encoding="utf-8")))
    print("Mobilis is ready: http://localhost:8069")
