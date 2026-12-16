"""
Páginas de análisis — Tendencias, CxS por Camión y Rendimiento Operador
=======================================================================
Rediseño (15/12/2026) con el mismo estilo de Inicio, Flota, Status y Ranking:
tarjetas KPI arriba, gráficos limpios (un eje por gráfico) y tarjetas por operador.
Las tablas de siempre se mantienen (debajo o en "Ver tabla").
Los cálculos son los mismos que estaban en app.py; solo cambia cómo se ven.
"""
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from inicio_tab import (AZUL, VERDE, ROJO, AMBAR, CELESTE, GRIS, CSS, fmt_n, fmt_dec,
                        fmt_plata, _tarjeta, estilos)
from flota_tab import CSS_FLOTA
from entregas_tab import CSS_ENTREGAS

# Umbrales (los mismos colores que ya usaba la tabla de CxS y Max Cube)
CXS_ROJO, CXS_AMBAR = 10, 5          # % flete sobre venta
MC_ROJO, MC_AMBAR = 50, 75           # % de ocupación

CSS_ANALISIS = """<style>
.op-card{background:#fff;border:1px solid #e2e8f0;border-left:5px solid;border-radius:12px;padding:12px 14px}
.op-top{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.op-top b{font-size:1rem;color:#0f172a}
.op-top .v{font-size:1.5rem;font-weight:800}
.op-top .v small{font-size:.72rem;color:#64748b;font-weight:600;margin-left:4px}
.op-sub{color:#64748b;font-size:.8rem;margin:2px 0 8px}
.op-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}
.op-stats div{background:#f8fafc;border-radius:8px;padding:6px 8px;font-size:.72rem;color:#64748b;line-height:1.2}
.op-stats div b{display:block;font-size:.95rem;color:#0f172a}
.al-aviso{background:#fffbeb;border:1px solid #fcd34d;color:#92400e;border-radius:10px;padding:10px 14px;font-weight:600;font-size:.88rem;margin-bottom:.8rem}
</style>"""

LAYOUT = dict(template="plotly_white", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
              font=dict(color="#0f172a", size=12), margin=dict(l=10, r=10, t=10, b=10),
              legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))


def _css():
    estilos(CSS, CSS_FLOTA, CSS_ENTREGAS, CSS_ANALISIS)


def _titulo(h2):
    st.markdown(f'<div class="ini-head"><div><h2>{escape(h2)}</h2></div></div>', unsafe_allow_html=True)


def _seccion(texto, detalle=""):
    st.markdown(f'<div class="en-sec">{escape(texto)}<span>{escape(detalle)}</span></div>', unsafe_allow_html=True)


def _grid(tarjetas):
    st.markdown(f'<div class="ini-grid">{"".join(tarjetas)}</div>', unsafe_allow_html=True)


def _col_cxs(x):
    return ROJO if x > CXS_ROJO else (AMBAR if x > CXS_AMBAR else VERDE)


def _col_mc(x):
    return ROJO if x < MC_ROJO else (AMBAR if x < MC_AMBAR else VERDE)


def _otd(s):
    return s.isin(["approved", "partial"]).sum() / len(s) * 100 if len(s) else 0


def _otif(s):
    return (s == "Si").sum() / len(s) * 100 if len(s) else 0


