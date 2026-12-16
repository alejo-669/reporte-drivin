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


def _entero(x, defecto=0):
    """int seguro: None o NaN (pandas convierte None en NaN al armar el DataFrame) → defecto."""
    try:
        return defecto if x is None or pd.isna(x) else int(x)
    except (TypeError, ValueError):
        return defecto


def _sala_de(ubicacion: str) -> str:
    """Código de sala dentro del texto de ubicación ('📍 En sala 4726' → '4726')."""
    s = str(ubicacion or "")
    return s.split("sala ")[-1].strip() if "sala " in s else ""


# Estado de cada sala en el detalle desplegable: (texto, color)
EST_SALA = {
    "en_sala": ("En sala", AMBAR),
    "rechazada": ("Rechazada", ROJO),
    "parcial": ("Parcial", AMBAR),
    "lejos": ("Cerrada lejos", ROJO),
    "cerrada": ("Cerrada", VERDE),
    "sin_cerrar": ("Sin cerrar", AMBAR),
    "pendiente": ("Pendiente", GRIS),
}


def _pasadas(s):
    """Paradas GPS de la sala [(llegada, salida, min)], de la columna pasadas_gps (app.py)."""
    if "pasadas_gps" not in s.columns:
        return []
    for p in s["pasadas_gps"]:
        if isinstance(p, (list, tuple)) and p:
            return list(p)
    return []


def _detalle_salas(g, cod_actual, cerradas, visitadas, lejos_cod):
    """Una fila por sala del camión: estado, llegada y salida GPS, minutos en sala.
    Orden: primero las visitadas por hora de llegada, luego las pendientes por ETA."""
    filas = []
    for code, s in g.groupby(g["address_code"].astype(str)):
        st_ = set(s["status"].dropna())
        if code == cod_actual:
            k = "en_sala"
        elif "rejected" in st_:
            k = "rechazada"
        elif "partial" in st_:
            k = "parcial"
        elif code in lejos_cod:
            k = "lejos"
        elif code in cerradas:
            k = "cerrada"
        elif code in visitadas:
            k = "sin_cerrar"
        else:
            k = "pendiente"
        lleg = s["tracked_arrival"].dropna().min() if "tracked_arrival" in s.columns and s["tracked_arrival"].notna().any() else None
        sal = s["tracked_leave"].dropna().max() if "tracked_leave" in s.columns and s["tracked_leave"].notna().any() else None
        mins = s["tst_imputable"].max() if "tst_imputable" in s.columns else None
        # Si volvió a la sala: todas las paradas guardadas (espera_visitas), igual que el ranking de salas.
        # El tiempo de la sala es la suma de las paradas.
        pasadas = _pasadas(s)
        if pasadas:
            lleg = pasadas[0][0]
            sal = pasadas[-1][1] if pasadas[-1][1] else None
            mins = sum(p[2] for p in pasadas)
        eta = str(s["eta"].dropna().iloc[0])[:5] if "eta" in s.columns and s["eta"].notna().any() else ""
        t_lleg = a_hora_chile(lleg) if lleg is not None else pd.NaT
        filas.append({"code": code, "nombre": str(s["address_name"].iloc[0])[:26], "k": k,
                      "llego": _hhmm(lleg) if lleg is not None else "", "salio": _hhmm(sal) if sal is not None else "",
                      "min": int(mins) if mins is not None and pd.notna(mins) and mins > 0 else None, "eta": eta,
                      "paradas": [(_hhmm(a), _hhmm(l) if l else "", int(t)) for a, l, t in pasadas] if len(pasadas) > 1 else [],
                      "_orden": (0, t_lleg.strftime("%H:%M")) if pd.notna(t_lleg) else (1, eta or "99:99")})
    filas.sort(key=lambda x: x["_orden"])
    return filas


