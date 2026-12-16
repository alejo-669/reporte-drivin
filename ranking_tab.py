"""
Página Ranking Salas — tiempo de espera GPS
===========================================
Rediseño (15/12/2026), mismo estilo que Inicio y Flota:
- Tarjetas KPI: salas con espera, espera promedio, salas sobre 90 min y minutos
  antes de las 08:00 (llegadas anticipadas, que NO suman a la espera).
- Top 15 como tarjetas numeradas, de mayor a menor espera, con borde de color:
  rojo > 90 min, ámbar > 60, azul el resto, y barra proporcional a la peor sala.
- Tabla completa en "Ver tabla completa".
La espera ya viene ajustada (primera sala desde las 08:00, espera_apertura.py).
"""
from html import escape

import pandas as pd
import streamlit as st

from inicio_tab import AZUL, ROJO, AMBAR, CELESTE, CSS, fmt_n, _tarjeta
from flota_tab import CSS_FLOTA
from entregas_tab import CSS_ENTREGAS

UMBRAL_ROJO = 90
UMBRAL_AMBAR = 60

CSS_RANKING = """<style>
.rk-card{background:#fff;border:1px solid #e2e8f0;border-left:5px solid;border-radius:12px;padding:10px 14px;display:flex;gap:12px;align-items:center}
.rk-n{font-weight:800;font-size:.95rem;width:34px;height:34px;border-radius:9px;display:flex;align-items:center;justify-content:center;flex-shrink:0}
.rk-t{flex:1;min-width:0;line-height:1.3;font-size:.9rem;color:#0f172a}
.rk-t span{color:#64748b;font-size:.78rem}
.rk-bar{height:5px;background:#f1f5f9;border-radius:3px;margin-top:6px;overflow:hidden}
.rk-bar div{height:100%;border-radius:3px}
.rk-v{text-align:right;line-height:1.05}
.rk-v b{font-size:1.3rem}.rk-v small{display:block;color:#64748b;font-size:.72rem}
</style>"""


def _color(m):
    return ROJO if m > UMBRAL_ROJO else (AMBAR if m > UMBRAL_AMBAR else CELESTE)


def _fecha(f):
    try:
        return pd.Timestamp(f).strftime("%d/%m")
    except Exception:
        return str(f)


def render(df):
    """df: paradas del rango elegido, con las columnas de espera de load_data."""
    # Un solo bloque <style> (varios seguidos en el mismo markdown no siempre se aplican)
    estilos = "".join(c.replace("<style>", "").replace("</style>", "") for c in (CSS, CSS_FLOTA, CSS_ENTREGAS, CSS_RANKING))
    st.markdown(f"<style>{estilos}</style>", unsafe_allow_html=True)
    st.markdown('<div class="ini-head"><div><h2>Ranking de salas · tiempo de espera</h2></div></div>',
                unsafe_allow_html=True)
    dt = df[df["espera_total_sala"].notna() & (df["espera_total_sala"] > 0)]
    if dt.empty:
        st.info("Sin datos de espera GPS.")
        return

    # Una fila por sala + fecha + CV
    dd = dt.drop_duplicates(["address_code", "planned_date", "schema_name"])[
        ["address_code", "address_name", "schema_name", "planned_date", "espera_max_sala",
         "espera_total_sala", "visitas_gps", "pre_apertura_sala"]].copy()
    for c in ["espera_total_sala", "espera_max_sala", "visitas_gps", "pre_apertura_sala"]:
        dd[c] = dd[c].fillna(0).astype(int)
    dd = dd.sort_values("espera_total_sala", ascending=False)

    sobre = int((dd["espera_total_sala"] > UMBRAL_ROJO).sum())
    antes = int(dd["pre_apertura_sala"].sum())
    tarjetas = [
        _tarjeta("🏪", "Salas con espera", fmt_n(len(dd)), f"{dd['planned_date'].nunique()} día(s)", ""),
        _tarjeta("⏱️", "Espera promedio", f"{dd['espera_total_sala'].mean():.0f} min",
                 f"mediana {dd['espera_total_sala'].median():.0f} min", ""),
        _tarjeta("🚨", f"Sobre {UMBRAL_ROJO} min", fmt_n(sobre),
                 f"{sobre / len(dd) * 100:.0f} % de las salas", "", ROJO if sobre else AZUL),
        _tarjeta("🌅", "Antes de las 08:00", f"{fmt_n(antes)} min", "Llegadas anticipadas (no suman)", "", AMBAR if antes else AZUL),
    ]
    st.markdown(f'<div class="ini-grid">{"".join(tarjetas)}</div>', unsafe_allow_html=True)
    st.caption("En la primera sala del camión la espera cuenta desde las 08:00 (apertura de recepción).")

    peor = max(int(dd["espera_total_sala"].max()), 1)

    def tarjeta(i, r):
        m = r["espera_total_sala"]
        col = _color(m)
        extra = [f'mayor pasada {r["espera_max_sala"]} min',
                 f'{r["visitas_gps"]} pasada{"s" if r["visitas_gps"] != 1 else ""}']
        if r["pre_apertura_sala"] > 0:
            extra.append(f'{r["pre_apertura_sala"]} min antes de 08:00')
        return (f'<div class="rk-card" style="border-left-color:{col}">'
                f'<div class="rk-n" style="background:{col}1a;color:{col}">{i}</div>'
                f'<div class="rk-t"><b>{escape(str(r["address_name"])[:34])}</b><br>'
                f'<span>{escape(str(r["address_code"]))} · {escape(str(r["schema_name"]))} · {_fecha(r["planned_date"])}'
                f' · {" · ".join(extra)}</span>'
                f'<div class="rk-bar"><div style="width:{m / peor * 100:.0f}%;background:{col}"></div></div></div>'
                f'<div class="rk-v"><b style="color:{col}">{m}</b><small>min</small></div></div>')

    st.markdown('<div class="en-sec">Top 15<span>de mayor a menor espera</span></div>'
                f'<div class="fl-grid">{"".join(tarjeta(i + 1, r) for i, (_, r) in enumerate(dd.head(15).iterrows()))}</div>',
                unsafe_allow_html=True)

    with st.expander(f"Ver tabla completa ({len(dd)} salas)"):
        ss = dd[["address_code", "address_name", "schema_name", "planned_date", "espera_total_sala",
                 "espera_max_sala", "visitas_gps", "pre_apertura_sala"]].copy()
        ss.columns = ["Código", "Sala", "CV", "Fecha", "Espera Total (min)", "Espera Mayor (min)",
                      "Pasadas GPS", "Antes 08:00 (min)"]
        st.dataframe(ss, use_container_width=True, hide_index=True, height=500)
