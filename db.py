"""Veritabanı erişimi: tüm iş Postgres fonksiyonlarında, burada sadece RPC çağrısı var.

Üretimde Supabase (supabase-py) kullanılır. Testlerde aynı arayüzü sağlayan
PsycopgRepo doğrudan Postgres'e bağlanır.
"""
from __future__ import annotations

import json
import os
from typing import Any, Protocol


class Repo(Protocol):
    def rpc(self, fn: str, params: dict[str, Any]) -> Any:
        """Herkese açık okuma (anon yetkisi yeterli olmalı)."""
        ...

    def admin_rpc(self, fn: str, params: dict[str, Any]) -> Any:
        """Yazma gerektiren yönetici işlemi (service_role)."""
        ...


class SupabaseRepo:
    """Okumalar SUPABASE_KEY (anon) ile, yönetici işlemi SUPABASE_SERVICE_KEY ile yapılır.

    service_role anahtarı RLS'yi atlar; bu yüzden herkese açık uç noktalarda
    kullanılmaz. SUPABASE_SERVICE_KEY SADECE Render'da durur, uygulamaya asla gömülmez.
    """

    def __init__(self) -> None:
        from supabase import create_client  # pip install supabase

        self._url = os.environ["SUPABASE_URL"]
        self._client = create_client(self._url, os.environ["SUPABASE_KEY"])
        self._admin_client = None

    def rpc(self, fn: str, params: dict[str, Any]) -> Any:
        return self._client.rpc(fn, params).execute().data

    def admin_rpc(self, fn: str, params: dict[str, Any]) -> Any:
        if self._admin_client is None:
            from supabase import create_client

            service_key = os.environ.get("SUPABASE_SERVICE_KEY")
            if not service_key:
                raise RuntimeError("SUPABASE_SERVICE_KEY tanımlı değil")
            self._admin_client = create_client(self._url, service_key)
        return self._admin_client.rpc(fn, params).execute().data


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

    def admin_rpc(self, fn: str, params: dict[str, Any]) -> Any:
        return self.rpc(fn, params)

    def execute(self, query: str, params: tuple | None = None) -> list[tuple]:
        with self._conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else []
