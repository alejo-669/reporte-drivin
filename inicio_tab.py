"""
Página Inicio — vista "Red en vivo"
===================================
Rediseño (15/12/2026) inspirado en el dashboard Vialta Bus:
- Encabezado con hora de actualización y estado del día (en vivo / cerrado / plan futuro).
- Tarjetas KPI con detalle debajo y comparación contra el día anterior con operación
  (verde = mejora, rojo = empeora; según el KPI, mejorar puede ser subir o bajar).
- Barra de estado de la flota: finalizada / en ruta / en sala / sin iniciar.
- Alertas como lista ordenada por gravedad, con camión, sala y hace cuánto.

Solo dibuja: los datos llegan ya cargados y filtrados desde app.py.
Mientras el día está en curso, los KPI que dependen del avance (entregas, OTD, bultos...)
no se comparan con un día completo: se muestra el valor de ayer como referencia, en gris.
"""
from datetime import datetime
from html import escape

import pandas as pd
import streamlit as st

from espera_apertura import a_hora_chile

AZUL = "#003087"
VERDE = "#16a34a"
ROJO = "#dc2626"
AMBAR = "#d97706"
CELESTE = "#2563eb"
GRIS = "#64748b"
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
CERRADOS = ("approved", "rejected", "partial")   # entregas ya gestionadas


# ── Formatos (es-CL: punto de miles, coma decimal) ─────────────
def fmt_n(x):
    return f"{int(round(x)):,}".replace(",", ".")


def fmt_dec(x, d=1):
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_plata(x):
    if abs(x) >= 1_000_000:
        return f"${fmt_dec(x / 1_000_000, 1)} M"
    return f"${fmt_n(x)}"


def fmt_hora(minutos):
    if minutos is None or pd.isna(minutos):
        return "-"
    m = int(round(minutos))
    return f"{m // 60:02d}:{m % 60:02d}"


def hace(ts, ahora):
    """'hace 35 min' / 'hace 2,1 h' a partir de un timestamp de Drivin."""
    t = a_hora_chile(ts)
    if t is pd.NaT or pd.isna(t):
        return ""
    min_ = (ahora - t).total_seconds() / 60
    if min_ < 0:
        return ""
    if min_ < 60:
        return f"hace {int(min_)} min"
    return f"hace {fmt_dec(min_ / 60, 1)} h"


# ── KPI ─────────────────────────────────────────────────────
def calcular_kpis(df: pd.DataFrame) -> dict:
    """KPI del día. Las tasas de rechazo y OTIF se miden sobre lo ya gestionado,
    así se pueden comparar aunque el día vaya a medias."""
    if df is None or df.empty:
        return {}
    total = len(df)
    gest = df["status"].isin(CERRADOS)
    n_gest = int(gest.sum())
    realizadas = int(df["status"].isin(["approved", "partial"]).sum())
    rech = int((df["status"] == "rejected").sum())
    parc = int((df["status"] == "partial").sum())
    otif = int((df["otif"] == "Si").sum())
    veh = df.drop_duplicates("vehicle_code")
    ini = veh["route_started_at"].apply(a_hora_chile).dropna()
    hr_ini = (ini.dt.hour * 60 + ini.dt.minute).mean() if not ini.empty else None
    return {
        "entregas": total, "realizadas": realizadas, "pendientes": total - n_gest,
        "otd": realizadas / total * 100 if total else 0,
        "otif": otif / total * 100 if total else 0,
        "otif_gest": otif / n_gest * 100 if n_gest else None,
        "rechazos": rech, "parciales": parc,
        "pct_rech": rech / n_gest * 100 if n_gest else None,
        "bultos": float(df["units_1"].sum()), "venta": float(df["units_2"].sum()),
        "hr_inicio": hr_ini, "rutas_iniciadas": int(len(ini)), "camiones": int(len(veh)),
    }


