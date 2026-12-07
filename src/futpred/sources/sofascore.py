"""Coletor Sofascore (API JSON interna do site).

- Usa curl_cffi para imitar o TLS do Chrome (requests puro recebe 403).
- Toda resposta vai para bronze.raw_payload; uma segunda chamada ao mesmo
  endpoint lê do banco e não gasta requisição (use refresh=True para forçar).
- Pausa aleatória entre requisições para não ser bloqueado.

Atenção: API não oficial — endpoints podem mudar sem aviso, e os termos de
uso do Sofascore não permitem coleta automatizada. Uso pessoal.
"""
from __future__ import annotations

import json
import random
import time
from datetime import datetime, timezone

import duckdb

BASE = "https://api.sofascore.com/api/v1"
SOURCE = "sofascore"


class SofascoreClient:
    def __init__(self, con: duckdb.DuckDBPyConnection, min_wait: float = 1.5,
                 max_wait: float = 3.5, session=None):
        self.con = con
        self.min_wait, self.max_wait = min_wait, max_wait
        self._session = session
        self._last = 0.0

    # ------------------------------------------------------------------ http
    @property
    def session(self):
        if self._session is None:
            from curl_cffi import requests as cffi  # import tardio: testes não precisam
            self._session = cffi.Session(impersonate="chrome")
        return self._session

    def _cached(self, endpoint: str):
        row = self.con.execute(
            "SELECT status_code, payload FROM bronze.raw_payload WHERE source=? AND endpoint=?",
            [SOURCE, endpoint],
        ).fetchone()
        if row is None:
            return None
        status, payload = row
        return status, (json.loads(payload) if payload else None)

    def get(self, endpoint: str, refresh: bool = False) -> dict | None:
        """GET com cache. Retorna None para 404 (ex.: jogo sem estatísticas)."""
        if not refresh:
            hit = self._cached(endpoint)
            if hit is not None:
                return hit[1] if hit[0] == 200 else None

        for attempt in range(4):
            wait = random.uniform(self.min_wait, self.max_wait) - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            resp = self.session.get(BASE + endpoint, timeout=30)
            self._last = time.time()
            if resp.status_code in (403, 429, 503):
                time.sleep(30 * (attempt + 1))  # backoff
                continue
            break

        payload = resp.json() if resp.status_code == 200 else None
        self.con.execute(
            "INSERT OR REPLACE INTO bronze.raw_payload VALUES (?, ?, ?, ?, ?)",
            [SOURCE, endpoint, datetime.now(timezone.utc).replace(tzinfo=None),
             resp.status_code, json.dumps(payload) if payload is not None else None],
        )
        if resp.status_code not in (200, 404):
            raise RuntimeError(f"Sofascore {resp.status_code} em {endpoint}")
        return payload

    # ------------------------------------------------------------- endpoints
    def search(self, query: str) -> dict | None:
        from urllib.parse import quote
        return self.get(f"/search/unique-tournaments?q={quote(query)}&page=0", refresh=True)

    def seasons(self, ut_id: int) -> list[dict]:
        data = self.get(f"/unique-tournament/{ut_id}/seasons", refresh=True) or {}
        return data.get("seasons", [])

    def finished_events(self, ut_id: int, season_id: int) -> list[dict]:
        """Todos os jogos já disputados da temporada (pagina /events/last/N)."""
        events, page = [], 0
        while True:
            # página 0 muda conforme a rodada avança -> sempre atualiza
            data = self.get(f"/unique-tournament/{ut_id}/season/{season_id}/events/last/{page}",
                            refresh=(page == 0)) or {}
            events.extend(data.get("events", []))
            if not data.get("hasNextPage"):
                break
            page += 1
        return [e for e in events if e.get("status", {}).get("type") == "finished"]

    def event_statistics(self, event_id: int) -> dict | None:
        return self.get(f"/event/{event_id}/statistics")

    def event_lineups(self, event_id: int) -> dict | None:
        return self.get(f"/event/{event_id}/lineups")

    def event_incidents(self, event_id: int) -> dict | None:
        return self.get(f"/event/{event_id}/incidents")

    def event_managers(self, event_id: int) -> dict | None:
        return self.get(f"/event/{event_id}/managers")

    def player(self, player_id: int, refresh: bool = False) -> dict | None:
        return self.get(f"/player/{player_id}", refresh=refresh)

    def player_transfers(self, player_id: int, refresh: bool = False) -> dict | None:
        return self.get(f"/player/{player_id}/transfer-history", refresh=refresh)

    def manager(self, manager_id: int, refresh: bool = False) -> dict | None:
        return self.get(f"/manager/{manager_id}", refresh=refresh)
