"""The only actions the agent can take in the store.

The language model never talks to Odoo directly: it can only call these methods.
The business rules live HERE, in plain code, not in the prompt:
  - it can read products and stock, reserve, and hand over to a salesperson;
  - it cannot change prices, delete anything or reserve what is not in stock;
  - at most MAX_QTY units per reservation, and a name + phone are required.
"""
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

MAX_QTY = 3
HANDOFF_LOG = Path(__file__).resolve().parent.parent / "data" / "handoffs.jsonl"

STORE_INFO = {
    "nom": "Mobilis (magasin fictif de démonstration)",
    "adresse": "Centre commercial, Créteil (94)",
    "horaires": "Du lundi au samedi, 10 h à 20 h",
    "retrait": "Les réservations sont gardées 48 h au magasin. Paiement sur place.",
    "reprise": "Reprise des anciens smartphones possible : estimation en magasin, selon l'état. Le montant n'est jamais donné par le chat.",
    "garantie": "Garantie légale de 2 ans sur les produits neufs.",
}


# ---------------------------------------------------------------- matching helpers (pure, unit-tested)

def norm(text: str) -> str:
    """'Bleu Brume ' -> 'bleu brume' ; 'Capacité' -> 'capacite'."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text.lower()).strip()


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm(text))


def value_score(wanted: str, actual: str) -> int:
    """2 = same value, 1 = close ('256' vs '256 Go', 'bleu' vs 'Bleu brume'), 0 = different."""
    w, a = norm(wanted), norm(actual)
    if w == a:
        return 2
    w_compact, a_compact = w.replace(" ", ""), a.replace(" ", "")
    if w_compact and (w_compact in a_compact or a_compact in w_compact):
        return 1
    return 0


def variant_matches(values: dict[str, str], wanted: dict[str, str]) -> int:
    """Score of a variant for the wanted options, or -1 if one wanted option is missing.

    The attribute names given by the model are ignored on purpose ('couleur' or 'color'):
    each wanted value must match one of the variant's values.
    """
    total = 0
    for w in wanted.values():
        best = max((value_score(w, v) for v in values.values()), default=0)
        if best == 0:
            return -1
        total += best
    return total


def name_score(query: str, name: str) -> float:
    """How well a product name answers the query. 'iphone 17' prefers 'iPhone 17' to 'iPhone 17 Pro'."""
    q, n = set(tokens(query)), tokens(name)
    hits = sum(1 for t in n if t in q)
    if not hits:
        return 0
    return hits - 0.5 * (len(n) - hits)


# ---------------------------------------------------------------- the tools

class StoreTools:
    def __init__(self, odoo):
        self.odoo = odoo

    # ---- reading helpers

    def _templates(self) -> list[dict]:
        return self.odoo.search_read("product.template", [("sale_ok", "=", True)], ["name", "list_price", "categ_id"])

    def _find_template(self, produit: str) -> dict | None:
        scored = [(name_score(produit, t["name"]), t) for t in self._templates()]
        scored = [s for s in scored if s[0] > 0]
        return max(scored, key=lambda s: s[0])[1] if scored else None

    def _variants(self, tmpl_id: int) -> list[dict]:
        products = self.odoo.search_read(
            "product.product", [("product_tmpl_id", "=", tmpl_id)],
            ["product_template_attribute_value_ids", "lst_price", "free_qty"],
        )
        ptav_ids = sorted({i for p in products for i in p["product_template_attribute_value_ids"]})
        ptavs = {
            v["id"]: (v["attribute_id"][1], v["name"])
            for v in self.odoo.search_read("product.template.attribute.value", [("id", "in", ptav_ids)], ["name", "attribute_id"])
        }
        return [
            {
                "id": p["id"],
                "options": dict(ptavs[i] for i in p["product_template_attribute_value_ids"] if i in ptavs),
                "prix": p["lst_price"],
                "stock": int(p["free_qty"]),
            }
            for p in products
        ]

    @staticmethod
    def _all_options(variants: list[dict]) -> dict[str, list[str]]:
        options: dict[str, list[str]] = {}
        for v in variants:
            for attr, val in v["options"].items():
                options.setdefault(attr, [])
                if val not in options[attr]:
                    options[attr].append(val)
        return options

    def _resolve(self, produit: str, options: dict | None):
        """Finds the product and the variants that match. Returns (template, all variants, matching variants)."""
        tmpl = self._find_template(produit)
        if not tmpl:
            return None, [], []
        variants = self._variants(tmpl["id"])
        wanted = {k: v for k, v in (options or {}).items() if str(v).strip()}
        scored = [(variant_matches(v["options"], wanted), v) for v in variants]
        matching = [v for s, v in sorted(scored, key=lambda s: -s[0]) if s >= 0]
        return tmpl, variants, matching

    # ---- tool 1

    def rechercher_produits(self, recherche: str) -> dict:
        """Search the catalogue. Returns up to 5 products with their options, starting price and stock."""
        results = []
        for t in self._templates():
            score = name_score(recherche, t["name"])
            category = norm(t["categ_id"][1].split("/")[-1]) if t.get("categ_id") else ""
            if any(category.startswith(tok[:5]) for tok in tokens(recherche) if len(tok) >= 5):
                score += 1
            if score > 0:
                results.append((score, t))
        results.sort(key=lambda r: -r[0])
        out = []
        for _, t in results[:5]:
            variants = self._variants(t["id"])
            out.append({
                "produit": t["name"],
                "prix_a_partir_de": min((v["prix"] for v in variants), default=t["list_price"]),
                "options": self._all_options(variants),
                "unites_en_stock": sum(v["stock"] for v in variants),
            })
        return {"resultats": out} if out else {"resultats": [], "message": "Aucun produit trouvé pour cette recherche."}

    # ---- tool 2

    def verifier_stock(self, produit: str, options: dict | None = None) -> dict:
        """Stock and price of one product. If the exact variant is out of stock, proposes the closest ones in stock."""
        tmpl, variants, matching = self._resolve(produit, options)
        if not tmpl:
            return {"trouve": False, "message": f"Produit introuvable : {produit}. Utiliser rechercher_produits."}
        if not matching:
            return {"trouve": True, "produit": tmpl["name"], "variante_trouvee": False,
                    "options_possibles": self._all_options(variants)}

        all_attrs = set(self._all_options(variants))
        given = len(options or {})
        if len(matching) > 1 and given < len(all_attrs):
            return {
                "trouve": True, "produit": tmpl["name"], "precision_requise": True,
                "options_possibles": self._all_options(matching),
                "variantes": [{"options": v["options"], "prix": v["prix"], "stock": v["stock"]} for v in matching[:12]],
            }

        v = matching[0]
        answer = {"trouve": True, "produit": tmpl["name"], "options": v["options"], "prix": v["prix"],
                  "stock": v["stock"], "disponible": v["stock"] > 0}
        if v["stock"] <= 0:
            wanted = options or {}
            others = [o for o in variants if o["id"] != v["id"] and o["stock"] > 0]
            others.sort(key=lambda o: -max(variant_matches(o["options"], {k: w}) for k, w in wanted.items()) if wanted else 0)
            answer["alternatives"] = [{"options": o["options"], "prix": o["prix"], "stock": o["stock"]} for o in others[:3]]
        return answer

    # ---- tool 3 (writes to Odoo)

    def reserver_produit(self, produit: str, options: dict, quantite: int, nom_client: str, telephone: str) -> dict:
        """Reserves an in-stock variant for pickup: creates and confirms a sales order in Odoo."""
        phone = re.sub(r"[^\d+]", "", telephone or "")
        if not (nom_client or "").strip() or len(re.sub(r"\D", "", phone)) < 9:
            return {"reserve": False, "erreur": "Il faut le nom et un numéro de téléphone valide du client."}
        if not isinstance(quantite, int) or not 1 <= quantite <= MAX_QTY:
            return {"reserve": False, "erreur": f"Quantité entre 1 et {MAX_QTY} par réservation. Au-delà, transmettre à un vendeur."}

        tmpl, variants, matching = self._resolve(produit, options)
        all_attrs = set(self._all_options(variants))
        if not tmpl or not matching or (len(matching) > 1 and len(options or {}) < len(all_attrs)):
            return {"reserve": False, "erreur": "Variante pas assez précise. Vérifier le stock avec toutes les options d'abord."}
        v = matching[0]
        if v["stock"] < quantite:
            return {"reserve": False, "erreur": f"Stock insuffisant ({v['stock']} disponible(s))."}

        partner = self.odoo.search_read("res.partner", [("phone", "=", phone)], ["id"], limit=1)
        partner_id = partner[0]["id"] if partner else self.odoo.create("res.partner", {"name": nom_client.strip(), "phone": phone})
        order_id = self.odoo.create("sale.order", {
            "partner_id": partner_id,
            "client_order_ref": "Réservation chat",
            "order_line": [(0, 0, {"product_id": v["id"], "product_uom_qty": quantite})],
        })
        self.odoo.call("sale.order", "action_confirm", [order_id])
        order = self.odoo.search_read("sale.order", [("id", "=", order_id)], ["name", "amount_total"])[0]
        return {
            "reserve": True, "reference": order["name"], "produit": tmpl["name"], "options": v["options"],
            "quantite": quantite, "total": order["amount_total"], "retrait": STORE_INFO["retrait"],
        }

    # ---- tool 4

    def infos_magasin(self) -> dict:
        """Opening hours, address, pickup, trade-in and warranty rules."""
        return STORE_INFO

    # ---- tool 5

    def transmettre_a_un_vendeur(self, motif: str, resume: str, contact: str = "") -> dict:
        """Hands the conversation to a human (complaint, repair, trade-in value, large order...)."""
        HANDOFF_LOG.parent.mkdir(exist_ok=True)
        with HANDOFF_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"date": datetime.now(timezone.utc).isoformat(), "motif": motif,
                                "resume": resume, "contact": contact}, ensure_ascii=False) + "\n")
        return {"transmis": True, "message": "Un vendeur reprend la demande pendant les heures d'ouverture."}