def _delta(actual, previo, mejor, tipo, comparable, etiqueta, fmt=None):
    """Línea de comparación. mejor: 'alto' | 'bajo' | None (neutro).
    tipo: 'pct' (variación %), 'pp' (puntos), 'min' (minutos)."""
    if previo is None or actual is None or pd.isna(previo) or pd.isna(actual):
        return f'<div class="ini-delta" style="color:{GRIS}">Sin dato para comparar</div>'
    if not comparable:
        # Día en curso: no se compara un día a medias con uno completo
        if tipo == "pp":
            ref = f"{fmt_dec(previo)} %"
        elif tipo == "min":
            ref = fmt_hora(previo)
        else:
            ref = (fmt or fmt_n)(previo)
        return f'<div class="ini-delta" style="color:{GRIS}">{etiqueta}: {ref}</div>'
    if tipo == "pct":
        if previo == 0:
            return f'<div class="ini-delta" style="color:{GRIS}">{etiqueta}: 0</div>'
        d = (actual - previo) / previo * 100
        txt = f"{fmt_dec(abs(d))} %"
    elif tipo == "pp":
        d = actual - previo
        txt = f"{fmt_dec(abs(d))} pp"
    else:   # minutos
        d = actual - previo
        txt = f"{int(round(abs(d)))} min"
    if round(d, 1) == 0:
        return f'<div class="ini-delta" style="color:{GRIS}">= igual {etiqueta.replace("vs", "que")}</div>'
    flecha = "▲" if d > 0 else "▼"
    if mejor is None:
        color = GRIS
    else:
        bueno = (d > 0) == (mejor == "alto")
        color = VERDE if bueno else ROJO
    return f'<div class="ini-delta" style="color:{color}">{flecha} {txt} <span>{etiqueta}</span></div>'


def _tarjeta(icono, titulo, valor, detalle, delta_html, color_valor=AZUL):
    return (f'<div class="ini-card"><div class="ini-lbl"><span>{icono}</span>{titulo}</div>'
            f'<div class="ini-val" style="color:{color_valor}">{valor}</div>'
            f'<div class="ini-sub">{detalle}</div>{delta_html}</div>')


# ── Estado de la flota ──────────────────────────────────────
def estado_flota(df: pd.DataFrame, ubicaciones: dict) -> dict:
    """Cuenta camiones por estado: finalizada, en sala, en ruta, sin iniciar."""
    c = {"Finalizada": 0, "En ruta": 0, "En sala": 0, "Sin iniciar": 0}
    for _, r in df.drop_duplicates("vehicle_code").iterrows():
        if r["route_is_finished"]:
            c["Finalizada"] += 1
        elif not r["route_is_started"]:
            c["Sin iniciar"] += 1
        elif "En sala" in str(ubicaciones.get(r["vehicle_code"], "")):
            c["En sala"] += 1
        else:
            c["En ruta"] += 1
    return c


# ── Alertas ─────────────────────────────────────────────────
def armar_alertas(df, caps, ahora, es_futuro, alerta_min_sala, alerta_hr_inicio, ubicaciones):
    """Lista de alertas [(gravedad, icono, titulo, detalle, cuando)].
    gravedad: 0 = grave (rojo), 1 = atención (ámbar), 2 = informativa (azul)."""
    al = []
    veh = df.drop_duplicates("vehicle_code")
    sin_ini = veh[(veh["route_is_started"] == False) & (veh["route_is_finished"] == False)]
    if not sin_ini.empty and not es_futuro:
        grave = ahora.hour >= alerta_hr_inicio
        for _, r in sin_ini.iterrows():
            al.append((0 if grave else 1, "🔴", "Ruta sin iniciar",
                       f"{r['vehicle_code']} · {r['schema_name']}",
                       f"pasadas las {alerta_hr_inicio}:00" if grave else ""))
    # Espera larga: solo camiones que siguen en esa sala, aunque ya cerraran la entrega
    # (en la primera sala cuenta desde las 08:00)
    sigue = pd.Series([ubicaciones.get(v) == f"📍 En sala {a}" for v, a in zip(df["vehicle_code"], df["address_code"])],
                      index=df.index, dtype=bool)
    larga = df[(df["tst_imputable"].notna()) & (df["tst_imputable"] > alerta_min_sala)
               & sigue].drop_duplicates(["vehicle_code", "address_code"])
    for _, r in larga.iterrows():
        al.append((0, "⏱️", f"Espera larga · {int(r['tst_imputable'])} min",
                   f"{r['vehicle_code']} · Sala {r['address_code']} {str(r['address_name'])[:28]}",
                   hace(r["tracked_arrival"], ahora)))
    # Rechazos
    for _, r in df[df["status"] == "rejected"].iterrows():
        al.append((1, "❌", "Rechazo",
                   f"Sala {r['address_code']} {str(r['address_name'])[:28]} · {r['reason']}",
                   hace(r.get("pod_arrival"), ahora)))
    # Segunda vuelta con Max Cube bajo
    d2 = df[df["trip_number"] == 2]
    if not d2.empty:
        v2 = d2.groupby("vehicle_code")["units_1"].sum()
        for vc, bultos in v2.items():
            cap = caps.get(vc, 0)
            if cap and bultos / cap * 100 < 50:
                al.append((1, "📦", f"2ª vuelta con Max Cube {round(bultos / cap * 100)} %",
                           f"{vc} · {int(bultos)} bultos / {cap} cap.", ""))
    return sorted(al, key=lambda a: a[0])


