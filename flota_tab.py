"""
Página Monitoreo de Flota — una tarjeta por camión
=================================================
Rediseño (15/12/2026), mismo estilo que Inicio (inicio_tab.py):
- Tarjetas resumen: camiones, en ruta, en sala, finalizadas, sin iniciar.
- Una tarjeta por camión, ordenadas por prioridad (lo problemático primero), con
  borde de color: rojo = actuar ya, ámbar = atención, azul = normal, verde = terminó.
- Cada tarjeta muestra dónde está el camión, cuánto lleva en sala (espera imputable,
  regla de las 08:00 en la primera sala), avance de salas, inicio/fin y rechazos.
- Buscador por patente, conductor u operador. La tabla de siempre queda al final.
"""
from html import escape

import pandas as pd
import streamlit as st

from espera_apertura import a_hora_chile
from inicio_tab import (AZUL, VERDE, ROJO, AMBAR, CELESTE, GRIS, CERRADOS, CSS,
                        fmt_n, _tarjeta)

COLOR = [ROJO, AMBAR, CELESTE, VERDE]          # por gravedad 0..3
ETIQUETA = ["Actuar", "Atención", "Normal", "Terminó"]
MIN_ATENCION_SALA = 60                         # min en sala para marcar ámbar


def _hhmm(ts):
    t = a_hora_chile(ts)
    return "-" if t is pd.NaT or pd.isna(t) else t.strftime("%H:%M")


def _sala_de(ubicacion: str) -> str:
    """Código de sala dentro del texto de ubicación ('📍 En sala 4726' → '4726')."""
    s = str(ubicacion or "")
    return s.split("sala ")[-1].strip() if "sala " in s else ""


def resumen_camiones(df, ubicaciones, ahora, es_futuro, alerta_min_sala, alerta_hr_inicio):
    """Una fila por camión con estado, ubicación, avance y gravedad (0 = más urgente)."""
    filas = []
    for v, g in df.groupby("vehicle_code"):
        r0 = g.iloc[0]
        salas = g["address_code"].nunique()
        gest = g[g["status"].isin(CERRADOS)]["address_code"].nunique()
        rech = int((g["status"] == "rejected").sum())
        parc = int((g["status"] == "partial").sum())
        ubi = ubicaciones.get(v, "")
        cod = _sala_de(ubi)
        nombre = ""
        if cod:
            gs = g[g["address_code"].astype(str) == cod]
            nombre = str(gs["address_name"].iloc[0])[:30] if not gs.empty else ""
        minutos = None

        if r0["route_is_finished"]:
            estado, texto = "Finalizada", f"✅ Finalizó a las {_hhmm(r0['route_finished_at'])}"
        elif not r0["route_is_started"]:
            estado, texto = "Sin iniciar", "🗓️ Programada, aún no sale" if es_futuro else "🔴 Ruta sin iniciar"
        elif "En sala" in ubi:
            estado = "En sala"
            gs = g[g["address_code"].astype(str) == cod]
            m = gs["tst_imputable"].max() if not gs.empty else None
            minutos = int(m) if m is not None and pd.notna(m) else None
            texto = f"📍 En sala {cod} {nombre}" + (f" · <b>{minutos} min</b>" if minutos is not None else "")
        else:
            estado = "En ruta"
            texto = f"🚛 Hacia sala {cod} {nombre}" if cod else "🚛 En ruta"

        # Gravedad: 0 actuar · 1 atención · 2 normal · 3 terminó
        if estado == "Sin iniciar" and not es_futuro and ahora.hour >= alerta_hr_inicio:
            grav = 0
        elif estado == "En sala" and minutos is not None and minutos > alerta_min_sala:
            grav = 0
        elif estado == "Finalizada":
            grav = 3
        elif rech or parc or (estado == "Sin iniciar" and not es_futuro) or \
                (estado == "En sala" and (minutos or 0) > MIN_ATENCION_SALA):
            grav = 1
        else:
            grav = 2

        filas.append({"vehicle_code": v, "conductor": str(r0["driver_name"]), "operador": str(r0["employer_name"]),
                      "centro": str(r0["schema_name"]), "estado": estado, "texto": texto, "minutos": minutos,
                      "salas": salas, "gestionadas": gest, "rechazos": rech, "parciales": parc,
                      "inicio": _hhmm(r0["route_started_at"]), "fin": _hhmm(r0["route_finished_at"]),
                      "gravedad": grav})
    r = pd.DataFrame(filas)
    if r.empty:
        return r
    # Dentro de cada gravedad: más minutos en sala primero, luego menos avance
    r["_av"] = r["gestionadas"] / r["salas"].clip(lower=1)
    r = r.sort_values(["gravedad", "minutos", "_av"], ascending=[True, False, True], na_position="last")
    return r.drop(columns="_av")


def _tarjeta_camion(c):
    col = COLOR[c["gravedad"]]
    av = c["gestionadas"] / c["salas"] * 100 if c["salas"] else 0
    marcas = []
    if c["rechazos"]:
        marcas.append(f'❌ {c["rechazos"]}')
    if c["parciales"]:
        marcas.append(f'⚠️ {c["parciales"]}')
    meta = (f'Inicio {c["inicio"]}' if c["inicio"] != "-" else "Aún no inicia") + (f' · Fin {c["fin"]}' if c["fin"] != "-" else "")
    if marcas:
        meta += " · " + " ".join(marcas)
    return (f'<div class="fl-card" style="border-left-color:{col}">'
            f'<div class="fl-top"><span class="fl-pat" style="background:{col}1a;color:{col}">{escape(c["vehicle_code"])}</span>'
            f'<div class="fl-tit"><b>{escape(c["conductor"])}</b><br><span>{escape(c["operador"])} · {escape(c["centro"])}</span></div>'
            f'<div class="fl-av"><b style="color:{col}">{c["gestionadas"]}/{c["salas"]}</b><small>salas</small></div></div>'
            f'<div class="fl-ubi">{c["texto"]}</div>'
            f'<div class="fl-bar"><div style="width:{av:.0f}%;background:{col}"></div></div>'
            f'<div class="fl-meta"><span>{meta}</span><span class="fl-chip" style="color:{col}">{ETIQUETA[c["gravedad"]]}</span></div></div>')


