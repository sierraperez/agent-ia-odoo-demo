"""Thin client for Odoo's external API (JSON-RPC).

Every read and write the agent makes to Odoo goes through this class.
It knows nothing about the business: tools.py decides WHAT may be done.
"""
import json
import os
import urllib.request

from dotenv import load_dotenv


class OdooError(RuntimeError):
    pass


class Odoo:
    def __init__(self, url: str, db: str, user: str, password: str):
        self.url = url.rstrip("/")
        self.db = db
        self.password = password
        self.uid = self._rpc("common", "authenticate", [db, user, password, {}])
        if not self.uid:
            raise OdooError("Odoo login failed: check ODOO_DB, ODOO_USER and ODOO_PASSWORD in .env")

    @classmethod
    def from_env(cls) -> "Odoo":
        load_dotenv()
        return cls(
            os.getenv("ODOO_URL", "http://localhost:8069"),
            os.getenv("ODOO_DB", "mobilis"),
            os.getenv("ODOO_USER", "admin"),
            os.getenv("ODOO_PASSWORD", "admin"),
        )

    def _rpc(self, service: str, method: str, args: list):
        payload = {"jsonrpc": "2.0", "method": "call", "params": {"service": service, "method": method, "args": args}}
        req = urllib.request.Request(
            f"{self.url}/jsonrpc",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            answer = json.loads(resp.read())
        if answer.get("error"):
            err = answer["error"]
            raise OdooError(err.get("data", {}).get("message") or err.get("message", "Odoo error"))
        return answer.get("result")

    def call(self, model: str, method: str, *args, **kwargs):
        """Call any model method, e.g. call('sale.order', 'action_confirm', [7])."""
        return self._rpc("object", "execute_kw", [self.db, self.uid, self.password, model, method, list(args), kwargs])

    def search_read(self, model: str, domain: list, fields: list, **kwargs) -> list[dict]:
        return self.call(model, "search_read", domain, fields=fields, **kwargs)

    def create(self, model: str, values: dict, **kwargs) -> int:
        return self.call(model, "create", values, **kwargs)

    def write(self, model: str, ids: list[int], values: dict) -> bool:
        return self.call(model, "write", ids, values)