def _fila_alerta(a):
    grav, ico, titulo, detalle, cuando = a
    color = [ROJO, AMBAR, CELESTE][grav]
    fondo = ["#fee2e2", "#fef3c7", "#dbeafe"][grav]
    return (f'<div class="ini-al" style="border-left-color:{color}">'
            f'<div class="ini-al-ico" style="background:{fondo}">{ico}</div>'
            f'<div class="ini-al-txt"><b>{escape(titulo)}</b><br><span>{escape(detalle)}</span></div>'
            f'<div class="ini-al-t">{escape(cuando)}</div></div>')


# ── Render ──────────────────────────────────────────────────
CSS = """<style>
.ini-head{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:8px;margin:.2rem 0 1rem}
.ini-head h2{margin:0;color:#003087;font-weight:800}
.ini-pulso{display:inline-block;width:14px;height:14px;border-radius:50%;background:#16a34a;margin-right:12px;vertical-align:middle;box-shadow:0 0 0 0 rgba(22,163,74,.6);animation:ini-late 1.8s infinite}
@keyframes ini-late{0%{box-shadow:0 0 0 0 rgba(22,163,74,.55)}70%{box-shadow:0 0 0 12px rgba(22,163,74,0)}100%{box-shadow:0 0 0 0 rgba(22,163,74,0)}}
.ini-clock{font-size:2.6rem;font-weight:800;color:#0f172a;line-height:1}
.ini-clock small{font-size:1rem;font-weight:500;color:#64748b;margin-left:10px}
.ini-badge{display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:999px;font-weight:700;font-size:.8rem}
.ini-badge i{width:8px;height:8px;border-radius:50%;display:inline-block}
.ini-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:1.1rem}
@media (max-width:900px){.ini-grid{grid-template-columns:repeat(2,1fr);gap:8px}.ini-card{padding:10px 12px}.ini-val{font-size:1.45rem}.ini-lbl{font-size:.7rem}.ini-sub,.ini-delta{font-size:.74rem}.ini-clock{font-size:2rem}}
.ini-card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:14px 16px;box-shadow:0 1px 3px rgba(15,23,42,.06)}
.ini-lbl{font-size:.8rem;font-weight:700;color:#475569;text-transform:uppercase;letter-spacing:.3px;display:flex;gap:6px;align-items:center}
.ini-val{font-size:1.9rem;font-weight:800;margin:4px 0 2px;line-height:1.1}
.ini-sub{font-size:.82rem;color:#64748b;min-height:1.1em}
.ini-delta{font-size:.8rem;font-weight:700;margin-top:6px}
.ini-delta span{font-weight:500;color:#64748b}
.ini-box{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:16px 18px;margin-bottom:1.1rem;box-shadow:0 1px 3px rgba(15,23,42,.06)}
.ini-box-h{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px}
.ini-box-h b{font-size:1.1rem;color:#0f172a}
.ini-box-h span{color:#64748b;font-size:.85rem}
.ini-bar{display:flex;height:14px;border-radius:7px;overflow:hidden;gap:3px;background:#f1f5f9}
.ini-leg{display:flex;flex-wrap:wrap;gap:16px;margin-top:10px;font-size:.85rem;color:#334155}
.ini-leg i{width:10px;height:10px;border-radius:3px;display:inline-block;margin-right:5px}
.ini-al{display:flex;align-items:center;gap:12px;padding:10px 12px;border-left:4px solid;border-radius:10px;background:#f8fafc;margin-bottom:8px}
.ini-al-ico{width:38px;height:38px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:1.15rem;flex-shrink:0}
.ini-al-txt{flex:1;font-size:.92rem;color:#0f172a;line-height:1.35}
.ini-al-txt span{color:#64748b;font-size:.84rem}
.ini-al-t{color:#64748b;font-size:.82rem;white-space:nowrap}
.ini-ok{padding:12px;border-radius:10px;background:#dcfce7;color:#166534;font-weight:600}
</style>"""


