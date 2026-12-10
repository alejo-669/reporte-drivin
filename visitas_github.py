"""
visitas_github.py — Guarda TODAS las pasadas de cada camión por sala
=====================================================================
La API de Drivin (/pods) solo entrega la ÚLTIMA pasada por sala: si un camión
llega, se va y vuelve, la primera llegada se pierde. Esta app ya saca una foto
cada 10 minutos (load_data) y la guarda en espera_historica.db, pero esa base
vive dentro de Streamlit Cloud: se pierde al reiniciar y nadie más la puede leer.

Este módulo toma cada foto y guarda las pasadas del día en el repo PRIVADO de
respaldo:  drivin-historico/visitas/AAAA-MM-DD.json.gz
  - una fila por pasada: camión, vuelta, sala (address_code), llegada, salida
    y tiempo en sala (tracked_service_time)
  - se sube como máximo cada 10 minutos y solo si hubo pasadas nuevas o
    tiempos que crecieron (de noche no genera commits)
  - antes de subir, junta lo que ya estaba en el repo: si la app se reinicia
    no se pierde lo del día

Lo lee el reporte de rechazo (descargar_drivin.py) para contar la historia de
cada rechazo por horario con todas las pasadas y la espera total en sala.

Secrets en Streamlit Cloud (Settings → Secrets):
    VISITAS_TOKEN  = "github_pat_..."   # token con permiso de ESCRITURA
                                        # (Contents: Read and write) solo
                                        # sobre drivin-historico
    HISTORICO_REPO = "alejo-669/drivin-historico"   # ya existe
Sin VISITAS_TOKEN el módulo no hace nada y la app sigue igual que antes.
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

TZ_CHILE = ZoneInfo("America/Santiago")
REPO_DEF = "alejo-669/drivin-historico"
CARPETA_LOCAL = "visitas_local"      # copia local en el contenedor de Streamlit
CADA_SEG = 600                       # subir como máximo cada 10 minutos
API = "https://api.github.com/repos/{repo}/contents/visitas/{fecha}.json.gz"

_lock = threading.Lock()
_ultimo_subido: dict[str, float] = {}     # fecha -> momento de la última subida
_pendiente: set[str] = set()              # fechas con cambios sin subir


# ── Configuración ───────────────────────────────────────────
def _secreto(nombre: str) -> str:
    try:
        import streamlit as st
        valor = st.secrets[nombre]
    except Exception:
        valor = os.environ.get(nombre, "")
    return str(valor or "").strip()


def configurado() -> bool:
    return bool(_secreto("VISITAS_TOKEN"))


def _repo() -> str:
    return _secreto("HISTORICO_REPO") or REPO_DEF


def _headers() -> dict:
    return {"Authorization": f"Bearer {_secreto('VISITAS_TOKEN')}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


# ── Pasadas ─────────────────────────────────────────────────
def _clave(v: dict) -> str:
    """Una pasada = camión + vuelta + sala + hora de llegada."""
    return f"{v.get('vehicle_code')}|{v.get('trip_number')}|{v.get('address_code')}|{v.get('tracked_arrival')}"


def extraer(records: list) -> list[dict]:
    """Pasadas con llegada GPS de lo que entregó la API en esta foto."""
    ahora = datetime.now(TZ_CHILE).isoformat(timespec="seconds")
    out = []
    for r in records or []:
        if not r.get("tracked_arrival"):
            continue
        out.append({
            "planned_date": r.get("planned_date"),
            "schema_name": r.get("schema_name"),
            "vehicle_code": r.get("vehicle_code"),
            "trip_number": r.get("trip_number"),
            "address_code": str(r.get("address_code") or "").strip(),
            "address_name": r.get("address_name"),
            "tracked_arrival": r.get("tracked_arrival"),
            "tracked_leave": r.get("tracked_leave"),
            "tracked_service_time": r.get("tracked_service_time"),
            "visto_primero": ahora,
            "visto_ultimo": ahora,
        })
    return out


def juntar(base: dict, nuevas: list[dict]) -> bool:
    """Suma las pasadas nuevas a base {clave: pasada}. De una pasada ya vista
    se queda con el mayor tiempo en sala y su salida. Devuelve True si cambió algo."""
    cambio = False
    for v in nuevas:
        k = _clave(v)
        a = base.get(k)
        if a is None:
            base[k] = v
            cambio = True
            continue
        t_nuevo = v.get("tracked_service_time") or 0
        t_viejo = a.get("tracked_service_time") or 0
        if t_nuevo > t_viejo or (v.get("tracked_leave") and not a.get("tracked_leave")):
            a["tracked_service_time"] = max(t_nuevo, t_viejo)
            a["tracked_leave"] = v.get("tracked_leave") or a.get("tracked_leave")
            cambio = True
        a["visto_ultimo"] = v.get("visto_ultimo") or a.get("visto_ultimo")
        a["visto_primero"] = min(filter(None, [a.get("visto_primero"), v.get("visto_primero")]),
                                 default=None)
    return cambio


def _archivo_local(fecha: str) -> str:
    return os.path.join(CARPETA_LOCAL, f"{fecha}.json")


def _leer_local(fecha: str) -> dict:
    try:
        with open(_archivo_local(fecha), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _guardar_local(fecha: str, base: dict) -> None:
    os.makedirs(CARPETA_LOCAL, exist_ok=True)
    with open(_archivo_local(fecha), "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False)


# ── GitHub ──────────────────────────────────────────────────
def _bajar_repo(fecha: str) -> tuple[dict, str | None]:
    """(pasadas que ya están en el repo, sha del archivo) — ({}, None) si no existe."""
    r = requests.get(API.format(repo=_repo(), fecha=fecha), headers=_headers(), timeout=30)
    if r.status_code == 404:
        return {}, None
    r.raise_for_status()
    j = r.json()
    contenido = base64.b64decode(j.get("content") or "")
    if not contenido and j.get("download_url"):
        contenido = requests.get(j["download_url"], headers=_headers(), timeout=60).content
    lista = json.loads(gzip.decompress(contenido)) if contenido else []
    return {_clave(v): v for v in lista}, j.get("sha")


def subir(fecha: str, base: dict) -> bool:
    """Junta con lo que hay en el repo y sube. True si quedó arriba."""
    for _ in range(2):                                  # un reintento si otro subió antes
        remoto, sha = _bajar_repo(fecha)
        juntar(base, list(remoto.values()))
        lista = sorted(base.values(), key=lambda v: (str(v.get("vehicle_code")),
                                                     str(v.get("tracked_arrival"))))
        datos = gzip.compress(json.dumps(lista, ensure_ascii=False).encode("utf-8"), mtime=0)
        cuerpo = {"message": f"Visitas Drivin {fecha} {datetime.now(TZ_CHILE):%H:%M}",
                  "content": base64.b64encode(datos).decode("ascii")}
        if sha:
            cuerpo["sha"] = sha
        r = requests.put(API.format(repo=_repo(), fecha=fecha), headers=_headers(),
                         json=cuerpo, timeout=60)
        if r.status_code in (200, 201):
            return True
        if r.status_code not in (409, 422):             # 409/422 = sha viejo: reintentar
            r.raise_for_status()
    return False


# ── Entrada desde app.py ────────────────────────────────────
def registrar(records: list) -> None:
    """La llama load_data con cada foto de la API. Guarda las pasadas de hoy y
    ayer y, cada 10 minutos como máximo, las sube al repo. Nunca debe botar la app."""
    if not configurado():
        return
    hoy = datetime.now(TZ_CHILE).date()
    fechas = {hoy.isoformat(), (hoy - timedelta(days=1)).isoformat()}
    nuevas: dict[str, list] = {}
    for v in extraer(records):
        if v["planned_date"] in fechas:
            nuevas.setdefault(v["planned_date"], []).append(v)
    with _lock:
        for fecha, vs in nuevas.items():
            base = _leer_local(fecha)
            if juntar(base, vs) or not os.path.exists(_archivo_local(fecha)):
                _pendiente.add(fecha)
            _guardar_local(fecha, base)
        ahora = time.time()
        for fecha in sorted(_pendiente):
            if ahora - _ultimo_subido.get(fecha, 0) < CADA_SEG:
                continue
            try:
                base = _leer_local(fecha)
                if subir(fecha, base):
                    _guardar_local(fecha, base)
                    _ultimo_subido[fecha] = ahora
                    _pendiente.discard(fecha)
            except Exception as e:                       # noqa: BLE001
                print(f"[visitas] No se pudo subir {fecha}: {e}")