def _detalle_html(det):
    """Mini barra desplegable con lo que pasó en cada sala."""
    if not det:
        return ""
    filas = []
    for d in det:
        txt, col = EST_SALA[d["k"]]
        if d["llego"]:
            hora = f'llegó {d["llego"]}' + (f' · salió {d["salio"]}' if d["salio"] else "")
            if d["min"]:
                hora += f' · {d["min"]} min'
            if d.get("paradas"):
                hora = f'{len(d["paradas"])} paradas · total {d["min"] or 0} min'
                hora += "".join(f'<br>&nbsp;&nbsp;{i}ª: {a}' + (f'–{l}' if l else ' (en curso)') + f' · {t} min'
                                for i, (a, l, t) in enumerate(d["paradas"], 1))
        elif d["k"] == "pendiente":
            hora = f'ETA {d["eta"]}' if d["eta"] else "sin ETA"
        else:
            hora = "sin registro GPS en la sala"
        filas.append(f'<li><span class="fl-est" style="color:{col};background:{col}14">{txt}</span>'
                     f'<b>{escape(d["code"])}</b> {escape(d["nombre"])}<div class="fl-hora">{escape(hora).replace("&lt;br&gt;", "<br>").replace("&amp;nbsp;", "&nbsp;")}</div></li>')
    return (f'<details class="fl-det"><summary>Ver detalle de salas ({len(det)})</summary>'
            f'<ul>{"".join(filas)}</ul></details>')


def resumen_camiones(df, ubicaciones, ahora, es_futuro, alerta_min_sala, alerta_hr_inicio):
    """Una fila por camión con estado, ubicación, avance y gravedad (0 = más urgente)."""
    filas = []
    for v, g in df.groupby("vehicle_code"):
        r0 = g.iloc[0]
        salas = g["address_code"].nunique()
        rech = int((g["status"] == "rejected").sum())
        parc = int((g["status"] == "partial").sum())
        ubi = ubicaciones.get(v, "")
        cod = _sala_de(ubi)

        # Salas hechas = cerradas por el conductor (status) + visitadas por GPS aunque no las cierre.
        # Visitada por GPS: tiene salida (tracked_leave) o tiempo de servicio > 0 y no es la sala donde está ahora.
        cerradas = set(g[g["status"].isin(CERRADOS)]["address_code"].astype(str))
        tst = g["tracked_service_time"] if "tracked_service_time" in g.columns else pd.Series(index=g.index, dtype=float)
        salio = g["tracked_leave"].notna() if "tracked_leave" in g.columns else pd.Series(False, index=g.index)
        en_esta = g["address_code"].astype(str).eq(cod) & ("En sala" in ubi)
        visit_gps = g[(salio | (tst.fillna(0) > 0)) & ~en_esta]
        visitadas = set(visit_gps["address_code"].astype(str))
        hechas = cerradas | visitadas
        sin_cierre = len(visitadas - cerradas)          # pasó por la sala pero no cerró la entrega
        # Cerrada lejos: el conductor cerró la entrega pero el GPS nunca lo vio en la sala
        # (sin llegada registrada) o Drivin marca el POD lejos del lugar (near_pod = false)
        llego = g["tracked_arrival"].notna() if "tracked_arrival" in g.columns else pd.Series(False, index=g.index)
        pod_lejos = g["near_pod"].astype(str).str.lower().isin(["false", "0"]) if "near_pod" in g.columns \
            else pd.Series(False, index=g.index)
        g_cer = g[g["status"].isin(CERRADOS)]
        lejos_cod = set(g_cer[pod_lejos[g_cer.index]]["address_code"].astype(str))
        con_gps = set(g[llego | (tst.fillna(0) > 0)]["address_code"].astype(str))
        lejos_cod |= cerradas - con_gps
        cerrada_lejos = len(lejos_cod)
        gest = len(hechas)
        nombre = ""
        if cod:
            gs = g[g["address_code"].astype(str) == cod]
            nombre = str(gs["address_name"].iloc[0])[:30] if not gs.empty else ""
        minutos = llegada = None
        pre_apertura = False
        n_parada = min_parada = None

        # Salas que faltan: ni cerradas ni visitadas por GPS, en orden de ETA (sin la sala actual)
        pend = g[~g["address_code"].astype(str).isin(hechas)].drop_duplicates("address_code").copy()
        pend["eta_txt"] = pend["eta"].fillna("99:99").astype(str).str[:5] if "eta" in pend.columns else "99:99"
        pend = pend.sort_values("eta_txt")
        pendientes = [(str(x.address_code), str(x.address_name)[:24], x.eta_txt if x.eta_txt != "99:99" else "")
                      for x in pend.itertuples() if str(x.address_code) != cod or "En sala" not in ubi]

        if r0["route_is_finished"]:
            estado, texto = "Finalizada", f"✅ Finalizó a las {_hhmm(r0['route_finished_at'])}"
        elif not r0["route_is_started"]:
            estado, texto = "Sin iniciar", "🗓️ Programada, aún no sale" if es_futuro else "🔴 Ruta sin iniciar"
        elif "En sala" in ubi:
            estado = "En sala"
            gs = g[g["address_code"].astype(str) == cod]
            m = gs["tst_imputable"].max() if not gs.empty else None
            minutos = int(m) if m is not None and pd.notna(m) else None
            pas = _pasadas(gs) if not gs.empty else []
            if len(pas) > 1:
                # Volvió a la sala: el tiempo de la sala es la suma de las paradas (alerta y color con el total)
                n_parada, min_parada = len(pas), minutos      # min_parada: solo la parada actual
                minutos = max(int(sum(p[2] for p in pas)), minutos or 0)
            if not gs.empty:
                llegada = _hhmm(gs["tracked_arrival"].dropna().min()) if gs["tracked_arrival"].notna().any() else None
                pre_apertura = bool((gs.get("espera_pre_apertura", pd.Series(dtype=float)).fillna(0) > 0).any())
            texto = f"📍 En sala {cod} {nombre}"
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

        detalle = _detalle_salas(g, cod if "En sala" in ubi else "", cerradas, visitadas, lejos_cod)

        filas.append({"vehicle_code": v, "detalle": detalle, "conductor": str(r0["driver_name"]), "operador": str(r0["employer_name"]),
                      "centro": str(r0["schema_name"]), "estado": estado, "texto": texto, "minutos": minutos,
                      "salas": salas, "gestionadas": gest, "sin_cierre": sin_cierre, "cerrada_lejos": cerrada_lejos, "rechazos": rech, "parciales": parc,
                      "inicio": _hhmm(r0["route_started_at"]), "fin": _hhmm(r0["route_finished_at"]),
                      "gravedad": grav, "pendientes": pendientes, "llegada": llegada, "pre_apertura": pre_apertura,
                      "n_parada": n_parada, "min_parada": min_parada})
    r = pd.DataFrame(filas)
    if r.empty:
        return r
    # Dentro de cada gravedad: más minutos en sala primero, luego menos avance
    r["_av"] = r["gestionadas"] / r["salas"].clip(lower=1)
    r = r.sort_values(["gravedad", "minutos", "_av"], ascending=[True, False, True], na_position="last")
    return r.drop(columns="_av")


