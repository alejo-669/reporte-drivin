"""
alerta_tab.py — Pestaña "🚦 Alerta rechazo" · antes de cargar el camión
=====================================================================
Reemplaza a semaforo_tab.py (14-12-2026). Muestra la alerta pre-despacho que
arma cada mañana el PC del reporte de rechazo (prediccion_rechazo.py): qué
sala × producto de la POM tiene alta probabilidad de rechazo, por qué, qué
hacer y quién lo acciona.

Piloto: Lo Espejo y Grandes Clientes, entregas de mañana y pasado mañana (GGCC desde el
15-12-2026: su POM se valida a 48 h aunque el programa se arme a 24 h).
Solo salas de piso (14-12-2026): las que van en Drivin.
Orden de gestión: CV → cadena → sala.
  Customer service  sobre stock, error en OC, sin entrega agendada
  Logística         producto desfasado (cargar el lote con más vida útil)

El MISMO archivo vive en las dos apps (14-12-2026):
  reporte-drivin (Streamlit Cloud)  render()                 lee del repo privado
  reporte de rechazo (PC de Jano)   render(carpeta=...)      lee los parquet locales
Así cada mejora se hace una vez y se ve igual en los dos lados.

Lee del repo privado (secrets HISTORICO_REPO y HISTORICO_TOKEN):
  prediccion/alertas/AAAA-MM-DD.json.gz     alertas de ese día de entrega
  prediccion/resultado/AAAA-MM-DD.json.gz   qué pasó (cuando el día ya se entregó)
  prediccion/seguimiento.json.gz            cómo va acertando el modelo, por CV y día
En el PC (carpeta = datos/plata/prediccion): alertas_<f>.parquet, resultado_<f>.parquet
y seguimiento.csv, recién escritos por prediccion_rechazo.py.
Del plan de Drivin solo se toma el camión de cada sala (CV + ruta).

Integración en app.py (igual que Carga 3D):
    if page=="🚦 Alerta rechazo":
        import alerta_tab
        alerta_tab.render()
        st.stop()
"""
from __future__ import annotations

import gzip
from html import escape
import io
import json
import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

try:                                    # solo existe en reporte-drivin
    import historico_drivin
except ImportError:
    historico_drivin = None

try:
    TZ_CHILE = ZoneInfo("America/Santiago")
except Exception:          # Windows sin el paquete tzdata: se usa la hora del PC (Chile)
    TZ_CHILE = None
BIMBO_BLUE = "#003087"
URL = "https://api.github.com/repos/{repo}/contents/prediccion/{ruta}"
URL_PODS = "https://external.driv.in/api/external/v2/pods"
CS, LOG = "Customer service", "Logística"
ALTA = "🔴 Alta"

# Esquema de Drivin → código del CV en MC1 (para el camión de cada sala)
CV_DRIVIN = {
    "CV LO ESPEJO": "14150", "CV QUILICURA": "14139", "CV VIÑA DEL MAR": "14140",
    "CV SERENA": "14136", "CV CONCEPCION": "14144", "CV RANCAGUA": "14141",
    "CV IQUIQUE": "14132", "CV ARICA": "14156", "CV CALAMA": "14133",
}

# Columnas que se ven (nombre en el json → título)
# Orden de lectura (14-12): producto → por qué → qué hacer → cuánto → su historia.
# Cantidades en bandejas (bultos = bandejas; Cupo de la POM de MC1).
VISTA = {
    "prioridad": "Prioridad", "cv": "CV", "cadena": "Cadena", "sala": "Sala",
    "camion": "Camión", "producto": "Producto", "programado_bj": "Programado (bandejas)",
    "por_que": "Por qué", "accion": "Qué hacer", "sugerido_bj": "Cargar (bandejas)",
    # (14-12) las 3 últimas entregas en 3 columnas cortas, de la más antigua a la última
    "ent_1": "Antepenúltima", "ent_2": "Penúltima", "ent_3": "Última",
    "estado": "Qué pasó", "rechazado_bj": "Rechazado (bandejas)",
}


