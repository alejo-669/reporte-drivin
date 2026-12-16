"""
Página Status Entregas — mismo estilo que Inicio y Flota
========================================================
Rediseño (15/12/2026):
- Tarjetas KPI: entregas, OTD, rechazos (con parciales) y venta transportada.
- Barra de estado de las entregas: aprobadas / parciales / rechazadas / pendientes.
- "Para gestionar": rechazos y parciales como tarjetas (sala, camión, motivo, hora).
- La tabla de detalle y el gráfico de motivos se mantienen (el gráfico con el estilo nuevo).
Los filtros y la tabla siguen armándose en app.py; aquí solo se dibuja.
"""
from html import escape

import pandas as pd
import plotly.express as px
import streamlit as st

from espera_apertura import a_hora_chile
from inicio_tab import (AZUL, VERDE, ROJO, AMBAR, GRIS, CERRADOS, CSS, fmt_n, fmt_dec,
                        fmt_plata, _tarjeta)
from flota_tab import CSS_FLOTA

CSS_ENTREGAS = """<style>
.en-sec{font-size:1.05rem;font-weight:800;color:#0f172a;margin:1.2rem 0 .6rem}
.en-sec span{font-weight:500;color:#64748b;font-size:.85rem;margin-left:8px}
.en-card{background:#fff;border:1px solid #e2e8f0;border-left:5px solid;border-radius:12px;padding:10px 14px;display:flex;gap:12px;align-items:center}
.en-card .t{flex:1;min-width:0;font-size:.9rem;color:#0f172a;line-height:1.35}
.en-card .t span{color:#64748b;font-size:.8rem}
.en-card .h{color:#64748b;font-size:.8rem;white-space:nowrap;text-align:right}
.en-tag{font-weight:800;font-size:.7rem;text-transform:uppercase;letter-spacing:.3px}
</style>"""


def _hhmm(ts):
    t = a_hora_chile(ts)
    return "" if t is pd.NaT or pd.isna(t) else t.strftime("%H:%M")


def encabezado(df_e):
    """Título + tarjetas KPI."""
    total = len(df_e)
    gest = int(df_e["status"].isin(CERRADOS).sum())
    real = int(df_e["status"].isin(["approved", "partial"]).sum())
    rech = int((df_e["status"] == "rejected").sum())
    parc = int((df_e["status"] == "partial").sum())
    otd = real / total * 100 if total else 0
    tarjetas = [
        _tarjeta("📦", "Entregas", fmt_n(total), f"{fmt_n(real)} realizadas · {fmt_n(total - gest)} pendientes", ""),
        _tarjeta("🚚", "OTD", f"{fmt_dec(otd)} %", "Realizadas sobre el total", ""),
        _tarjeta("❌", "Rechazos", fmt_n(rech),
                 f"{fmt_n(parc)} parciales · {fmt_dec(rech / gest * 100) if gest else '0'} % de lo gestionado", "",
                 ROJO if rech else AZUL),
        _tarjeta("💰", "Venta transportada", fmt_plata(float(df_e["units_2"].sum())),
                 f"{fmt_n(float(df_e['units_1'].sum()))} bultos", ""),
    ]
    # Un solo bloque <style> (varios seguidos en el mismo markdown no siempre se aplican)
    estilos = "".join(c.replace("<style>", "").replace("</style>", "") for c in (CSS, CSS_FLOTA, CSS_ENTREGAS))
    st.markdown(f"<style>{estilos}</style>", unsafe_allow_html=True)
    st.markdown('<div class="ini-head"><div><h2>Status de entregas</h2></div></div>'
                f'<div class="ini-grid">{"".join(tarjetas)}</div>', unsafe_allow_html=True)


def barra_estados(df_e):
    """Barra apilada con el estado de las entregas."""
    c = {"Aprobadas": int((df_e["status"] == "approved").sum()),
         "Parciales": int((df_e["status"] == "partial").sum()),
         "Rechazadas": int((df_e["status"] == "rejected").sum()),
         "Pendientes": int((~df_e["status"].isin(CERRADOS)).sum())}
    tot = sum(c.values()) or 1
    col = {"Aprobadas": VERDE, "Parciales": AMBAR, "Rechazadas": ROJO, "Pendientes": "#94a3b8"}
    barra = "".join(f'<div style="width:{v / tot * 100:.2f}%;background:{col[k]}" title="{k}: {v}"></div>'
                    for k, v in c.items() if v)
    ley = "".join(f'<span><i style="background:{col[k]}"></i>{k} <b>{fmt_n(v)}</b> '
                  f'<small style="color:#64748b">({v / tot * 100:.0f} %)</small></span>' for k, v in c.items())
    st.markdown(f'<div class="ini-box"><div class="ini-box-h"><b>Estado de las entregas</b>'
                f'<span>{fmt_n(tot)} entregas</span></div><div class="ini-bar">{barra}</div>'
                f'<div class="ini-leg">{ley}</div></div>', unsafe_allow_html=True)


