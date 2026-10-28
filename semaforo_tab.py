"""
semaforo_tab.py — Pestaña "🚦 Semáforo" · posible rechazo antes de salir a ruta
==============================================================================
Cruza el plan de Drivin (paradas de mañana) con el semáforo que arma cada
noche el PC del reporte de rechazo (semaforo.py: POM de MC1 + B2B de la cadena)
y lo deja en el repo privado: drivin-historico/semaforo/AAAA-MM-DD.json.gz

Por cada parada:
  🔴 / 🟡 / ⚪  % del valor programado con señal de posible rechazo
               (producto bloqueado, OC aumentada en MC1, OC con otra fecha,
               sin OC, ya rechazado antes en esa sala, sin venta 7 días)
  🟢           productos que la sala DEBE recibir (quiebre o no le alcanza)

Llave: CV (esquema de Drivin) + ruta (address_code) + fecha.
Hoy cubre las salas de Cencosud (la cadena con B2B integrado).

Secrets: los mismos del respaldo (HISTORICO_REPO, HISTORICO_TOKEN) y DRIVIN_API_KEY.

Integración en app.py (igual que Carga 3D):
    if page=="🚦 Semáforo":
        import semaforo_tab
        semaforo_tab.render()
        st.stop()
"""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

import historico_drivin

TZ_CHILE = ZoneInfo("America/Santiago")
BIMBO_BLUE = "#003087"
URL_PODS = "https://external.driv.in/api/external/v2/pods"
URL_SEMAFORO = "https://api.github.com/repos/{repo}/contents/semaforo/{fecha}.json.gz"

# Esquema de Drivin → código del CV en MC1 (comprobado con las rutas del rechazo).
# Si se suma un CV a Drivin, se agrega aquí.
CV_DRIVIN = {
    "CV LO ESPEJO": "14150", "CV QUILICURA": "14139", "CV VIÑA DEL MAR": "14140",
    "CV SERENA": "14136", "CV CONCEPCION": "14144", "CV RANCAGUA": "14141",
    "CV IQUIQUE": "14132", "CV ARICA": "14156", "CV CALAMA": "14133",
}
ICONO = {"Alto": "🔴", "Medio": "🟡", "Bajo": "⚪"}


# ── 1. Datos ───────────────────────────────────────────────────
def _api_key() -> str:
    key = os.environ.get("DRIVIN_API_KEY", "")
    if not key:
        try:
            key = st.secrets["DRIVIN_API_KEY"]
        except Exception:
            key = ""
    return key


@st.cache_data(ttl=300, show_spinner="Leyendo el plan de Drivin...")
def cargar_paradas(fecha_iso: str) -> pd.DataFrame:
    """Una fila por parada del plan (sin TELEVENTA)."""
    r = requests.get(URL_PODS, timeout=60,
                     headers={"X-API-KEY": _api_key(), "Content-Type": "application/json"},
                     params={"start_date": fecha_iso, "end_date": fecha_iso})
    r.raise_for_status()
    filas = []
    for p in r.json().get("response", []) or []:
        esquema = str(p.get("schema_name") or "")
        if "TELEVENTA" in esquema.upper():
            continue
        tw = p.get("time_window") or {}
        filas.append({
            "centro": esquema, "cv": CV_DRIVIN.get(esquema.upper().strip()),
            "ruta": str(p.get("address_code") or "").strip(),
            "sala": (p.get("address_name") or "").strip(),
            "cadena": (p.get("address_customer_name") or "").strip(),
            "vehiculo": p.get("vehicle_code"), "vuelta": p.get("trip_number") or 1,
            "posicion": p.get("position"), "eta": p.get("eta"),
            "ventana": f"{tw.get('start') or ''}–{tw.get('end') or ''}".strip("–"),
        })
    return pd.DataFrame(filas).drop_duplicates(["centro", "ruta", "vehiculo"]) if filas else pd.DataFrame()