def _corta(item: str) -> str:
    """'24/11: rechazó 3 de 3 bandejas ❌ sobre stock' → '24/11 ❌ 3 de 3'
       '27/11: 1 bandeja ✅'                          → '27/11 ✅ 1'
       '08/12: 13 bandejas ⚠️ local cerrado'          → '08/12 ⚠️ 13 local cerrado'
    El motivo del ❌ ya está en "Por qué". Si no calza, se deja tal cual."""
    item = item.strip()
    m = re.match(r"(\d\d/\d\d):?\s*(.*)", item)
    if not m:
        return item
    dia, resto = m.groups()
    r = re.match(r"rechazó ([\d.,]+) de ([\d.,]+) (?:bandejas?|u)\b.*❌", resto)
    if r:
        return f"{dia} ❌ {r.group(1)} de {r.group(2)}"
    r = re.match(r"([\d.,]+) (?:bandejas?|u)\b.*✅", resto)
    if r:
        return f"{dia} ✅ {r.group(1)}"
    r = re.match(r"([\d.,]+) (?:bandejas?|u)\b\s*⚠️\s*(?:rechazo por )*(.*)", resto)
    if r:
        return f"{dia} ⚠️ {r.group(1)} {r.group(2)}".strip()
    return f"{dia} {resto}"


def separar_entregas(d: pd.DataFrame) -> pd.DataFrame:
    """historial → ent_1, ent_2, ent_3 (la última siempre a la derecha)."""
    def tres(h):
        partes = [_corta(x) for x in str(h or "").split(" · ") if x.strip()][-3:]
        return [""] * (3 - len(partes)) + partes
    v = d["historial"].map(tres) if "historial" in d else pd.Series([[""] * 3] * len(d))
    d[["ent_1", "ent_2", "ent_3"]] = pd.DataFrame(v.tolist(), index=d.index)
    return d


# ── 1. Datos ───────────────────────────────────────────────────
_CARPETA = None        # None = repo privado (Drivin) · ruta = parquet locales (PC)


def _en_github() -> bool:
    return _CARPETA is None


def _configurado() -> bool:
    if not _en_github():
        return os.path.isdir(_CARPETA)
    return historico_drivin is not None and historico_drivin.configurado()


def _leer(ruta: str):
    """Un archivo de prediccion/ (repo o carpeta local) como lista de registros."""
    if _en_github():
        return _leer_github(ruta)
    # alertas/AAAA-MM-DD.json.gz → alertas_AAAA-MM-DD.parquet · seguimiento → .csv
    if ruta.startswith("seguimiento"):
        a = os.path.join(_CARPETA, "seguimiento.csv")
    else:
        tipo, _, f = ruta.partition("/")
        a = os.path.join(_CARPETA, f"{tipo}_{f.replace('.json.gz', '')}.parquet")
    if not os.path.exists(a):
        return None
    return _leer_local(a, os.path.getmtime(a))     # se relee solo si el archivo cambió


@st.cache_data(show_spinner=False)
def _leer_local(archivo: str, _mtime: float):
    d = pd.read_csv(archivo) if archivo.endswith(".csv") else pd.read_parquet(archivo)
    # Igual que lo que se sube a GitHub: fechas como texto
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%d %H:%M").str.replace(" 00:00", "", regex=False)
    return json.loads(d.to_json(orient="records", force_ascii=False))