# ── Tendencias ──────────────────────────────────────────────
def render_tendencias(df, estado_dato):
    _css()
    _titulo("Tendencias")
    estado_dato.panel(df, "Bultos y venta transportada")
    dt = df.copy()
    dt["fecha"] = pd.to_datetime(dt["planned_date"])
    dia = dt.groupby("fecha").agg(entregas=("order_code", "count"), bultos=("units_1", "sum"),
                                  otd=("status", _otd), otif=("otif", _otif)).reset_index()
    n_dias = max(len(dia), 1)
    mejor = dia.loc[dia["otd"].idxmax()] if not dia.empty else None
    peor = dia.loc[dia["otd"].idxmin()] if not dia.empty else None
    _grid([
        _tarjeta("📦", "Entregas", fmt_n(len(dt)), f"{fmt_n(len(dt) / n_dias)} por día · {len(dia)} días", ""),
        _tarjeta("🚚", "OTD del período", f"{fmt_dec(_otd(dt['status']))} %",
                 f"mejor {mejor['fecha']:%d/%m} ({fmt_dec(mejor['otd'])} %)" if mejor is not None else "", ""),
        _tarjeta("✅", "OTIF del período", f"{fmt_dec(_otif(dt['otif']))} %",
                 f"peor OTD {peor['fecha']:%d/%m} ({fmt_dec(peor['otd'])} %)" if peor is not None else "", ""),
        _tarjeta("📦", "Bultos", fmt_n(dt["units_1"].sum()), f"{fmt_n(dt['units_1'].sum() / n_dias)} por día", ""),
    ])

    # Dos gráficos separados (sin doble eje): % arriba, volumen abajo
    _seccion("OTD y OTIF por día", "%")
    f1 = go.Figure([
        go.Scatter(x=dia["fecha"], y=dia["otd"], name="OTD %", mode="lines+markers",
                   line=dict(color=AZUL, width=3), marker=dict(size=7)),
        go.Scatter(x=dia["fecha"], y=dia["otif"], name="OTIF %", mode="lines+markers",
                   line=dict(color=VERDE, width=3), marker=dict(size=7)),
    ])
    f1.update_layout(**LAYOUT, height=300, yaxis=dict(range=[0, 105], ticksuffix=" %", gridcolor="#eef2f7"),
                     xaxis=dict(tickformat="%d/%m", dtick="D1", showgrid=False))
    st.plotly_chart(f1, use_container_width=True)
    _seccion("Bultos por día")
    f2 = go.Figure(go.Bar(x=dia["fecha"], y=dia["bultos"], marker_color=CELESTE,
                          text=[fmt_n(v) for v in dia["bultos"]], textposition="outside", cliponaxis=False))
    f2.update_layout(**LAYOUT, height=260, showlegend=False,
                     yaxis=dict(gridcolor="#eef2f7"), xaxis=dict(tickformat="%d/%m", dtick="D1", showgrid=False))
    st.plotly_chart(f2, use_container_width=True)

    _seccion("Entregas por centro")
    ec = (df.groupby("schema_name").agg(ent=("order_code", "count"), otd=("status", lambda x: round(_otd(x), 1)),
                                        otif=("otif", lambda x: round(_otif(x), 1)), bul=("units_1", "sum"),
                                        ven=("units_2", "sum"), dist=("dato_dist", "mean"))
            .reset_index().sort_values("ent", ascending=False))
    ec["bul"] = ec["bul"].astype(int).map(fmt_n)
    ec["otd"] = ec["otd"].map(lambda v: f"{fmt_dec(v)} %")
    ec["otif"] = ec["otif"].map(lambda v: f"{fmt_dec(v)} %")
    ec["ven"] = ec["ven"].map(fmt_plata)
    ec["dist"] = ec["dist"].map(lambda f: estado_dato.etiqueta(f).replace("Programado", "Validado"))
    ec.columns = ["Centro", "Entregas", "OTD %", "OTIF %", "Bultos", "Venta transportada", "Dato"]
    st.dataframe(ec.style.map(estado_dato.color, subset=["Dato"]), use_container_width=True, hide_index=True)


# ── CxS por camión ──────────────────────────────────────────
def viajes_cxs(df, fletes, caps):
    """Una fila por camión y vuelta con venta, flete, Max Cube y CxS (mismo cálculo de siempre)."""
    dc = df.copy()
    dc["flete"] = dc["vehicle_code"].map(fletes).fillna(0).astype(int)
    dc["capacidad"] = dc["vehicle_code"].map(caps).fillna(0).astype(int)
    va = dc.groupby(["vehicle_code", "trip_number"]).agg(
        conductor=("driver_name", "first"), operador=("employer_name", "first"), centro=("schema_name", "first"),
        salas=("address_code", "nunique"), bultos=("units_1", "sum"), venta=("units_2", "sum"),
        flete=("flete", "max"), capacidad=("capacidad", "max"), dist=("dato_dist", "mean")).reset_index()
    va["tipo_viaje"] = va["trip_number"].apply(lambda x: "Primera vuelta" if x == 1 else "Segunda vuelta")
    va["max_cube"] = va.apply(lambda r: round(r["bultos"] / r["capacidad"] * 100) if r["capacidad"] > 0 else 0, axis=1)
    va["cxs_pct"] = va.apply(lambda r: round(r["flete"] / r["venta"] * 100, 2) if r["venta"] > 0 else 0, axis=1)
    return va