@st.cache_data(ttl=900, show_spinner="Leyendo el semáforo...")
def cargar_semaforo(fecha_iso: str) -> dict | None:
    """Semáforo del día desde el repo privado. None = no se ha generado."""
    if not historico_drivin.configurado():
        return None
    url = URL_SEMAFORO.format(repo=historico_drivin._secreto("HISTORICO_REPO"), fecha=fecha_iso)
    r = requests.get(url, timeout=60, headers={
        "Authorization": f"Bearer {historico_drivin._secreto('HISTORICO_TOKEN')}",
        "Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    c = r.content
    return json.loads(gzip.decompress(c) if c[:2] == b"\x1f\x8b" else c)


def _pesos(x) -> str:
    return "—" if pd.isna(x) else f"${x:,.0f}".replace(",", ".")


# ── 2. Vista ───────────────────────────────────────────────────
def render():
    hoy = datetime.now(TZ_CHILE).date()
    st.markdown(f"<h2 style='color:{BIMBO_BLUE};margin-bottom:0'>🚦 Semáforo de entrega</h2>",
                unsafe_allow_html=True)
    st.caption("Antes de salir a ruta: qué paradas tienen productos con posible rechazo y "
               "cuáles deben recibir sí o sí. Hoy cubre las salas de Cencosud (B2B integrado).")

    c1, c2 = st.columns([1, 2])
    with c1:
        fecha = st.date_input("📅 Fecha de entrega", value=hoy + timedelta(days=1),
                              min_value=hoy - timedelta(days=7), max_value=hoy + timedelta(days=3),
                              key="sem_fecha")
    sem = cargar_semaforo(fecha.isoformat())
    if sem is None:
        st.info(f"Todavía no hay semáforo para el {fecha:%d/%m}. Se genera cada noche en el PC "
                "del reporte de rechazo (semaforo.py).")
        return
    salas = pd.DataFrame(sem.get("salas", []))
    lineas = pd.DataFrame(sem.get("lineas", []))
    if salas.empty:
        st.info("El semáforo de ese día no trae salas.")
        return
    for d in (salas, lineas):
        d["cv"] = d["cv"].astype(str)
        d["ruta"] = d["ruta"].astype(str)

    try:
        paradas = cargar_paradas(fecha.isoformat())
    except Exception as e:
        st.error(f"No se pudo leer el plan de Drivin: {e}")
        paradas = pd.DataFrame()

    # Cruce: parada de Drivin (CV + ruta) ↔ sala del semáforo
    if len(paradas):
        x = paradas.merge(salas, on=["cv", "ruta"], how="inner")
        fuera = salas.merge(paradas[["cv", "ruta"]].drop_duplicates(), on=["cv", "ruta"],
                            how="left", indicator=True)
        fuera = fuera[fuera["_merge"] == "left_only"]
    else:
        x, fuera = salas.assign(centro=None, sala=salas["local"], vehiculo=None, eta=None,
                                ventana=None), salas.iloc[0:0]
    with c2:
        centros = ["Todos"] + sorted(x["centro"].dropna().unique().tolist())
        f_cv = st.selectbox("🏭 Centro de venta", centros, key="sem_cv")
    if f_cv != "Todos":
        x = x[x["centro"] == f_cv]

    # KPIs
    alto = x[x["riesgo"] == "Alto"]
    k = st.columns(4)
    k[0].metric("Paradas con semáforo", f"{len(x):,}".replace(",", "."))
    k[1].metric("🔴 Riesgo alto", f"{len(alto)}")
    k[1].caption(f"{_pesos(alto['valor_rojo'].sum())} programados con señal de rechazo")
    k[2].metric("🟡 Riesgo medio", f"{(x['riesgo'] == 'Medio').sum()}")
    k[3].metric("🟢 Con productos que deben recibir", f"{(x['verdes'] > 0).sum()}")
    gen = str(sem.get("generado", "")).replace("T", " ")
    st.caption(f"Semáforo generado {gen} · 🔴 ≥ 20 % del valor programado "
               "con señal de rechazo · 🟡 5–20 % · ⚪ menos de 5 %.")

    # Tabla de paradas
    t = x.assign(**{
        "": x["riesgo"].map(ICONO),
        "% en riesgo": (x["pct_riesgo"] * 100).round(0),
        "$ en riesgo": x["valor_rojo"].map(_pesos),
        "Productos en riesgo": x["rojos"],
        "Deben recibir": x["verdes"],
        "Señales": x["senales"].map(lambda s: ", ".join(s) if isinstance(s, list) else s),
    }).sort_values(["pct_riesgo", "valor_rojo"], ascending=False)
    t = t.rename(columns={"centro": "CV", "vehiculo": "Camión", "eta": "ETA", "ventana": "Ventana",
                          "sala": "Sala", "ruta": "Ruta"})
    st.dataframe(t[["", "CV", "Camión", "ETA", "Ventana", "Ruta", "Sala", "% en riesgo", "$ en riesgo",
                    "Productos en riesgo", "Deben recibir", "Señales"]],
                 use_container_width=True, hide_index=True, height=420,
                 column_config={"% en riesgo": st.column_config.NumberColumn(format="%d %%"),
                                "Señales": st.column_config.TextColumn(width="large")})

    # Detalle de una parada
    opciones = t["Ruta"] + " · " + t["Sala"].fillna("")
    if len(opciones):
        elegida = st.selectbox("🔎 Ver productos de una parada", opciones.tolist(), key="sem_sala")
        ruta = elegida.split(" · ")[0]
        cv = t.loc[t["Ruta"] == ruta, "cv"].iloc[0]
        p = lineas[(lineas["ruta"] == ruta) & (lineas["cv"] == cv)].copy()
        orden = {"Posible rechazo": 0, "Debe recibir": 1, "Normal": 2}
        p = p.sort_values(by="estado", key=lambda s: s.map(orden))
        p[""] = p["estado"].map({"Posible rechazo": "🔴", "Debe recibir": "🟢", "Normal": "⚪"})
        p["Señales"] = p["senales"].map(lambda s: ", ".join(s) if isinstance(s, list) else s)
        p["oc_u"] = p["oc_u"].map(lambda v: "—" if pd.isna(v) else f"{v:,.0f}".replace(",", "."))
        st.dataframe(p[["", "producto", "cantidad", "oc_u", "Señales", "detalle"]].rename(columns={
            "producto": "Producto", "cantidad": "Programado (u)", "oc_u": "OC (u)",
            "detalle": "Qué pasa"}),
            use_container_width=True, hide_index=True, height=380,
            column_config={"Qué pasa": st.column_config.TextColumn(width="large")})

    if len(fuera):
        with st.expander(f"Salas con semáforo que no aparecen en el plan de Drivin · {len(fuera)}"):
            st.caption("Están programadas en la POM pero no tienen parada en Drivin para ese día "
                       "(otro CV, otra ruta o el plan aún no se aprueba).")
            st.dataframe(fuera[["cv", "ruta", "local", "productos", "rojos", "riesgo"]],
                         use_container_width=True, hide_index=True)
