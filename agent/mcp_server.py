"""MCP server: exposes the store tools (agent/tools.py) to any MCP client.

The agent (agent/app.py) starts it as a child process and talks to it over stdio.
The docstrings below are what the language model reads to decide which tool to call.
Run alone for debugging:  python -m agent.mcp_server
"""
from mcp.server.fastmcp import FastMCP

from agent.odoo_client import Odoo
from agent.tools import StoreTools

mcp = FastMCP("mobilis-odoo")
_store: StoreTools | None = None


def store() -> StoreTools:
    global _store
    if _store is None:
        _store = StoreTools(Odoo.from_env())
    return _store


@mcp.tool()
def rechercher_produits(recherche: str) -> dict:
    """Cherche dans le catalogue du magasin (smartphones, ordinateurs, tablettes, accessoires).
    Renvoie jusqu'à 5 produits avec le prix de départ, les options disponibles (couleur, capacité, mémoire...)
    et le nombre d'unités en stock. À utiliser quand le client cherche un type de produit ou une marque."""
    return store().rechercher_produits(recherche)


@mcp.tool()
def verifier_stock(produit: str, options: dict[str, str] | None = None) -> dict:
    """Vérifie le stock et le prix d'un produit précis.
    `options` : les choix du client, par ex. {"Capacité": "256 Go", "Couleur": "Noir"}.
    Si precision_requise=true, demander au client les options manquantes listées.
    Si la variante est épuisée, la réponse contient des alternatives en stock à proposer."""
    return store().verifier_stock(produit, options)


@mcp.tool()
def reserver_produit(produit: str, options: dict[str, str], quantite: int, nom_client: str, telephone: str) -> dict:
    """Réserve une variante en stock pour retrait au magasin (crée et confirme une commande dans Odoo).
    N'appeler qu'avec toutes les options de la variante, la quantité (1 à 3), le nom et le téléphone du client.
    Le client doit confirmer la réservation : l'application lui demande avant d'exécuter."""
    return store().reserver_produit(produit, options, quantite, nom_client, telephone)


@mcp.tool()
def infos_magasin() -> dict:
    """Adresse, horaires, conditions de retrait, reprise des anciens appareils et garantie."""
    return store().infos_magasin()


@mcp.tool()
def transmettre_a_un_vendeur(motif: str, resume: str, contact: str = "") -> dict:
    """Transmet la demande à un vendeur humain : réclamation, réparation, estimation de reprise,
    commande de plus de 3 unités, demande professionnelle, ou toute question hors catalogue."""
    return store().transmettre_a_un_vendeur(motif, resume, contact)


if __name__ == "__main__":
    mcp.run()  # stdio
