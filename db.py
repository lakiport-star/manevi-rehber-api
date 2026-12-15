"""Veritabanı erişimi: tüm iş Postgres fonksiyonlarında, burada sadece RPC çağrısı var.

Üretimde Supabase (supabase-py) kullanılır. Testlerde aynı arayüzü sağlayan
PsycopgRepo doğrudan Postgres'e bağlanır.
"""
from __future__ import annotations

import json
import os
from typing import Any, Protocol


class Repo(Protocol):
    def rpc(self, fn: str, params: dict[str, Any]) -> Any: ...


class SupabaseRepo:
    def __init__(self) -> None:
        from supabase import create_client  # pip install supabase

        # Render'da zaten tanımlı olan SUPABASE_KEY çalışmaya devam eder.
        # /admin/fill-schedule kullanılacaksa SUPABASE_SERVICE_KEY (service_role) ekleyin;
        # bu anahtar SADECE Render'da durur, uygulamaya asla gömülmez.
        key = os.environ.get("SUPABASE_SERVICE_KEY") or os.environ["SUPABASE_KEY"]
        self._client = create_client(os.environ["SUPABASE_URL"], key)

    def rpc(self, fn: str, params: dict[str, Any]) -> Any:
        return self._client.rpc(fn, params).execute().data


class PsycopgRepo:
    """Yerel test / doğrudan Postgres bağlantısı için."""

    def __init__(self, dsn: str) -> None:
        import psycopg

        self._conn = psycopg.connect(dsn, autocommit=True)

    def rpc(self, fn: str, params: dict[str, Any]) -> Any:
        from psycopg import sql

        args = sql.SQL(", ").join(
            sql.SQL("{} => {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in params
        )
        query = sql.SQL("select {}({})").format(sql.Identifier(fn), args)
        with self._conn.cursor() as cur:
            cur.execute(query, params)
            value = cur.fetchone()[0]
        return json.loads(value) if isinstance(value, str) else value

    def execute(self, query: str, params: tuple | None = None) -> list[tuple]:
        with self._conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else []