def _tarjeta_camion(c):
    # Sin iniciar va en gris para no confundirse con los camiones en sala (rojo/ámbar)
    sin_ini = c["estado"] == "Sin iniciar"
    col = GRIS if sin_ini else COLOR[c["gravedad"]]
    chip = "Sin iniciar" if sin_ini else ETIQUETA[c["gravedad"]]
    av = c["gestionadas"] / c["salas"] * 100 if c["salas"] else 0
    marcas = []
    if c["rechazos"]:
        marcas.append(f'❌ {c["rechazos"]}')
    if c["parciales"]:
        marcas.append(f'⚠️ {c["parciales"]}')
    if c.get("sin_cierre"):
        marcas.append(f'<b style="color:{AMBAR}" title="Visitó la sala (GPS) pero no cerró la entrega en Drivin">'
                      f'📵 {c["sin_cierre"]} sin cerrar</b>')
    if c.get("cerrada_lejos"):
        marcas.append(f'<b style="color:{ROJO}" title="Cerró la entrega sin que el GPS lo registrara en la sala">'
                      f'📍 {c["cerrada_lejos"]} cerrada lejos</b>')
    meta = (f'Inicio {c["inicio"]}' if c["inicio"] != "-" else "Aún no inicia") + (f' · Fin {c["fin"]}' if c["fin"] != "-" else "")
    if marcas:
        meta += " · " + " ".join(marcas)
    # Tiempo en la sala actual, destacado (verde < 60, ámbar hasta 90, rojo sobre 90)
    sala_html = ""
    if c["estado"] == "En sala" and c["minutos"] is not None and pd.notna(c["minutos"]):
        m = int(c["minutos"])
        cs = VERDE if m < MIN_ATENCION_SALA else (AMBAR if m <= 90 else ROJO)
        nota = "desde las 08:00 (llegó " + c["llegada"] + ")" if c["pre_apertura"] and c["llegada"] else \
               (f"llegó a las {c['llegada']}" if c["llegada"] else "")
        if c.get("n_parada") and pd.notna(c["n_parada"]):
            nota = (f'en total, {_entero(c["n_parada"])} paradas · esta parada {_entero(c["min_parada"])} min'
                    + (f' (llegó {c["llegada"]})' if c["llegada"] else ""))
        sala_html = (f'<div class="fl-sala" style="background:{cs}14;border-color:{cs}55">'
                     f'<span class="fl-min" style="color:{cs}">⏱️ {m} min</span><span>'
                     f'{nota if c.get("n_parada") and pd.notna(c["n_parada"]) else "en esta sala · " + nota}</span></div>')
    # Salas que le faltan, en orden de llegada estimada
    falta_html = ""
    if c["estado"] == "En sala" and not c["pendientes"]:
        falta_html = '<div class="fl-falta"><div class="fl-falta-h">Es su última sala</div></div>'
    elif c["estado"] != "Finalizada" and c["pendientes"]:
        items = "".join(f'<li><b>{escape(code)}</b> {escape(nom)}<span>{escape(eta)}</span></li>'
                        for code, nom, eta in c["pendientes"][:4])
        extra = f'<li class="fl-mas">+ {len(c["pendientes"]) - 4} más</li>' if len(c["pendientes"]) > 4 else ""
        falta_html = (f'<div class="fl-falta"><div class="fl-falta-h">Le falta{"n" if len(c["pendientes"]) != 1 else ""} {len(c["pendientes"])} '
                      f'sala{"s" if len(c["pendientes"]) != 1 else ""}</div><ol>{items}{extra}</ol></div>')
    elif c["estado"] != "Finalizada" and c["estado"] != "Sin iniciar":
        falta_html = '<div class="fl-falta"><div class="fl-falta-h">Sin salas pendientes</div></div>'
    return (f'<div class="fl-card" style="border-left-color:{col}">'
            f'<div class="fl-top"><span class="fl-pat" style="background:{col}1a;color:{col}">{escape(c["vehicle_code"])}</span>'
            f'<div class="fl-tit"><b>{escape(c["conductor"])}</b><br><span>{escape(c["operador"])} · {escape(c["centro"])}</span></div>'
            f'<div class="fl-av"><b style="color:{col}">{c["gestionadas"]}/{c["salas"]}</b><small>salas</small></div></div>'
            f'<div class="fl-ubi">{c["texto"]}</div>{sala_html}'
            f'<div class="fl-bar"><div style="width:{av:.0f}%;background:{col}"></div></div>{falta_html}'
            f'<div class="fl-meta"><span>{meta}</span><span class="fl-chip" style="color:{col}">{chip}</span></div>'
            f'{"" if sin_ini else _detalle_html(c["detalle"])}</div>')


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
.fl-meta{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;font-size:.78rem;color:#64748b}
.fl-sala{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;border:1px solid;border-radius:9px;padding:7px 10px;margin:0 0 9px;font-size:.8rem;color:#475569}
.fl-min{font-size:1.15rem;font-weight:800}
.fl-falta{margin-top:9px;font-size:.8rem;color:#334155}
.fl-falta-h{font-weight:700;color:#475569;text-transform:uppercase;font-size:.7rem;letter-spacing:.3px;margin-bottom:3px}
.fl-falta ol{margin:0;padding-left:18px}
.fl-falta li{padding:1px 0}
.fl-falta li span{float:right;color:#64748b;font-variant-numeric:tabular-nums}
.fl-falta li.fl-mas{list-style:none;margin-left:-18px;color:#64748b}
.fl-det{margin-top:8px;border-top:1px dashed #e2e8f0;padding-top:6px;font-size:.78rem;color:#334155}
.fl-det summary{cursor:pointer;color:#475569;font-weight:600;font-size:.74rem;list-style:none}
.fl-det summary::-webkit-details-marker{display:none}
.fl-det summary:before{content:"▸ ";color:#94a3b8}
.fl-det[open] summary:before{content:"▾ "}
.fl-det ul{margin:6px 0 0;padding:0;list-style:none}
.fl-det li{padding:5px 0;border-bottom:1px solid #f1f5f9}
.fl-det li:last-child{border-bottom:none}
.fl-est{display:inline-block;font-weight:700;font-size:.68rem;padding:1px 6px;border-radius:6px;margin-right:6px}
.fl-hora{color:#64748b;font-size:.74rem;margin-top:1px;font-variant-numeric:tabular-nums}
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
        _tarjeta("⚪", "Sin iniciar", fmt_n(n("Sin iniciar")), "Plan futuro" if es_futuro else "Aún no salen", "", GRIS),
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