def _encabezado(fecha, ahora, es_hoy, es_futuro):
    f = f"{DIAS[fecha.weekday()].capitalize()} {fecha.day} de {MESES[fecha.month - 1]}"
    if es_futuro:
        badge = f'<span class="ini-badge" style="background:#dbeafe;color:#1e40af"><i style="background:{CELESTE}"></i>PLAN FUTURO</span>'
        reloj = f'<div class="ini-clock">{f}</div>'
    elif es_hoy:
        badge = f'<span class="ini-badge" style="background:#dcfce7;color:#166534"><i style="background:{VERDE}"></i>EN VIVO · cada 10 min</span>'
        reloj = f'<div class="ini-clock">{ahora.strftime("%H:%M")}<small>{f}</small></div>'
    else:
        badge = f'<span class="ini-badge" style="background:#f1f5f9;color:#334155"><i style="background:{GRIS}"></i>DÍA CERRADO</span>'
        reloj = f'<div class="ini-clock">{f}</div>'
    # Sin ícono de camión: punto verde que late solo cuando el día está en vivo
    punto = '<span class="ini-pulso"></span>' if es_hoy and not es_futuro else ""
    titulo = "Red en vivo" if es_hoy and not es_futuro else "Resumen del día"
    return f'<div class="ini-head"><div><h2>{punto}{titulo}</h2>{reloj}</div>{badge}</div>'