CSS_FLOTA = """<style>
.fl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
.fl-card{background:#fff;border:1px solid #e2e8f0;border-left:5px solid;border-radius:12px;padding:12px 14px;box-shadow:0 1px 3px rgba(15,23,42,.06)}
.fl-top{display:flex;align-items:center;gap:10px}
.fl-pat{font-weight:800;font-size:.85rem;padding:6px 9px;border-radius:8px;letter-spacing:.4px;white-space:nowrap}
.fl-tit{flex:1;line-height:1.25;font-size:.92rem;color:#0f172a;min-width:0}
.fl-tit span{color:#64748b;font-size:.8rem}
.fl-av{text-align:right;line-height:1.05}
.fl-av b{font-size:1.25rem}.fl-av small{display:block;color:#64748b;font-size:.72rem}
.fl-ubi{margin:9px 0 7px;font-size:.88rem;color:#1e293b}
.fl-bar{height:6px;background:#f1f5f9;border-radius:3px;overflow:hidden}
.fl-bar div{height:100%;border-radius:3px}
.fl-meta{display:flex;justify-content:space-between;align-items:center;margin-top:8px;font-size:.78rem;color:#64748b}
.fl-chip{font-weight:700;font-size:.72rem;text-transform:uppercase;letter-spacing:.3px}
.ini-grid.fl5{grid-template-columns:repeat(5,1fr)}
@media (max-width:900px){.ini-grid.fl5{grid-template-columns:repeat(2,1fr)}.fl-span{grid-column:1 / -1}.fl-grid{grid-template-columns:1fr}}
</style>"""


def render(df, ubicaciones, ahora, es_futuro, alerta_min_sala=90, alerta_hr_inicio=7,
           f_op="Todos", f_estado="Todos"):
    """Dibuja la página. df ya viene filtrado por centro; aquí se filtra operador y estado."""
    st.markdown(CSS + CSS_FLOTA, unsafe_allow_html=True)
    r = resumen_camiones(df, ubicaciones, ahora, es_futuro, alerta_min_sala, alerta_hr_inicio)
    if r.empty:
        st.info("Sin camiones para mostrar.")
        return
    if f_op != "Todos":
        r = r[r["operador"] == f_op]

    # Resumen (antes de filtrar por estado, para que siempre cuadre el total)
    n = lambda e: int((r["estado"] == e).sum())
    largas = int(((r["estado"] == "En sala") & (r["minutos"].fillna(0) > alerta_min_sala)).sum())
    actuar = int((r["gravedad"] == 0).sum())
    tarjetas = [
        _tarjeta("🚛", "Camiones", fmt_n(len(r)),
                 f'<b style="color:{ROJO}">{actuar} para actuar ya</b>' if actuar else "Sin urgencias", ""),
        _tarjeta("🔵", "En ruta", fmt_n(n("En ruta")), "Hacia su próxima sala", "", CELESTE),
        _tarjeta("📍", "En sala", fmt_n(n("En sala")), f"{largas} con más de {alerta_min_sala} min", "",
                 ROJO if largas else AMBAR),
        _tarjeta("✅", "Finalizadas", fmt_n(n("Finalizada")), f"{n('Finalizada') / len(r) * 100:.0f} % de la flota", "", VERDE),
        _tarjeta("🔴", "Sin iniciar", fmt_n(n("Sin iniciar")), "Plan futuro" if es_futuro else "Aún no salen", "",
                 GRIS if es_futuro or not n("Sin iniciar") else ROJO),
    ]
    tarjetas[0] = tarjetas[0].replace('class="ini-card"', 'class="ini-card fl-span"', 1)   # en celular ocupa el ancho completo
    st.markdown('<div class="ini-head"><div><h2>Monitoreo de flota</h2></div></div>'
                f'<div class="ini-grid fl5">{"".join(tarjetas)}</div>', unsafe_allow_html=True)

    if f_estado != "Todos":
        r = r[r["estado"] == f_estado]
    q = st.text_input("Buscar", placeholder="🔍 Patente, conductor u operador", label_visibility="collapsed")
    if q:
        m = r[["vehicle_code", "conductor", "operador"]].apply(lambda s: s.str.contains(q, case=False, na=False)).any(axis=1)
        r = r[m]
    st.caption(f"{len(r)} camiones · ordenados por prioridad (lo urgente primero)")
    st.markdown(f'<div class="fl-grid">{"".join(_tarjeta_camion(c) for _, c in r.iterrows())}</div>',
                unsafe_allow_html=True)

    with st.expander("Ver como tabla"):
        t = r[["vehicle_code", "conductor", "operador", "centro", "estado", "texto", "gestionadas", "salas", "inicio", "fin"]].copy()
        t["texto"] = t["texto"].str.replace("<b>", "", regex=False).str.replace("</b>", "", regex=False)
        t.columns = ["Vehículo", "Conductor", "Operador", "Centro", "Estado", "Ubicación actual", "Salas gestionadas",
                     "Salas", "Inicio", "Fin"]
        st.dataframe(t, use_container_width=True, hide_index=True)