@st.cache_data(ttl=300, show_spinner=False)          # 5 min: la alerta se rearma en el día
def _leer_github(ruta: str):
    """Un archivo de prediccion/ del repo privado. None si no existe."""
    if not _configurado():
        return None
    url = URL.format(repo=historico_drivin._secreto("HISTORICO_REPO"), ruta=ruta)
    r = requests.get(url, timeout=60, headers={
        "Authorization": f"Bearer {historico_drivin._secreto('HISTORICO_TOKEN')}",
        "Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    c = r.content
    return json.loads(gzip.decompress(c) if c[:2] == b"\x1f\x8b" else c)


def cargar(fecha_iso: str) -> tuple[pd.DataFrame, bool]:
    """(alertas del día, ¿ya trae el resultado?). Si el día ya se midió, se usa el
    resultado: son las mismas alertas más lo que pasó."""
    res = _leer(f"resultado/{fecha_iso}.json.gz")
    if res:
        return pd.DataFrame(res), True
    al = _leer(f"alertas/{fecha_iso}.json.gz")
    return (pd.DataFrame(al) if al else pd.DataFrame()), False


def _api_key() -> str:
    """Llave de Drivin: variable, secrets (Streamlit Cloud) o el archivo que usa
    descargar_drivin.py en el PC (%LOCALAPPDATA%\\MC1\\drivin_api_key.txt)."""
    key = os.environ.get("DRIVIN_API_KEY", "")
    if not key:
        try:
            key = st.secrets["DRIVIN_API_KEY"]
        except Exception:
            key = ""
    if not key:
        for c in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "MC1"),
                  os.path.dirname(os.path.abspath(__file__))):
            a = os.path.join(c, "drivin_api_key.txt")
            if os.path.exists(a):
                with open(a, encoding="utf-8-sig") as f:
                    key = f.read().strip()
                if key:
                    break
    return key


@st.cache_data(ttl=600, show_spinner=False)
def camiones(fecha_iso: str) -> pd.DataFrame:
    """Camión de cada sala de piso según el plan de Drivin (CV + ruta)."""
    if not _api_key():
        return pd.DataFrame(columns=["cod_cv", "ruta", "camion"])
    try:
        r = requests.get(URL_PODS, timeout=60,
                         headers={"X-API-KEY": _api_key(), "Content-Type": "application/json"},
                         params={"start_date": fecha_iso, "end_date": fecha_iso})
        r.raise_for_status()
    except Exception:
        return pd.DataFrame(columns=["cod_cv", "ruta", "camion"])
    filas = []
    for p in r.json().get("response", []) or []:
        cv = CV_DRIVIN.get(str(p.get("schema_name") or "").upper().strip())
        if cv:
            filas.append({"cod_cv": cv, "ruta": str(p.get("address_code") or "").strip()[-4:],
                          "camion": p.get("vehicle_code")})
    d = pd.DataFrame(filas)
    if d.empty:
        return pd.DataFrame(columns=["cod_cv", "ruta", "camion"])
    return (d.dropna(subset=["camion"]).groupby(["cod_cv", "ruta"])["camion"]
             .agg(lambda s: ", ".join(sorted({str(x) for x in s}))).reset_index())


def _pesos(x) -> str:
    return "—" if pd.isna(x) else f"${x:,.0f}".replace(",", ".")


def _n(x) -> str:
    return f"{x:,.0f}".replace(",", ".")