def render(df, df_prev, fecha, fecha_prev, ahora, es_futuro, ubicaciones, caps,
           alerta_min_sala=90, alerta_hr_inicio=7, panel_dato=None):
    """Dibuja la página Inicio.
    df / df_prev: paradas del día y del día anterior con operación (ya filtradas por CV).
    panel_dato: función opcional que dibuja la franja de dato programado/distribuido."""
    es_hoy = fecha == ahora.date()
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(_encabezado(fecha, ahora, es_hoy, es_futuro), unsafe_allow_html=True)
    if panel_dato:
        panel_dato()

    k = calcular_kpis(df)
    p = calcular_kpis(df_prev) if df_prev is not None and not df_prev.empty else {}
    cerrado = not es_hoy and not es_futuro   # día completo: se compara todo
    et = f"vs {DIAS[fecha_prev.weekday()]} {fecha_prev.strftime('%d/%m')}" if fecha_prev else "vs ayer"
    pv = lambda c: p.get(c)

    tarjetas = [
        _tarjeta("📦", "Entregas", fmt_n(k["entregas"]),
                 f"{fmt_n(k['realizadas'])} realizadas · {fmt_n(k['pendientes'])} pendientes",
                 _delta(k["entregas"], pv("entregas"), None, "pct", cerrado, et)),
        _tarjeta("🚚", "OTD", f"{fmt_dec(k['otd'])} %", "Realizadas sobre el total",
                 _delta(k["otd"], pv("otd"), "alto", "pp", cerrado, et)),
        _tarjeta("✅", "OTIF", f"{fmt_dec(k['otif'])} %",
                 f"{fmt_dec(k['otif_gest'])} % de lo ya gestionado" if k["otif_gest"] is not None else "Sin entregas gestionadas",
                 _delta(k["otif_gest"], pv("otif_gest"), "alto", "pp", True, et)),
        _tarjeta("🕐", "Hora prom. inicio", fmt_hora(k["hr_inicio"]),
                 f"{k['rutas_iniciadas']} de {k['camiones']} rutas iniciadas",
                 _delta(k["hr_inicio"], pv("hr_inicio"), "bajo", "min", True, et)),
        _tarjeta("❌", "Rechazos", fmt_n(k["rechazos"]),
                 f"{fmt_dec(k['pct_rech'])} % de lo gestionado" if k["pct_rech"] is not None else "Sin entregas gestionadas",
                 _delta(k["pct_rech"], pv("pct_rech"), "bajo", "pp", True, et),
                 ROJO if k["rechazos"] else AZUL),
        _tarjeta("⚠️", "Parciales", fmt_n(k["parciales"]), "Entregas con diferencia",
                 _delta(k["parciales"], pv("parciales"), "bajo", "pct", cerrado, et),
                 AMBAR if k["parciales"] else AZUL),
        _tarjeta("📦", "Bultos", fmt_n(k["bultos"]), "Transportados en el día",
                 _delta(k["bultos"], pv("bultos"), None, "pct", cerrado, et)),
        _tarjeta("💰", "Venta transportada", fmt_plata(k["venta"]), "Sale del CV (incluye rechazos)",
                 _delta(k["venta"], pv("venta"), None, "pct", cerrado, et, fmt_plata)),
    ]
    st.markdown(f'<div class="ini-grid">{"".join(tarjetas)}</div>', unsafe_allow_html=True)

    # Estado de la flota
    c = estado_flota(df, ubicaciones)
    tot = sum(c.values()) or 1
    colores = {"Finalizada": VERDE, "En ruta": CELESTE, "En sala": AMBAR, "Sin iniciar": ROJO}
    barra = "".join(f'<div style="width:{v / tot * 100:.2f}%;background:{colores[e]}" title="{e}: {v}"></div>'
                    for e, v in c.items() if v)
    leyenda = "".join(f'<span><i style="background:{colores[e]}"></i>{e} <b>{v}</b></span>' for e, v in c.items())
    st.markdown(f'<div class="ini-box"><div class="ini-box-h"><b>Estado de la flota</b>'
                f'<span>{fmt_n(tot)} camiones</span></div><div class="ini-bar">{barra}</div>'
                f'<div class="ini-leg">{leyenda}</div></div>', unsafe_allow_html=True)

    # Alertas
    al = armar_alertas(df, caps, ahora, es_futuro, alerta_min_sala, alerta_hr_inicio, ubicaciones)
    if es_futuro:
        cuerpo = (f'<div class="ini-al" style="border-left-color:{CELESTE}"><div class="ini-al-ico" style="background:#dbeafe">🗓️</div>'
                  f'<div class="ini-al-txt"><b>Plan programado</b><br><span>{c["Sin iniciar"]} camiones aún sin salir a ruta</span></div></div>')
        n_txt = "plan futuro"
    elif not al:
        cuerpo = '<div class="ini-ok">✅ Sin alertas por el momento</div>'
        n_txt = "0 activas"
    else:
        cuerpo = "".join(_fila_alerta(a) for a in al[:12])
        n_txt = f"{len(al)} activas"
    st.markdown(f'<div class="ini-box"><div class="ini-box-h"><b>🔔 Alertas</b><span>{n_txt}</span></div>{cuerpo}</div>',
                unsafe_allow_html=True)
    if len(al) > 12:
        with st.expander(f"Ver las otras {len(al) - 12} alertas"):
            st.markdown("".join(_fila_alerta(a) for a in al[12:]), unsafe_allow_html=True)


def estilos(*bloques):
    """Junta varios bloques <style> en uno solo y lo dibuja
    (varios <style> seguidos en el mismo markdown no siempre se aplican)."""
    css = "".join(b.replace("<style>", "").replace("</style>", "") for b in bloques)
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
