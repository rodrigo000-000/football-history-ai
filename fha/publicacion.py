"""Protección de la publicación (fase 5): FOOTBALL HISTORY AI solo sube a su propio canal."""
from __future__ import annotations

from app import settings_store
from app.providers import youtube

PROHIBIDOS = ("expedientes",)


class CanalEquivocado(RuntimeError):
    pass


def comprobar_canal() -> dict:
    """Pregunta a YouTube a qué canal pertenece el token (1 unidad de cuota) y lo compara con el guardado."""
    items = youtube.service().channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        raise CanalEquivocado("La cuenta conectada no tiene canal de YouTube")
    real = {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}
    if any(p in real["title"].lower() for p in PROHIBIDOS):
        raise CanalEquivocado(f"El token pertenece a «{real['title']}», que no es FOOTBALL HISTORY AI")
    esperado = settings_store.get("fha_canal_id")
    if not esperado:
        conectado = youtube.connected_channel()
        esperado = conectado["id"] if conectado else ""
        if esperado:
            settings_store.set_value("fha_canal_id", esperado)
    if esperado and real["id"] != esperado:
        raise CanalEquivocado(f"El token pertenece al canal {real['id']}, no al {esperado} conectado")
    return real


def aplicar() -> None:
    original = youtube.upload

    def upload_seguro(*args, **kwargs):
        comprobar_canal()
        return original(*args, **kwargs)

    youtube.upload = upload_seguro