def render_cxs(df, fletes, caps, f_op3, f_vuelta, estado_dato, estilo_tabla):
    """estilo_tabla(vs) → Styler con los colores de siempre (vienen de app.py)."""
    _css()
    _titulo("Costo por servir (CxS)")
    estado_dato.panel(df, "CxS")
    va = viajes_cxs(df, fletes, caps)
    if f_op3 != "Todos":
        va = va[va["operador"] == f_op3]
    if f_vuelta != "Todas":
        va = va[va["tipo_viaje"] == f_vuelta]
    va = va.sort_values("cxs_pct", ascending=False)
    tf, tv = int(va["flete"].sum()), int(va["venta"].sum())
    cg = tf / tv * 100 if tv else 0
    sobre = int((va["cxs_pct"] > CXS_ROJO).sum())
    con_cap = va[va["capacidad"] > 0]
    amc = con_cap["max_cube"].mean() if not con_cap.empty else None
    _grid([
        _tarjeta("💰", "CxS global", f"{fmt_dec(cg, 2)} %" if tf else "Sin flete",
                 "Flete sobre venta transportada" if tf else "Ningún camión tiene flete en Drivin", "",
                 _col_cxs(cg) if tf else GRIS),
        _tarjeta("📦", "Max Cube promedio", f"{amc:.0f} %" if amc is not None else "-",
                 "Ocupación por viaje" if amc is not None else "Sin capacidad cargada en Drivin", "",
                 _col_mc(amc) if amc is not None else GRIS),
        _tarjeta("🚛", "Viajes", fmt_n(len(va)),
                 f"{va['vehicle_code'].nunique()} camiones · {int((va['trip_number'] == 2).sum())} segundas vueltas", ""),
        _tarjeta("🧾", "Flete total", fmt_plata(tf), f"venta {fmt_plata(tv)} · {sobre} viajes sobre {CXS_ROJO} %", ""),
    ])
    sf = int((va["flete"] == 0).sum())
    if sf:
        st.markdown(f'<div class="al-aviso">⚠️ {sf} viaje(s) sin flete configurado en Drivin: no suman al CxS.</div>',
                    unsafe_allow_html=True)

    # CxS por operador: barras ordenadas con el color del umbral
    oa = va.groupby("operador").agg(cam=("vehicle_code", "nunique"), viajes=("vehicle_code", "count"),
                                    venta=("venta", "sum"), flete=("flete", "sum")).reset_index()
    oa["cxs"] = oa.apply(lambda r: r["flete"] / r["venta"] * 100 if r["venta"] > 0 else 0, axis=1)
    oa = oa.sort_values("cxs")
    if not oa.empty:
        _seccion("CxS por operador", f"verde ≤ {CXS_AMBAR} % · ámbar ≤ {CXS_ROJO} % · rojo sobre {CXS_ROJO} %")
        f = go.Figure(go.Bar(y=oa["operador"], x=oa["cxs"], orientation="h",
                             marker_color=[_col_cxs(v) if fl else GRIS for v, fl in zip(oa["cxs"], oa["flete"])],
                             text=[f"{fmt_dec(v, 2)} %  ·  {fmt_plata(fl)} / {fmt_plata(ve)}"
                                   for v, fl, ve in zip(oa["cxs"], oa["flete"], oa["venta"])],
                             textposition="outside", cliponaxis=False))
        f.update_layout(**LAYOUT, height=max(160, 46 * len(oa) + 40), showlegend=False,
                        xaxis=dict(ticksuffix=" %", gridcolor="#eef2f7"), yaxis=dict(title=None))
        f.update_layout(margin=dict(l=10, r=190, t=10, b=10))   # espacio para el texto de cada barra
        st.plotly_chart(f, use_container_width=True)

    _seccion("Detalle por viaje", "de mayor a menor CxS")
    vs = va[["vehicle_code", "conductor", "operador", "centro", "tipo_viaje", "salas", "bultos", "max_cube",
             "venta", "flete", "cxs_pct", "dist"]].copy()
    vs["bultos"] = vs["bultos"].astype(int)
    vs["max_cube"] = vs["max_cube"].apply(lambda x: f"{x}%")
    vs["venta"] = vs["venta"].apply(lambda x: f"${int(x):,}")
    vs["flete"] = vs["flete"].apply(lambda x: f"${int(x):,}" if x > 0 else "Sin flete")
    vs["cxs_pct"] = vs["cxs_pct"].apply(lambda x: f"{x}%")
    vs["dist"] = vs["dist"].map(lambda f: estado_dato.etiqueta(f).replace("Programado", "Validado"))
    vs.columns = ["Vehículo", "Conductor", "Operador", "Centro", "Vuelta", "Salas", "Bultos", "Max Cube", "Venta",
                  "Flete", "CxS %", "Dato"]
    st.dataframe(estilo_tabla(vs), use_container_width=True, hide_index=True, height=600)


# ── Rendimiento por operador ────────────────────────────────
def resumen_operadores(df, fletes, caps):
    """Una fila por operador logístico (mismo cálculo de siempre)."""
    dr = df.copy()
    dr["flete"] = dr["vehicle_code"].map(fletes).fillna(0).astype(int)
    dr["capacidad"] = dr["vehicle_code"].map(caps).fillna(0).astype(int)
    rows = []
    for op, g in dr[dr["employer_name"] != "-"].groupby("employer_name"):
        n_ent = len(g); n_ven = int(g["units_2"].sum())
        flete_t = int(g.drop_duplicates(["vehicle_code", "trip_number"])["flete"].sum())
        vg = g.groupby(["vehicle_code", "trip_number"]).agg(bul=("units_1", "sum"), cap=("capacidad", "max")).reset_index()
        vg = vg[vg["cap"] > 0]
        vg["mc"] = vg.apply(lambda r: round(r["bul"] / r["cap"] * 100), axis=1) if not vg.empty else []
        rows.append({"Operador": op, "Camiones": g["vehicle_code"].nunique(), "Entregas": n_ent,
                     "OTD %": round(_otd(g["status"]), 1), "OTIF %": round(_otif(g["otif"]), 1),
                     "Rechazos": int((g["status"] == "rejected").sum()), "Bultos": int(g["units_1"].sum()),
                     "Venta": n_ven, "Flete": flete_t, "CxS %": round(flete_t / n_ven * 100, 2) if n_ven else 0,
                     "Max Cube %": round(vg["mc"].mean()) if not vg.empty else 0})
    return pd.DataFrame(rows)


