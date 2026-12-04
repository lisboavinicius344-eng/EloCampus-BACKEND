"""Endereço público da API, para os links que a API devolve ao navegador."""
import os

from flask import request


def api(caminho):
    """Endereço completo de uma rota da API (ex.: "/documentos/3/arquivo").

    Use API_PUBLIC_URL para fixar a base. Sem ela, usa o endereço pelo qual
    a requisição chegou (atrás do proxy do Easypanel, via X-Forwarded-Proto).
    """
    base = os.getenv("API_PUBLIC_URL", "").strip().rstrip("/")

    if not base:
        esquema = (request.headers.get("X-Forwarded-Proto") or request.scheme)
        esquema = esquema.split(",")[0].strip().lower()
        esquema = esquema if esquema in ("http", "https") else "https"
        base = f"{esquema}://{request.host}/api"

    return f"{base}{caminho}"
