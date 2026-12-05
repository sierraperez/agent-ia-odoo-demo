# Agent IA connecté à Odoo : démo d'un magasin

Un assistant IA qui ne se contente pas de répondre aux questions : **il vérifie le stock réel dans Odoo, propose des alternatives quand un produit est épuisé et crée la commande**, après confirmation du client.

Le magasin, **Mobilis** (smartphones, ordinateurs, tablettes, accessoires), est fictif. Odoo, le stock et les commandes sont réels : tout tourne sur une instance Odoo 18 locale.

Projet réalisé par [EpexIA](https://www.epexia.fr), automatisation IA et n8n pour les PME.

![Le client confirme la réservation dans le chat](docs/confirmation.png)

## Ce que montre la démo

1. Le client demande : « Vous avez l'iPhone 17 en bleu 256 Go ? »
2. L'agent interroge Odoo. Cette variante est épuisée : il propose les couleurs en stock, au même prix.
3. Le client choisit, donne son nom et son téléphone.
4. **L'agent s'arrête et demande une confirmation** avec un récapitulatif. Rien n'est écrit dans Odoo avant le « Oui ».
5. Après confirmation, la commande est créée dans Odoo et le client reçoit sa référence.

| Dans le chat | Dans Odoo |
|---|---|
| ![Réservation confirmée avec la référence](docs/reservation.png) | ![La commande créée dans Odoo Ventes](docs/commande-odoo.png) |

La case **« Coulisses de l'agent »** affiche les outils appelés et ce qu'Odoo a répondu, pour voir l'agent travailler.

## Pourquoi c'est plus qu'un chatbot

- **Les données viennent d'Odoo, pas du modèle.** Prix, couleurs, capacités et stock sont lus en direct. Le modèle n'a pas le droit d'en inventer.
- **Les règles métier sont dans le code, pas dans le prompt.** L'agent peut lire le catalogue, réserver et transmettre à un vendeur. Il ne peut pas modifier un prix, supprimer quoi que ce soit ni réserver un produit absent du stock. Maximum 3 unités par réservation, nom et téléphone obligatoires (`agent/tools.py`).
- **Un humain valide avant toute écriture.** La réservation passe par une pause du graphe (`interrupt` de LangGraph) et ne reprend qu'avec la réponse du client.
- **Il sait passer la main.** Réparation, reprise d'un ancien appareil, demande professionnelle : il transmet à un vendeur au lieu d'improviser.
- **Il garde le fil de la conversation**, par session.

## Comment ça marche

```
 Page web (web/index.html)
        │  POST /api/chat, /api/confirm
        ▼
 FastAPI (agent/app.py)
        │
        ▼
 Graphe LangGraph (agent/graph.py)          Claude (Anthropic)
   agent ──► outils ──► agent ──► réponse   ◄── décide quoi faire
     │
     └──► confirmation (pause) ──► oui : outils / non : agent
        │
        ▼  MCP (stdio)
 Serveur MCP (agent/mcp_server.py)
        │  5 outils : rechercher_produits, verifier_stock, reserver_produit,
        │             infos_magasin, transmettre_a_un_vendeur
        ▼
 Règles métier (agent/tools.py) ──► Odoo JSON-RPC (agent/odoo_client.py) ──► Odoo 18
```

- **Claude** lit la conversation et choisit l'outil à appeler.
- **Les outils sont exposés en MCP** (Model Context Protocol). Le même serveur peut donc servir à un autre client MCP, par exemple Claude Desktop.
- **Odoo** gère le catalogue, les variantes, le stock et les commandes de vente.

## Stack

Python · LangGraph · LangChain (Anthropic, MCP adapters) · MCP · FastAPI · Odoo 18 (Ventes + Inventaire) · PostgreSQL · Docker

## Lancer la démo en local

Prérequis : Docker, Python 3.11 ou plus récent, une clé API Anthropic.

```bash
# 1. Odoo 18 + PostgreSQL (crée la base "mobilis" avec Ventes et Inventaire)
docker compose up -d                      # http://localhost:8069  (admin / admin)

# 2. Environnement Python
python -m venv .venv
.venv/Scripts/activate                    # Windows ; sous macOS/Linux : source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuration
cp .env.example .env                      # puis renseignez ANTHROPIC_API_KEY

# 4. Catalogue fictif dans Odoo (produits, variantes, stock, en euros)
python -m scripts.seed_odoo

# 5. L'agent
python -m uvicorn agent.app:app --port 8000   # http://localhost:8000
```

Variables utiles dans `.env` : `ODOO_URL` (par défaut `http://localhost:8069`), `ODOO_DB`, `ODOO_USER`, `ODOO_PASSWORD`, et `AGENT_MODEL` pour changer de modèle Claude.

Ne publiez jamais votre fichier `.env` : il est exclu par `.gitignore`.

## Tests

```bash
python -m pytest
```

Les tests couvrent la correspondance des produits et des options (« bleu » trouve « Bleu brume », « 256 » trouve « 256 Go ») et les règles de réservation. Ils tournent sur un faux Odoo (`tests/fake_odoo.py`), sans réseau.

## Structure

```
agent/
  app.py          API web et page du magasin
  graph.py        graphe LangGraph et prompt de l'agent
  mcp_server.py   outils exposés en MCP
  tools.py        règles métier (ce que l'agent a le droit de faire)
  odoo_client.py  client JSON-RPC Odoo
scripts/seed_odoo.py   remplit Odoo avec data/catalogue.json
web/index.html         le site du magasin et le chat
tests/                 tests unitaires
docker-compose.yml     Odoo 18 + PostgreSQL
```

## Limites de la démo

- **La mémoire des conversations est en RAM** (`InMemorySaver`) : elle s'efface au redémarrage. En production, elle passerait sur PostgreSQL ou SQLite, avec une durée de conservation.
- **Il n'y a ni authentification ni limite de requêtes** : la démo est faite pour tourner en local.
- **Les transmissions à un vendeur sont écrites dans un fichier local.** En production, elles iraient vers un email, Slack, le CRM ou une activité Odoo.

## Adapter à votre entreprise

Le même principe fonctionne avec votre propre Odoo, ou avec un CRM, un ERP ou une boutique en ligne :
- un agent qui consulte vos données réelles ;
- des règles métier écrites dans le code ;
- une validation humaine avant chaque action.

Pour en parler, demandez un diagnostic gratuit sur [epexia.fr](https://www.epexia.fr).