def _tarjeta_operador(r):
    hay_flete = r["Flete"] > 0
    col = _col_cxs(r["CxS %"]) if hay_flete else GRIS
    cxs_txt = f'{fmt_dec(r["CxS %"], 2)} %' if hay_flete else "Sin flete"
    stats = [("OTD", f'{fmt_dec(r["OTD %"])} %'), ("OTIF", f'{fmt_dec(r["OTIF %"])} %'),
             ("Max Cube", f'{r["Max Cube %"]} %' if r["Max Cube %"] else "-"), ("Rechazos", fmt_n(r["Rechazos"]))]
    return (f'<div class="op-card" style="border-left-color:{col}">'
            f'<div class="op-top"><b>{escape(str(r["Operador"]))}</b>'
            f'<span class="v" style="color:{col}">{cxs_txt}<small>CxS</small></span></div>'
            f'<div class="op-sub">{r["Camiones"]} camiones · {fmt_n(r["Entregas"])} entregas · '
            f'{fmt_plata(r["Venta"])} venta · {fmt_plata(r["Flete"])} flete</div>'
            f'<div class="op-stats">{"".join(f"<div><b>{v}</b>{k}</div>" for k, v in stats)}</div></div>')


def render_operador(df, fletes, caps, f_op4, estado_dato, estilo_tabla):
    _css()
    _titulo("Rendimiento por operador logístico")
    estado_dato.panel(df, "CxS y bultos")
    d = df if f_op4 == "Todos" else df[df["employer_name"] == f_op4]
    ro = resumen_operadores(d, fletes, caps)
    if ro.empty:
        st.info("Sin datos de operadores.")
        return
    ro = ro.sort_values("CxS %", ascending=False)
    _grid([
        _tarjeta("🚚", "Operadores", fmt_n(len(ro)), f"{int((ro['CxS %'] > CXS_ROJO).sum())} con CxS sobre {CXS_ROJO} %", ""),
        _tarjeta("🚛", "Camiones", fmt_n(ro["Camiones"].sum()), f"{fmt_n(ro['Entregas'].sum())} entregas", ""),
        _tarjeta("🚚", "OTD de la red", f"{fmt_dec(_otd(d['status']))} %", f"OTIF {fmt_dec(_otif(d['otif']))} %", ""),
        _tarjeta("❌", "Rechazos", fmt_n(ro["Rechazos"].sum()), "Entre todos los operadores", "",
                 ROJO if ro["Rechazos"].sum() else AZUL),
    ])
    _seccion("Operadores", "de mayor a menor CxS · borde según CxS")
    st.markdown(f'<div class="fl-grid">{"".join(_tarjeta_operador(r) for _, r in ro.iterrows())}</div>',
                unsafe_allow_html=True)

    _seccion("OTD y OTIF por operador", "%")
    f = go.Figure([
        go.Bar(name="OTD %", x=ro["Operador"], y=ro["OTD %"], marker_color=AZUL,
               text=[fmt_dec(v) for v in ro["OTD %"]], textposition="outside", cliponaxis=False),
        go.Bar(name="OTIF %", x=ro["Operador"], y=ro["OTIF %"], marker_color=VERDE,
               text=[fmt_dec(v) for v in ro["OTIF %"]], textposition="outside", cliponaxis=False),
    ])
    f.update_layout(**LAYOUT, height=340, barmode="group",
                    yaxis=dict(range=[0, 110], ticksuffix=" %", gridcolor="#eef2f7"), xaxis=dict(showgrid=False))
    st.plotly_chart(f, use_container_width=True)

    with st.expander("Ver tabla"):
        t = ro.copy()
        t["Venta"] = t["Venta"].apply(lambda x: f"${x:,}")
        t["Flete"] = t["Flete"].apply(lambda x: f"${x:,}")
        for c in ["OTD %", "OTIF %", "CxS %", "Max Cube %"]:
            t[c] = t[c].apply(lambda x: f"{x}%")
        st.dataframe(estilo_tabla(t), use_container_width=True, hide_index=True)
