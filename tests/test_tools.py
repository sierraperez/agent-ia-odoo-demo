"""Business rules of the agent's tools, checked without Odoo. Run: python -m pytest -q"""
from agent.tools import StoreTools, name_score, value_score
from tests.fake_odoo import FakeOdoo


def tools():
    return StoreTools(FakeOdoo())


def test_value_matching_is_tolerant():
    assert value_score("256", "256 Go") == 1
    assert value_score("bleu", "Bleu brume") == 1
    assert value_score("Noir", "noir") == 2
    assert value_score("rouge", "Noir") == 0


def test_iphone_17_does_not_pick_the_pro():
    assert name_score("iphone 17", "iPhone 17") > name_score("iphone 17", "iPhone 17 Pro")


def test_search_by_category_finds_computers():
    names = [r["produit"] for r in tools().rechercher_produits("un ordinateur portable")["resultats"]]
    assert any("MacBook" in n for n in names)


def test_exact_variant_in_stock():
    r = tools().verifier_stock("iPhone 17", {"capacite": "256 Go", "couleur": "Noir"})
    assert r["disponible"] is True and r["stock"] == 12 and r["prix"] == 969


def test_out_of_stock_variant_proposes_alternatives():
    r = tools().verifier_stock("iPhone 17", {"capacite": "256", "couleur": "bleu"})
    assert r["disponible"] is False
    assert r["alternatives"] and all(a["stock"] > 0 for a in r["alternatives"])


def test_vague_request_asks_for_details():
    r = tools().verifier_stock("MacBook Air", {"couleur": "Minuit"})
    assert r["precision_requise"] is True
    assert set(r["options_possibles"]) == {"Mémoire", "Stockage", "Couleur"}


def test_unknown_product():
    assert tools().verifier_stock("Nokia 3310")["trouve"] is False


def test_reservation_creates_order_and_lowers_stock():
    t = tools()
    r = t.reserver_produit("iPhone 17", {"c": "256 Go", "col": "Noir"}, 2, "Léa Martin", "06 12 34 56 78")
    assert r["reserve"] is True and r["reference"].startswith("S") and r["total"] == 2 * 969
    assert t.verifier_stock("iPhone 17", {"c": "256 Go", "col": "Noir"})["stock"] == 10


def test_reservation_rules():
    t = tools()
    ok = {"c": "256 Go", "col": "Noir"}
    assert t.reserver_produit("iPhone 17", ok, 4, "Léa", "0612345678")["reserve"] is False      # too many
    assert t.reserver_produit("iPhone 17", ok, 1, "", "0612345678")["reserve"] is False         # no name
    assert t.reserver_produit("iPhone 17", ok, 1, "Léa", "123")["reserve"] is False             # bad phone
    assert t.reserver_produit("iPhone 17", {"col": "Noir"}, 1, "Léa", "0612345678")["reserve"] is False  # vague
    sold_out = {"c": "256 Go", "col": "Bleu brume"}
    assert t.reserver_produit("iPhone 17", sold_out, 1, "Léa", "0612345678")["reserve"] is False  # no stock