def excel(df: pd.DataFrame) -> bytes:
    """Una sola hoja, en el orden de gestión (CV → cadena → sala)."""
    b = io.BytesIO()
    with pd.ExcelWriter(b, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="Alertas")
        ws = w.sheets["Alertas"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            largo = max(len(str(c.value or "")) for c in col[:200])
            ws.column_dimensions[col[0].column_letter].width = min(max(10, largo + 2), 60)
    return b.getvalue()


# ── 2. Vista ───────────────────────────────────────────────────
# (15-12-2026) Estilo nuevo, igual al resto del dashboard. Todo el CSS vive aquí
# porque este archivo también corre solo en el PC (reporte de rechazo).
ROJO, AMBAR, AZUL, VERDE = "#dc2626", "#d97706", "#2563eb", "#16a34a"
CSS = """<style>
.ar-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;margin:.2rem 0 .4rem}
.ar-head h2{margin:0;color:#003087;font-weight:800}
.ar-head p{margin:.25rem 0 0;color:#64748b;font-size:.9rem;max-width:760px}
.ar-badge{display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:999px;font-weight:700;font-size:.78rem;background:#fef3c7;color:#92400e;white-space:nowrap}
.ar-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:.6rem 0 .4rem}
.ar-card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:14px 16px;box-shadow:0 1px 3px rgba(15,23,42,.06)}
.ar-lbl{font-size:.78rem;font-weight:700;color:#475569;text-transform:uppercase;letter-spacing:.3px}
.ar-val{font-size:1.85rem;font-weight:800;margin:4px 0 2px;line-height:1.1}
.ar-sub{font-size:.8rem;color:#64748b}
.ar-split{display:flex;height:12px;border-radius:6px;overflow:hidden;gap:3px;background:#f1f5f9;margin-top:8px}
.ar-sec{display:flex;align-items:center;gap:10px;margin:1.3rem 0 .5rem;flex-wrap:wrap}
.ar-sec b{font-size:1.08rem;color:#0f172a}
.ar-pill{font-weight:700;font-size:.78rem;padding:4px 10px;border-radius:999px}
.ar-sec span.d{color:#64748b;font-size:.85rem}
.ar-salas{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.ar-sala{background:#fff;border:1px solid #e2e8f0;border-left:5px solid;border-radius:12px;padding:10px 14px}
.ar-sala .t{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.ar-sala .t b{color:#0f172a;font-size:.95rem}
.ar-sala .t .m{font-weight:800;font-size:1.1rem;white-space:nowrap}
.ar-sala .s{color:#64748b;font-size:.8rem;margin-top:2px}
.ar-sala .c{margin-top:6px;font-size:.8rem;color:#334155}
@media (max-width:900px){.ar-grid{grid-template-columns:repeat(2,1fr);gap:8px}.ar-val{font-size:1.4rem}.ar-card{padding:10px 12px}}
</style>"""


def _card(titulo, valor, sub, color="#003087", extra=""):
    return (f'<div class="ar-card"><div class="ar-lbl">{titulo}</div>'
            f'<div class="ar-val" style="color:{color}">{valor}</div><div class="ar-sub">{sub}</div>{extra}</div>')


def _seccion(titulo, pill, color, detalle=""):
    st.markdown(f'<div class="ar-sec"><b>{titulo}</b>'
                f'<span class="ar-pill" style="background:{color}1a;color:{color}">{pill}</span>'
                f'<span class="d">{detalle}</span></div>', unsafe_allow_html=True)


def _salas_prioridad(x: pd.DataFrame, n: int = 6):
    """'Dónde mirar primero': las salas con más $ en riesgo, en tarjetas."""
    g = (x.groupby(["cv", "cadena", "sala"], as_index=False)
          .agg(riesgo=("riesgo_pesos", "sum"), alertas=("producto", "count"),
               alta=("prioridad", lambda s: int((s == ALTA).sum())),
               camion=("camion", "first"),
               cs=("dueno", lambda s: int((s == CS).sum())), log=("dueno", lambda s: int((s == LOG).sum())))
          .sort_values("riesgo", ascending=False).head(n))
    if g.empty:
        return
    tarjetas = []
    for _, r in g.iterrows():
        col = ROJO if r["alta"] else AMBAR
        quien = " · ".join(t for t in (f"{r['cs']} customer service" if r["cs"] else "",
                                       f"{r['log']} logística" if r["log"] else "") if t)
        alta_txt = f' · <b style="color:{ROJO}">{r["alta"]} alta</b>' if r["alta"] else ""
        tarjetas.append(
            f'<div class="ar-sala" style="border-left-color:{col}">'
            f'<div class="t"><b>{escape(str(r["sala"]))[:40]}</b><span class="m" style="color:{col}">{_pesos(r["riesgo"])}</span></div>'
            f'<div class="s">{escape(str(r["cadena"]))} · {escape(str(r["cv"]))} · camión {escape(str(r["camion"]))}</div>'
            f'<div class="c">{r["alertas"]} producto{"s" if r["alertas"] != 1 else ""}{alta_txt} · {quien}</div></div>')
    _seccion("Dónde mirar primero", "más $ en riesgo", ROJO, f"las {len(g)} salas con más plata en juego")
    st.markdown(f'<div class="ar-salas">{"".join(tarjetas)}</div>', unsafe_allow_html=True)


def _df(data, **kw):
    """st.dataframe a todo el ancho: width="stretch" (Streamlit nuevo) o
    use_container_width (el Streamlit del PC puede ser más antiguo)."""
    try:
        return st.dataframe(data, width="stretch", **kw)
    except Exception:
        return st.dataframe(data, use_container_width=True, **kw)


def _tabla(x: pd.DataFrame, con_resultado: bool, clave: str):
    cols = [c for c in VISTA if c in x.columns
            and (con_resultado or c not in ("estado", "rechazado_bj"))]
    v = x[cols].rename(columns=VISTA)
    _df(
        v, hide_index=True, height=min(38 * (len(v) + 1) + 4, 520),
        key=clave,
        column_config={
            "Programado (bandejas)": st.column_config.NumberColumn(format="%g"),
            "Cargar (bandejas)": st.column_config.NumberColumn(format="%g"),
            "Rechazado (bandejas)": st.column_config.NumberColumn(format="%g"),
            "Por qué": st.column_config.TextColumn(width="large"),
            "Antepenúltima": st.column_config.TextColumn(width="small"),
            "Penúltima": st.column_config.TextColumn(width="small"),
            "Última": st.column_config.TextColumn(width="small"),
        })


_DIAS_CORTOS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def _repartir(res: pd.DataFrame) -> dict:
    """(17-12-2026) Cómo terminó cada alerta de un día, en 4 grupos que suman el total:
      ❌ se rechazó igual (sobre stock, desfasado, error en OC o sin agenda)
      ↩️ se rechazó por otro motivo (horario, local cerrado…)
      ✅ se gestionó: se mandó menos o no se mandó, y no volvió
      ⚪ llegó completa y no se rechazó (falsa alarma)"""
    est = res["estado"].astype(str)
    aj = res["se_ajusto"].astype(str).str.lower().isin(["true", "1"])
    rech = est.eq("Se rechazó")
    otro = ~rech & est.eq("Rechazo por otro motivo")
    gest = ~rech & ~otro & aj
    return {"alertas": len(res), "rech": int(rech.sum()), "otro": int(otro.sum()),
            "gest": int(gest.sum()), "ok": int((~rech & ~otro & ~gest).sum())}


def _seguimiento():
    """(17-12-2026, Jano: "me cuesta entender") ¿Está acertando la alerta?, en simple.
    Una frase y 4 números que suman las alertas del día: de las que avisamos, cuántas
    se rechazaron igual, cuántas se gestionaron y no volvieron y cuántas llegaron sin
    rechazo. Más el % del rechazo evitable que ya estaba avisado. Debajo, lo mismo por
    CV y por día. Sale del resultado de cada día (resultado_<f>) y del seguimiento."""
    seg = _leer("seguimiento.json.gz")
    with st.expander("¿Está acertando la alerta?", expanded=True):
        if not seg:
            st.caption("Aún no hay días medidos: se miden cuando el día ya se entregó.")
            return
        s = pd.DataFrame(seg)
        po = globals().get("_pesos_oficiales")          # $ con nota de crédito (solo PC)
        if po:
            po(s)
        filas = []
        for f in sorted(s["fecha_entrega"].unique()):
            res = _leer(f"resultado/{f}.json.gz")
            if not res:
                continue
            r = pd.DataFrame(res)
            for cv, g in r.groupby("cv"):
                x = s[(s["fecha_entrega"] == f) & (s["cv"] == cv)]
                filas.append({"fecha": f, "cv": cv, **_repartir(g),
                              "avisado": float(x["rechazo_alertado"].sum()),
                              "evitable": float(x["rechazo_total_motivos"].sum())})
        if not filas:
            st.caption("Aún no hay días medidos: se miden cuando el día ya se entregó.")
            return
        t = pd.DataFrame(filas)
        cols = ["alertas", "rech", "otro", "gest", "ok", "avisado", "evitable"]
        dia = t.groupby("fecha")[cols].sum().reset_index().assign(cv="Total")
        u = dia.iloc[-1]
        f = pd.Timestamp(u["fecha"])
        pct = u["avisado"] / u["evitable"] if u["evitable"] else float("nan")

        # ── La frase ──
        otro_txt = (f", **{int(u['otro'])}** se rechazaron por otro motivo (horario, local "
                    f"cerrado…)" if u["otro"] else "")
        st.markdown(
            f"#### El {_DIAS_CORTOS[f.weekday()]} {f:%d-%m} avisamos {int(u['alertas'])} "
            f"alertas\n"
            f"**{int(u['rech'])}** se rechazaron igual, **{int(u['gest'])}** se gestionaron y no "
            f"volvieron{otro_txt} y **{int(u['ok'])}** llegaron completas sin rechazo.")
        c = st.columns(4)
        c[0].metric("❌ Se rechazaron igual", f"{int(u['rech'])}",
                    help="La avisamos y volvió por sobre stock, desfasado, error en OC o sin "
                         "agenda: acertamos, pero no se alcanzó a evitar.")
        c[1].metric("✅ Se gestionaron", f"{int(u['gest'])}",
                    help="Se mandó menos de lo programado (o no se mandó) y no volvió: "
                         "probable rechazo evitado.")
        c[2].metric("⚪ Llegaron sin rechazo", f"{int(u['ok'])}",
                    help="Nadie la tocó, se entregó completa y la sala la recibió: "
                         "falsa alarma.")
        c[3].metric("🎯 Del rechazo evitable, lo teníamos avisado",
                    f"{pct:.0%}".replace("nan%", "—"),
                    help="De todo lo que volvió ese día por sobre stock, desfasado, error en "
                         "OC o sin agenda (salas de piso del piloto), cuánto estaba en la lista "
                         "del día antes.")
        st.caption("Lo que buscamos: que suban las ✅ (se actuó y no volvió) y bajen las ❌ "
                   "(avisamos y nadie actuó) y las ⚪ (falsas alarmas).")

        # ── Por CV y por día ──
        v = pd.concat([t, dia], ignore_index=True)
        v["_tot"] = (v["cv"] == "Total").astype(int)
        v = v.sort_values(["fecha", "_tot", "cv"], ascending=[False, True, True])
        v["Entrega"] = pd.to_datetime(v["fecha"]).map(
            lambda d: f"{_DIAS_CORTOS[d.weekday()]} {d:%d-%m}")
        v["avisado_pct"] = (v["avisado"] / v["evitable"].where(v["evitable"] > 0) * 100).round(0)
        vista = v[["Entrega", "cv", "alertas", "rech", "gest", "ok", "otro", "avisado_pct"]].rename(
            columns={"cv": "CV", "alertas": "Avisamos", "rech": "❌ Se rechazaron",
                     "gest": "✅ Se gestionaron", "ok": "⚪ Sin rechazo",
                     "otro": "Otro motivo", "avisado_pct": "🎯 % del rechazo avisado"})
        if not v["otro"].any():
            vista = vista.drop(columns="Otro motivo")
        st.markdown("**Por CV y por día**")
        _df(vista, hide_index=True,
            column_config={"🎯 % del rechazo avisado":
                           st.column_config.NumberColumn(format="%d %%")})
    if "_evaluacion" in globals():
        _evaluacion()


def render(carpeta: str | None = None):
    """carpeta=None: lee del repo privado (reporte-drivin). carpeta=ruta: lee los
    parquet que deja prediccion_rechazo.py en el PC (reporte de rechazo)."""
    global _CARPETA
    _CARPETA = carpeta
    hoy = datetime.now(TZ_CHILE).date()
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="ar-head"><div><h2>Alerta de rechazo · antes de cargar</h2>'
                '<p>Qué sala y producto de la POM tiene alta probabilidad de rechazo, qué hacer y quién '
                'lo acciona. Solo salas de piso. Se arma cada mañana y se repite a las 13:20 '
                '(la de mañana se rearma con la POM más nueva).</p></div>'
                '<span class="ar-badge">🧪 Piloto · Lo Espejo y Grandes Clientes</span></div>',
                unsafe_allow_html=True)

    if not _configurado():
        st.warning("Faltan los secrets HISTORICO_REPO y HISTORICO_TOKEN." if _en_github() else
                   f"Aún no hay alertas en {carpeta}: corre prediccion_rechazo.py.")
        return

    # --- Filtros: fecha → CV → cadena → sala -----------------------------------
    f1, f2, f3, f4, f5 = st.columns([1, 1, 1.3, 1.7, 0.6])
    with f5:
        st.write("")
        if st.button("🔄 Actualizar", key="al_refrescar", help="Vuelve a leer la alerta más nueva"):
            for f in (_leer_github, _leer_local, camiones):   # solo lo leído por esta pestaña
                getattr(f, "clear", lambda: None)()
    with f1:
        fecha = st.date_input("📅 Fecha de entrega", value=hoy + timedelta(days=1),
                              min_value=hoy - timedelta(days=30), max_value=hoy + timedelta(days=3),
                              key="al_fecha")
    try:
        d, medido = cargar(fecha.isoformat())
    except requests.RequestException as e:
        st.error(f"No se pudo leer la alerta: {e}")
        return
    if d.empty:
        st.info(f"No hay alerta para el {fecha:%d/%m}. Cada entrega se alerta dos días antes y "
                "el día antes, en la corrida de la mañana (y a las 13:20).")
        _seguimiento()
        return
    # Alertas armadas antes del paso a bandejas (14-12): se muestran en unidades
    for b, u in (("programado_bj", "programado_u"), ("sugerido_bj", "sugerido_u"),
                 ("rechazado_bj", "rechazado_u")):
        if u in d.columns and b not in d.columns:
            d[b] = d[u]
    d = separar_entregas(d)
    d["cod_cv"] = d["cod_cv"].astype(str)
    d["ruta"] = d["ruta"].astype(str)
    cam = camiones(fecha.isoformat())
    d = d.merge(cam, on=["cod_cv", "ruta"], how="left")
    d["camion"] = d["camion"].fillna("—")
    for c in ("cadena", "sala"):
        d[c] = d[c].fillna("Sin dato")

    with f2:
        cvs = sorted(d["cv"].dropna().unique())
        f_cv = st.selectbox("🏭 CV", ["Todos"] + cvs, key="al_cv")
    x = d if f_cv == "Todos" else d[d["cv"] == f_cv]
    with f3:
        f_cad = st.multiselect("🏬 Cadena", sorted(x["cadena"].unique()), key="al_cad",
                               placeholder="Todas")
    if f_cad:
        x = x[x["cadena"].isin(f_cad)]
    with f4:
        f_sala = st.selectbox("📍 Sala", ["Todas"] + sorted(x["sala"].unique()), key="al_sala")
    if f_sala != "Todas":
        x = x[x["sala"] == f_sala]
    x = x.sort_values(["cv", "cadena", "sala", "riesgo_pesos"], ascending=[True, True, True, False])

    # --- Tarjetas ---------------------------------------------------------------
    n_alta = int((x["prioridad"] == ALTA).sum())
    n_cs, n_log = int((x["dueno"] == CS).sum()), int((x["dueno"] == LOG).sum())
    tot = max(len(x), 1)
    split = (f'<div class="ar-split"><div style="width:{n_alta / tot * 100:.1f}%;background:{ROJO}"></div>'
             f'<div style="width:{(len(x) - n_alta) / tot * 100:.1f}%;background:{AMBAR}"></div></div>')
    pct = x["riesgo_pesos"].sum() / x["valor_programado"].sum() * 100 if x["valor_programado"].sum() else 0
    tarjetas = [
        _card("Alertas", _n(len(x)), f"{x['sala'].nunique()} salas · {x['cadena'].nunique()} cadenas"),
        _card("🔴 Prioridad alta", _n(n_alta), f"{_n(len(x) - n_alta)} media · prob. ≥ 50 %", ROJO if n_alta else "#003087", split),
        _card("$ en riesgo", _pesos(x["riesgo_pesos"].sum()),
              f"{pct:.0f} % de {_pesos(x['valor_programado'].sum())} programados", ROJO),
    ]
    if medido:
        rech = int((x["estado"] == "Se rechazó").sum())
        tarjetas.append(_card("Qué pasó", f"{rech} de {len(x)}",
                              f"se rechazaron · {_n(x['se_ajusto'].sum())} ajustadas · "
                              f"{_pesos(x['rechazado_pesos'].sum())} rechazados", ROJO if rech else VERDE))
    else:
        tarjetas.append(_card("Quién acciona", f"{n_cs} · {n_log}", "customer service · logística", AZUL,
                              f'<div class="ar-split"><div style="width:{n_cs / tot * 100:.1f}%;background:{AZUL}"></div>'
                              f'<div style="width:{n_log / tot * 100:.1f}%;background:{VERDE}"></div></div>'))
    st.markdown(f'<div class="ar-grid">{"".join(tarjetas)}</div>', unsafe_allow_html=True)
    gen = str(x["alertado"].dropna().max() if "alertado" in x else "")
    _salas_prioridad(x)
    with st.expander("ℹ️ Cómo leer la alerta"):
        st.caption(f"Alerta armada {gen} con la POM de MC1. Ordenado por CV → cadena → sala. "
                   "Camión: sale del plan de Drivin cuando está cargado (solo salas de piso). "
                   "Cantidades en bandejas (bultos). Cargar = lo que la sala se quedó en su última "
                   "entrega. Últimas 3 entregas: fecha, ✅ recibió todo · ❌ rechazó X de Y · "
                   "⚠️ rechazo por otro motivo. Van todas las 🔴 Alta y las 20 🟠 Media de más $ "
                   "por CV.")

    # --- Bloques por dueño ------------------------------------------------------
    cs, lg = x[x["dueno"] == CS], x[x["dueno"] == LOG]
    _seccion("🧑‍💼 Customer service", f"{len(cs)} alertas · {_pesos(cs['riesgo_pesos'].sum())}", AZUL,
             "Sobre stock, error en OC o sin entrega agendada")
    st.caption("🔴 Alta: acción directa (no cargar o cargar solo lo que la sala acepta). 🟠 Media: confirmar "
               "con el supervisor; 'Cargar' es lo que la sala se quedó en su última entrega.")
    if len(cs):
        _tabla(cs, medido, "al_cs")
    _seccion("🚚 Logística", f"{len(lg)} alertas · {_pesos(lg['riesgo_pesos'].sum())}", VERDE,
             "Producto desfasado")
    st.caption("La sala viene rechazando este producto por desfasado: cargar el lote con más vida útil.")
    if len(lg):
        _tabla(lg, medido, "al_log")

    cols = ["fecha_entrega", "cv", "cadena", "subcadena", "sala", "cliente", "ruta", "camion",
            "supervisor", "modelo", "dueno", "prioridad", "cod", "producto", "oc",
            "u_por_bandeja", "programado_bj", "por_que", "accion", "sugerido_bj", "historial",
            "probabilidad", "riesgo_pesos", "valor_programado", "estado", "entregado_bj",
            "rechazado_bj", "rechazado_pesos", "motivo_mc1", "programado_u", "sugerido_u",
            "entregado_u", "rechazado_u"]
    st.download_button("⬇️ Descargar en Excel", excel(x[[c for c in cols if c in x.columns]]),
                       file_name=f"alerta_rechazo_{fecha:%Y-%m-%d}.xlsx", key="al_xls",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    _seguimiento()