def para_gestionar(df_e, maximo=10):
    """Rechazos y parciales como tarjetas, una por camión + sala + estado (lo más reciente primero)."""
    p = df_e[df_e["status"].isin(["rejected", "partial"])].copy()
    if p.empty:
        return
    p["_h"] = p["pod_arrival"].apply(_hhmm) if "pod_arrival" in p.columns else ""
    g = (p.groupby(["vehicle_code", "address_code", "status"], as_index=False)
          .agg(sala=("address_name", "first"), conductor=("driver_name", "first"),
               motivos=("reason", lambda s: ", ".join(sorted({str(x) for x in s if str(x) not in ("-", "", "nan", "None")}))),
               pedidos=("order_code", "count"), hora=("_h", "max")))
    g["_o"] = g["status"].map({"rejected": 0, "partial": 1})
    g = g.sort_values(["_o", "hora"], ascending=[True, False])

    def tarjeta(r):
        rojo = r["status"] == "rejected"
        col = ROJO if rojo else AMBAR
        etq = "Rechazo" if rojo else "Parcial"
        ped = f' · {r["pedidos"]} pedidos' if r["pedidos"] > 1 else ""
        return (f'<div class="en-card" style="border-left-color:{col}">'
                f'<div class="t"><span class="en-tag" style="color:{col}">{etq}</span> '
                f'<b>{escape(str(r["address_code"]))} {escape(str(r["sala"])[:30])}</b><br>'
                f'<span>{escape(str(r["vehicle_code"]))} · {escape(str(r["conductor"]))}{ped}'
                f'{" · " + escape(r["motivos"]) if r["motivos"] else ""}</span></div>'
                f'<div class="h">{escape(r["hora"])}</div></div>')

    n_r = int((g["status"] == "rejected").sum()); n_p = len(g) - n_r
    st.markdown(f'<div class="en-sec">Para gestionar<span>{n_r} con rechazo · {n_p} con parcial</span></div>'
                f'<div class="fl-grid">{"".join(tarjeta(r) for _, r in g.head(maximo).iterrows())}</div>',
                unsafe_allow_html=True)
    if len(g) > maximo:
        with st.expander(f"Ver los otros {len(g) - maximo}"):
            st.markdown(f'<div class="fl-grid">{"".join(tarjeta(r) for _, r in g.iloc[maximo:].iterrows())}</div>',
                        unsafe_allow_html=True)


def titulo(texto, detalle=""):
    st.markdown(f'<div class="en-sec">{escape(texto)}<span>{escape(detalle)}</span></div>', unsafe_allow_html=True)


def grafico_motivos(df_e):
    """Motivos de rechazo/parcial: barras horizontales de un solo color, la mayor en rojo."""
    rd = df_e[df_e["reason"] != "-"]["reason"].value_counts().reset_index()
    rd.columns = ["Motivo", "Cantidad"]
    if rd.empty:
        return
    titulo("Motivos", f"{int(rd['Cantidad'].sum())} entregas con motivo")
    rd["Label"] = rd["Cantidad"].map(lambda c: f"{c} ({c / rd['Cantidad'].sum() * 100:.0f} %)")
    rd["_c"] = ["Mayor"] + ["Resto"] * (len(rd) - 1)
    fig = px.bar(rd, x="Cantidad", y="Motivo", orientation="h", text="Label", color="_c",
                 color_discrete_map={"Mayor": ROJO, "Resto": AZUL})
    fig.update_layout(template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(color="#0f172a", size=12), height=max(200, len(rd) * 46 + 60),
                      margin=dict(l=10, r=80, t=10, b=10), showlegend=False,
                      yaxis=dict(autorange="reversed", title=None), xaxis=dict(title=None, showgrid=False))
    fig.update_traces(textposition="outside", cliponaxis=False)
    st.plotly_chart(fig, use_container_width=True)
