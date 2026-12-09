"""YouTube Data API v3: OAuth 2.0 (flujo web), subida reanudable, programación y estadísticas.

Cuota (dic-2026): videos.insert tiene su propio cupo por defecto de 100 subidas/día por
proyecto; el resto de llamadas consumen de las 10.000 unidades/día.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app import settings_store
from app.config import env
from app.db import session_scope
from app.models import OAuthToken

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
REDIRECT_PATH = "/oauth/youtube/callback"


def _fernet() -> Fernet:
    """SECRET_KEY puede ser una clave Fernet o cualquier frase larga (se deriva una clave)."""
    key = env().secret_key
    if not key:
        raise RuntimeError("Falta SECRET_KEY para cifrar los tokens")
    try:
        return Fernet(key.encode())
    except ValueError:
        import base64
        import hashlib

        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def _client_config() -> dict:
    e = env()
    if not (e.google_client_id and e.google_client_secret):
        raise RuntimeError("Faltan GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET")
    return {
        "web": {
            "client_id": e.google_client_id,
            "client_secret": e.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [e.public_base_url.rstrip("/") + REDIRECT_PATH],
        }
    }


def auth_url(state: str) -> tuple[str, str]:
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = env().public_base_url.rstrip("/") + REDIRECT_PATH
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
    # PKCE: guardamos el code_verifier para el callback
    return url, getattr(flow, "code_verifier", "") or ""


def finish_auth(full_callback_url: str, state: str, code_verifier: str = "") -> str:
    flow = Flow.from_client_config(_client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = env().public_base_url.rstrip("/") + REDIRECT_PATH
    if code_verifier:
        flow.code_verifier = code_verifier
    flow.fetch_token(authorization_response=full_callback_url)
    creds = flow.credentials
    if not creds.refresh_token:
        raise RuntimeError("Google no devolvió refresh_token. Revoca el acceso en myaccount.google.com y repite.")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch = yt.channels().list(part="snippet", mine=True).execute()
    items = ch.get("items", [])
    _save(creds, items[0]["id"] if items else "", items[0]["snippet"]["title"] if items else "")
    return items[0]["snippet"]["title"] if items else "(sin canal)"


def _save(creds: Credentials, channel_id: str | None = None, channel_title: str | None = None) -> None:
    blob = _fernet().encrypt(creds.to_json().encode()).decode()
    with session_scope() as s:
        row = s.get(OAuthToken, "youtube")
        if row is None:
            row = OAuthToken(provider="youtube", encrypted=blob)
            s.add(row)
        row.encrypted = blob
        if channel_id is not None:
            row.channel_id = channel_id
        if channel_title is not None:
            row.channel_title = channel_title


DEVICE_SCOPE = "https://www.googleapis.com/auth/youtube"


def device_flow(print_fn=print) -> str:
    """Conexión sin servidor ni dominio («TVs y dispositivos de entrada limitada»): se muestra un
    código, el titular lo introduce en google.com/device y se guarda el token cifrado."""
    import time

    import requests

    e = env()
    if not (e.google_client_id and e.google_client_secret):
        raise RuntimeError("Faltan GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET")
    r = requests.post("https://oauth2.googleapis.com/device/code",
                      data={"client_id": e.google_client_id, "scope": DEVICE_SCOPE}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Google rechazó la petición: {r.text}. ¿Creaste el cliente como «TVs y dispositivos de entrada limitada»?")
    d = r.json()
    print_fn(d["verification_url"], d["user_code"], d["expires_in"])
    deadline = time.time() + d["expires_in"]
    interval = d.get("interval", 5)
    while time.time() < deadline:
        time.sleep(interval)
        t = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
            "client_id": e.google_client_id, "client_secret": e.google_client_secret,
            "device_code": d["device_code"], "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        tok = t.json()
        if t.status_code == 200:
            creds = Credentials(token=tok["access_token"], refresh_token=tok.get("refresh_token"),
                                token_uri="https://oauth2.googleapis.com/token", client_id=e.google_client_id,
                                client_secret=e.google_client_secret, scopes=[DEVICE_SCOPE])
            if not creds.refresh_token:
                raise RuntimeError("Google no devolvió refresh_token")
            yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
            items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
            title = items[0]["snippet"]["title"] if items else "(sin canal)"
            _save(creds, items[0]["id"] if items else "", title)
            return title
        err = tok.get("error")
        if err == "slow_down":
            interval += 5
        elif err != "authorization_pending":
            raise RuntimeError(f"Autorización cancelada o fallida: {tok}")
    raise RuntimeError("El código caducó sin que se autorizara")


def connected_channel() -> dict | None:
    with session_scope() as s:
        row = s.get(OAuthToken, "youtube")
        if not row:
            return None
        return {"id": row.channel_id, "title": row.channel_title, "updated_at": row.updated_at}


def _creds() -> Credentials:
    with session_scope() as s:
        row = s.get(OAuthToken, "youtube")
        if not row:
            raise RuntimeError("Canal de YouTube no conectado (Integraciones → Conectar YouTube)")
        info = json.loads(_fernet().decrypt(row.encrypted.encode()))
    # se usan los permisos realmente concedidos (web: upload+readonly; código de dispositivo: youtube)
    creds = Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
    if not creds.valid:
        creds.refresh(Request())
        _save(creds)
    return creds


def service():
    return build("youtube", "v3", credentials=_creds(), cache_discovery=False)


def upload(video_path: Path, meta: dict, publish_at: datetime | None, thumbnail: Path | None = None,
           privacy: str = "public") -> str:
    cfg = settings_store.get_all()
    tags = list(dict.fromkeys((meta.get("tags") or []) + cfg["youtube_default_tags"]))
    # Límite de YouTube: 500 caracteres en total para tags
    while len(",".join(tags)) > 480:
        tags.pop()
    status: dict = {
        "selfDeclaredMadeForKids": False,
        # divulgación de contenido realista generado con IA (modo vídeo IA)
        "containsSyntheticMedia": bool(meta.get("synthetic_media", True)),
        "embeddable": True,
        "license": "youtube",
    }
    if publish_at and publish_at > datetime.now(timezone.utc):
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    else:
        status["privacyStatus"] = privacy
    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta["description"][:4900],
            "tags": tags,
            "categoryId": cfg["youtube_category_id"],
            "defaultLanguage": "es",
            "defaultAudioLanguage": "es-ES",
        },
        "status": status,
    }
    yt = service()
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk(num_retries=5)
    vid = resp["id"]
    if thumbnail and thumbnail.exists():
        try:  # requiere canal verificado por teléfono; en Shorts YouTube puede no mostrarla
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumbnail), mimetype="image/jpeg")).execute()
        except Exception as exc:  # noqa: BLE001
            from app.logs import log
            log(f"No se pudo poner miniatura: {exc}", "warn", step="youtube")
    return vid


def unschedule(video_id: str) -> None:
    """Retira un vídeo programado: queda privado y sin fecha (se puede recuperar desde YouTube Studio)."""
    service().videos().update(part="status", body={"id": video_id, "status": {
        "privacyStatus": "private", "selfDeclaredMadeForKids": False}}).execute()


def video_stats(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    yt = service()
    for i in range(0, len(ids), 50):
        r = yt.videos().list(part="statistics,status", id=",".join(ids[i:i + 50])).execute()
        for it in r.get("items", []):
            out[it["id"]] = {**it.get("statistics", {}), "privacyStatus": it["status"]["privacyStatus"]}
    return out


def channel_stats() -> dict:
    r = service().channels().list(part="statistics,snippet", mine=True).execute()
    it = r["items"][0]
    return {"title": it["snippet"]["title"], **it["statistics"]}
