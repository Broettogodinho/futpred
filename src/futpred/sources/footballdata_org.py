"""football-data.org (API v4) — jogos e placares, com chave grátis.

- Plano grátis: 10 requisições/min; a Série A (código BSA) vem com 2017+.
- Uma requisição traz a temporada inteira (/competitions/BSA/matches?season=2025).
- Chave em FOOTBALL_DATA_ORG_KEY (variável de ambiente ou arquivo .env na raiz).
- Toda resposta vai para bronze.raw_payload (source='football-data.org').
- Sem estatísticas de jogo: serve de base de jogos para o modelo (Elo + forma por gols).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb

BASE = "https://api.football-data.org/v4"
SOURCE = "football-data.org"
ROOT = Path(__file__).resolve().parents[3]
WINNER = {"HOME_TEAM": 1, "AWAY_TEAM": 2, "DRAW": 3}


def api_key() -> str:
    key = os.environ.get("FOOTBALL_DATA_ORG_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("FOOTBALL_DATA_ORG_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("Defina FOOTBALL_DATA_ORG_KEY no .env (chave grátis em football-data.org).")
    return key


class FootballDataOrgClient:
    def __init__(self, con: duckdb.DuckDBPyConnection, key: str | None = None,
                 min_interval: float = 6.5, session=None):
        self.con = con
        self.key = key
        self.min_interval = min_interval  # 60 s / 10 req, com folga
        self._session = session
        self._last = 0.0

    @property
    def session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers["X-Auth-Token"] = self.key or api_key()
        return self._session

    def get(self, endpoint: str, refresh: bool = False) -> dict | None:
        """GET com cache. Retorna None para 403/404 (ex.: temporada fora do plano)."""
        if not refresh:
            row = self.con.execute(
                "SELECT status_code, payload FROM bronze.raw_payload WHERE source=? AND endpoint=?",
                [SOURCE, endpoint]).fetchone()
            if row is not None and row[0] == 200:
                return json.loads(row[1])

        for _ in range(3):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            resp = self.session.get(BASE + endpoint, timeout=30)
            self._last = time.time()
            if resp.status_code != 429:
                break
            # limite por minuto estourado: a API diz quantos segundos faltam
            time.sleep(int(resp.headers.get("X-RequestCounter-Reset", 60)) + 1)

        payload = resp.json() if resp.status_code == 200 else None
        self.con.execute(
            "INSERT OR REPLACE INTO bronze.raw_payload VALUES (?, ?, ?, ?, ?)",
            [SOURCE, endpoint, datetime.now(timezone.utc).replace(tzinfo=None),
             resp.status_code, json.dumps(payload) if payload is not None else None])
        if resp.status_code in (403, 404):
            return None
        if resp.status_code != 200:
            raise RuntimeError(f"football-data.org {resp.status_code} em {endpoint}: {resp.text[:200]}")
        return payload

    def seasons(self, code: str) -> list[str]:
        data = self.get(f"/competitions/{code}", refresh=True) or {}
        return sorted(s["startDate"][:4] for s in data.get("seasons", []))

    def matches(self, code: str, season: str, refresh: bool = False) -> dict | None:
        return self.get(f"/competitions/{code}/matches?season={season}", refresh=refresh)


# ------------------------------------------------------------------ parsing
def parse_matches(payload: dict, competition_key: str) -> tuple[list[dict], list[dict]]:
    """Payload de /competitions/{code}/matches -> (times, jogos) no formato silver."""
    teams: dict[str, dict] = {}
    matches = []
    for m in payload.get("matches", []):
        home, away = m["homeTeam"], m["awayTeam"]
        if home.get("id") is None or away.get("id") is None:
            continue  # jogo de mata-mata com times ainda indefinidos
        for t in (home, away):
            tid = f"fdo:{t['id']}"
            teams[tid] = {"team_id": tid, "name": t.get("name") or t.get("shortName"),
                          "country": (m.get("area") or {}).get("code")}
        score = m.get("score") or {}
        ft, ht = score.get("fullTime") or {}, score.get("halfTime") or {}
        finished = m.get("status") == "FINISHED"
        matches.append({
            "match_id": f"fdo:{m['id']}",
            "source": SOURCE,
            "competition_key": competition_key,
            "season_label": str((m.get("season") or {}).get("startDate", "")[:4]),
            "kickoff_utc": datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
                                   .replace(tzinfo=None),
            "round_label": str(m["matchday"]) if m.get("matchday") is not None else m.get("stage"),
            "is_knockout": m.get("stage") not in (None, "REGULAR_SEASON"),
            "home_team_id": f"fdo:{home['id']}",
            "away_team_id": f"fdo:{away['id']}",
            "home_goals": ft.get("home") if finished else None,
            "away_goals": ft.get("away") if finished else None,
            "home_goals_ht": ht.get("home") if finished else None,
            "away_goals_ht": ht.get("away") if finished else None,
            "status": "finished" if finished else str(m.get("status", "")).lower(),
            "winner_code": WINNER.get(score.get("winner")) if finished else None,
        })
    return list(teams.values()), matches


def ingest(con: duckdb.DuckDBPyConnection, client: FootballDataOrgClient, competition_key: str,
           code: str, seasons: list[str] | None = None, first_season: int = 2016,
           refresh_current: bool = True) -> dict[str, int]:
    """Baixa e grava as temporadas pedidas. Retorna {temporada: jogos gravados}."""
    from ..db import upsert
    available = client.seasons(code)
    wanted = [s for s in (seasons or available) if int(s) >= first_season]
    current = max(available) if available else None
    out = {}
    for season in sorted(wanted):
        if season not in available:
            out[season] = 0
            continue
        payload = client.matches(code, season, refresh=refresh_current and season == current)
        if payload is None:
            out[season] = 0
            continue
        teams, matches = parse_matches(payload, competition_key)
        upsert(con, "silver.team", teams)
        upsert(con, "silver.match", matches)
        out[season] = len(matches)
    return out
