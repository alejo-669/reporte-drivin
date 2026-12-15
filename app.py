"""
Dashboard Operacional Drivin — Bimbo Ideal
==========================================
Multi-page sidebar · Tema claro Bimbo
Zona horaria: America/Santiago · Auto-refresh 5 min
"""
import os, json, sqlite3
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from streamlit_autorefresh import st_autorefresh
import estado_dato   # ¿CxS con dato programado o distribuido? (botón 3 del bot DRIVIN)
import historico_drivin   # días anteriores a la ventana de la API (respaldo diario en GitHub)
import espera_apertura   # primera sala: la espera cuenta desde la apertura (08:00)

# ── Config ──────────────────────────────────────────────────
TZ_CHILE = ZoneInfo("America/Santiago")
NOW_CHILE = datetime.now(TZ_CHILE)
BIMBO_BLUE = "#003087"
BIMBO_CELESTE = "#38bdf8"
BIMBO_GREEN = "#16a34a"
BIMBO_RED = "#dc2626"
DB_PATH = "espera_historica.db"
ALERTA_MIN_SALA = 90   # min en sala para alerta
ALERTA_HR_INICIO = 7   # hora para alerta sin iniciar

st.set_page_config(page_title="Drivin — Bimbo Ideal", page_icon="🚛", layout="wide", initial_sidebar_state="expanded")
st_autorefresh(interval=600_000, key="data_refresh")

# ── Helpers ─────────────────────────────────────────────────
STATUS_MAP = {"approved": "Aprobado", "rejected": "Rechazado", "partial": "Parcial", "pending": "Pendiente"}
def translate_status(v):
    return "-" if pd.isna(v) or v is None or v == "" else STATUS_MAP.get(str(v).lower(), str(v))
def clean_none(v):
    return "-" if pd.isna(v) or v is None or str(v).strip().lower() in ("none","nan","") else v
def fmt_bultos(v):
    try: return int(float(v))
    except: return 0
def parse_hour_chile(dt_str):
    if not dt_str or pd.isna(dt_str): return "-"
    try:
        dt = pd.to_datetime(dt_str)
        if dt.tzinfo is None: dt = dt.tz_localize("UTC")
        return dt.astimezone(TZ_CHILE).strftime("%H:%M")
    except: return "-"

# Color functions
def color_status(v):
    if v=="Aprobado": return "background-color:#dcfce7;color:#166534"
    if v=="Rechazado": return "background-color:#fee2e2;color:#991b1b"
    if v in("Parcial","Pendiente"): return "background-color:#fef9c3;color:#854d0e"
    return ""
def color_estado(v):
    if v=="Finalizada": return "background-color:#dcfce7;color:#166534"
    if v=="En ruta": return "background-color:#dbeafe;color:#1e40af"
    if v=="Sin iniciar": return "background-color:#fee2e2;color:#991b1b"
    return ""
def color_ubicacion(v):
    s=str(v)
    if "Sin iniciar" in s: return "background-color:#fee2e2;color:#991b1b"
    if "En sala" in s: return "background-color:#fef9c3;color:#854d0e"
    if "Pendiente" in s: return "background-color:#dbeafe;color:#1e40af"
    if "Visitada" in s: return "background-color:#e0e7ff;color:#3730a3"
    if "finalizada" in s.lower() or "Entregada" in s: return "background-color:#dcfce7;color:#166534"
    return ""
def color_vuelta(v):
    return "background-color:#fef9c3;color:#854d0e" if v=="Segunda vuelta" else ""
def color_cxs(v):
    try:
        n=float(str(v).replace("%",""))
        if n>10: return "background-color:#fee2e2;color:#991b1b"
        if n>5: return "background-color:#fef9c3;color:#854d0e"
        if n>0: return "background-color:#dcfce7;color:#166534"
    except: pass
    return ""
def color_maxcube(v):
    try:
        n=float(str(v).replace("%",""))
        if n<50: return "background-color:#fee2e2;color:#991b1b"
        if n<75: return "background-color:#fef9c3;color:#854d0e"
        return "background-color:#dcfce7;color:#166534"
    except: pass
    return ""

PLOTLY_BASE = dict(template="plotly_white", paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(255,255,255,1)", font=dict(color="#1a1a2e",size=12), margin=dict(l=10,r=10,t=30,b=10))

# ── Snapshot DB ─────────────────────────────────────────────
def init_db():
    conn=sqlite3.connect(DB_PATH)
    conn.execute("DROP TABLE IF EXISTS espera_snapshots")
    conn.execute("""CREATE TABLE IF NOT EXISTS espera_visitas(
        address_code TEXT, planned_date TEXT, tracked_arrival TEXT,
        tracked_service_time REAL, tracked_leave TEXT, snapshot_at TEXT,
        PRIMARY KEY(address_code,planned_date,tracked_arrival))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS tst_tracking(
        vehicle_code TEXT, address_code TEXT, planned_date TEXT,
        tst_prev REAL, tst_current REAL, updated_at TEXT,
        PRIMARY KEY(vehicle_code,address_code,planned_date))""")
    conn.commit(); conn.close()

def save_espera_snapshot(records):
    conn=sqlite3.connect(DB_PATH)
    for r in records:
        tst=r.get("tracked_service_time"); ta=r.get("tracked_arrival")
        vc=r.get("vehicle_code"); ac=r.get("address_code"); pd_=r.get("planned_date")
        # Save TST tracking (prev vs current)
        if tst and tst>0 and vc and ac:
            try:
                ex=conn.execute("SELECT tst_current FROM tst_tracking WHERE vehicle_code=? AND address_code=? AND planned_date=?",
                    (vc,ac,pd_)).fetchone()
                if ex:
                    conn.execute("UPDATE tst_tracking SET tst_prev=tst_current,tst_current=?,updated_at=? WHERE vehicle_code=? AND address_code=? AND planned_date=?",
                        (tst,NOW_CHILE.isoformat(),vc,ac,pd_))
                else:
                    conn.execute("INSERT INTO tst_tracking VALUES(?,?,?,?,?,?)",
                        (vc,ac,pd_,0,tst,NOW_CHILE.isoformat()))
            except: pass
        # Save espera visitas
        if tst and tst>0 and ta:
            try:
                ex=conn.execute("SELECT tracked_service_time FROM espera_visitas WHERE address_code=? AND planned_date=? AND tracked_arrival=?",
                    (ac,pd_,ta)).fetchone()
                if ex:
                    if tst>ex[0]:
                        conn.execute("UPDATE espera_visitas SET tracked_service_time=?,tracked_leave=?,snapshot_at=? WHERE address_code=? AND planned_date=? AND tracked_arrival=?",
                            (tst,r.get("tracked_leave"),NOW_CHILE.isoformat(),ac,pd_,ta))
                else:
                    conn.execute("INSERT INTO espera_visitas VALUES(?,?,?,?,?,?)",
                        (ac,pd_,ta,tst,r.get("tracked_leave"),NOW_CHILE.isoformat()))
            except: pass
    conn.commit(); conn.close()

def get_tst_variaciones(vehicle_codes,planned_date):
    """Retorna dict: (vehicle_code,address_code) → True si TST cambió (camión está ahí)"""
    conn=sqlite3.connect(DB_PATH); result={}
    try:
        ph=",".join(["?"]*len(vehicle_codes))
        rows=conn.execute(f"SELECT vehicle_code,address_code,tst_prev,tst_current FROM tst_tracking WHERE vehicle_code IN({ph}) AND planned_date=?",
            vehicle_codes+[planned_date]).fetchall()
        for vc,ac,prev,curr in rows:
            # Si tst_current > tst_prev → el tiempo está creciendo → camión está ahí
            result[(vc,ac)]=curr>prev and prev>0
    except: pass
    conn.close(); return result

def get_espera_historica(dates,descuentos=None):
    """Total, máximo y pasadas por sala y fecha.
    descuentos: {(sala, fecha, llegada): min} antes de la apertura en la primera sala
    (espera_apertura.py); se restan pasada por pasada, con piso 0."""
    conn=sqlite3.connect(DB_PATH); result={}; descuentos=descuentos or {}
    try:
        ph=",".join(["?"]*len(dates))
        for ac,pd_,ta,tst in conn.execute(f"SELECT address_code,planned_date,tracked_arrival,tracked_service_time FROM espera_visitas WHERE planned_date IN({ph})",dates).fetchall():
            t=max((tst or 0)-descuentos.get((ac,pd_,ta),0),0)
            r=result.setdefault((ac,pd_),{"total":0,"max":0,"visitas":0})
            r["total"]+=t; r["max"]=max(r["max"],t); r["visitas"]+=1
    except: pass
    conn.close(); return result

# ── Data Loading ────────────────────────────────────────────
@st.cache_data(ttl=3600)
def load_vehicle_info():
    import requests
    api_key=os.environ.get("DRIVIN_API_KEY","")
    if not api_key:
        try: api_key=st.secrets["DRIVIN_API_KEY"]
        except: return {},{}
    try:
        resp=requests.get("https://external.driv.in/api/external/v2/vehicles",headers={"X-API-KEY":api_key,"Content-Type":"application/json"},timeout=30)
        resp.raise_for_status(); vehicles=resp.json().get("response",[])
    except: return {},{}
    fletes,caps={},{}
    for v in vehicles:
        c=v.get("code","")
        if c:
            c3=v.get("capacity_3",0) or 0
            c1=v.get("capacity_1",0) or 0
            if c3>0: fletes[c]=int(c3)
            if c1>0: caps[c]=int(c1)
    return fletes,caps

VENTANA_API=6   # días hacia atrás que se leen en vivo desde Drivin; lo anterior sale del respaldo

# CV que NO se muestran en este dashboard (TELEVENTA ya se sigue en otro dashboard)
CV_EXCLUIDOS=("TELEVENTA",)

def cv_excluido(nombre):
    """True si el CV está en la lista de excluidos (comparación sin mayúsculas/minúsculas)."""
    n=str(nombre or "").upper()
    return any(x in n for x in CV_EXCLUIDOS)

def primer_dia_api():
    return NOW_CHILE.date()-timedelta(days=VENTANA_API)

@st.cache_data(ttl=600)
def load_data(start_date,end_date):
    import requests
    api_key=os.environ.get("DRIVIN_API_KEY","")
    if not api_key:
        try: api_key=st.secrets["DRIVIN_API_KEY"]
        except: return pd.DataFrame()
    desde=datetime.strptime(start_date,"%Y-%m-%d").date()
    hasta=datetime.strptime(end_date,"%Y-%m-%d").date()
    limite=primer_dia_api()
    records=[]
    # 1) Días antiguos → respaldo diario en GitHub (si está configurado)
    if desde<limite:
        hist,_=historico_drivin.cargar(desde,min(hasta,limite-timedelta(days=1)))
        records.extend(hist)
    # 2) Días recientes y futuros → API de Drivin en vivo
    if hasta>=limite:
        try:
            resp=requests.get("https://external.driv.in/api/external/v2/pods",
                headers={"X-API-KEY":api_key,"Content-Type":"application/json"},
                params={"start_date":max(desde,limite).strftime("%Y-%m-%d"),"end_date":end_date},timeout=30)
            resp.raise_for_status(); vivos=resp.json().get("response",[])
            records.extend(vivos)
            try: init_db(); save_espera_snapshot(vivos)
            except: pass
            # Todas las pasadas por sala al repo privado (visitas_github.py):
            # las lee el reporte de rechazo. Sin VISITAS_TOKEN no hace nada.
            try:
                import visitas_github
                visitas_github.registrar(vivos)
            except Exception: pass
        except Exception as e:
            st.error(f"Error API: {e}")
    # Fuera los CV excluidos (TELEVENTA) antes de armar la tabla
    records=[r for r in records if not cv_excluido(r.get("schema_name"))]
    if not records: return pd.DataFrame()
    rows=[]
    for r in records:
        base={"planned_date":r.get("planned_date"),"vehicle_code":r.get("vehicle_code"),
            "schema_name":r.get("schema_name"),"fleet_name":r.get("fleet_name"),
            "route_is_started":r.get("route_is_started"),"route_is_finished":r.get("route_is_finished"),
            "route_started_at":r.get("route_started_at"),"route_finished_at":r.get("route_finished_at"),
            "driver_name":(r.get("driver_name") or "").strip(),"employer_name":r.get("employer_name"),
            "address_name":r.get("address_name"),"address_code":r.get("address_code"),
            "address_city":r.get("address_city"),"address_postal_code":r.get("address_postal_code"),
            "tracked_arrival":r.get("tracked_arrival"),
            "tracked_leave":r.get("tracked_leave"),"tracked_service_time":r.get("tracked_service_time"),
            "visit_arrival":r.get("visit_arrival"),"visit_leave":r.get("visit_leave"),
            "trip_number":r.get("trip_number"),"route_code":r.get("route_code"),
            "eta":r.get("eta"),
            "time_window_start":(r.get("time_window") or {}).get("start"),
            "time_window_end":(r.get("time_window") or {}).get("end")}
        for o in r.get("orders",[]):
            rows.append({**base,"order_code":o.get("code"),"status":o.get("status"),
                "reason":o.get("reason"),"otif":o.get("otif"),"near_pod":o.get("near_pod"),
                "units_1":o.get("units_1") or 0,"units_2":o.get("units_2") or 0,
                "units_3":o.get("units_3") or 0,"client_name":o.get("client_name"),
                "tags":json.dumps(o.get("tags",[])),"pod_arrival":o.get("pod_arrival"),
                "dato_dist":estado_dato.es_distribuido(o)})   # True = ya pasó por el botón 3
    df=pd.DataFrame(rows)
    df["units_1"]=df["units_1"].apply(fmt_bultos)
    df["units_2"]=df["units_2"].apply(lambda x:int(float(x)) if pd.notna(x) and x!=0 else 0)
    df["units_3"]=df["units_3"].apply(lambda x:int(float(x)) if pd.notna(x) and x!=0 else 0)
    df["status_display"]=df["status"].apply(translate_status)
    df["tipo_viaje"]=df["trip_number"].apply(lambda x:"Primera vuelta" if x==1 else("Segunda vuelta" if x==2 else "-"))
    for col in ["reason","near_pod","client_name","driver_name","address_city","employer_name","address_postal_code"]:
        if col in df.columns: df[col]=df[col].apply(clean_none)
    # Espera calculada
    if "tracked_arrival" in df.columns and "tracked_leave" in df.columns:
        df["_a"]=pd.to_datetime(df["tracked_arrival"],errors="coerce")
        df["_l"]=pd.to_datetime(df["tracked_leave"],errors="coerce")
        df["espera_calculada"]=((df["_l"]-df["_a"]).dt.total_seconds()/60).round(0)
        df["espera_calculada"]=df["espera_calculada"].apply(lambda x:int(x) if pd.notna(x) and x>0 else None)
        df.drop(columns=["_a","_l"],inplace=True)
    else: df["espera_calculada"]=None
    df["espera_real"]=df[["tracked_service_time","espera_calculada"]].max(axis=1)
    # Primera sala del camión: la espera cuenta desde las 08:00 (apertura de recepción).
    # El resto de las salas sigue igual. Ver espera_apertura.py
    _ll=espera_apertura.llegada_chile(df)
    df["es_primera_sala"]=espera_apertura.marcar_primera_sala(df,_ll)
    _antes=espera_apertura.minutos_antes_apertura(_ll,df["es_primera_sala"])
    df["espera_pre_apertura"]=pd.concat([_antes,df["espera_real"].fillna(0)],axis=1).min(axis=1).round(0)
    df["espera_bruta"]=df["espera_real"]   # lo medido por GPS, sin descuento
    df["espera_real"]=espera_apertura.descontar(df["espera_real"],_antes)
    df["tst_imputable"]=espera_apertura.descontar(df["tracked_service_time"],_antes)   # para la alerta en vivo
    _desc=espera_apertura.descuentos_por_visita(df,_antes)
    try:
        dates=df["planned_date"].dropna().unique().tolist()
        if dates:
            h=get_espera_historica(dates,_desc)
            df["_ht"]=df.apply(lambda r:(h.get((r["address_code"],r["planned_date"])) or {}).get("total"),axis=1)
            df["_hm"]=df.apply(lambda r:(h.get((r["address_code"],r["planned_date"])) or {}).get("max"),axis=1)
            df["visitas_gps"]=df.apply(lambda r:(h.get((r["address_code"],r["planned_date"])) or {}).get("visitas"),axis=1)
            df["espera_total_sala"]=df["_ht"].combine_first(df["espera_real"])
            df["espera_max_sala"]=df[["espera_real","_hm"]].max(axis=1)
            df["visitas_gps"]=df["visitas_gps"].fillna(1).astype(int)
            df.drop(columns=["_ht","_hm"],inplace=True)
        else: df["espera_total_sala"]=df["espera_real"]; df["espera_max_sala"]=df["espera_real"]; df["visitas_gps"]=1
    except: df["espera_total_sala"]=df["espera_real"]; df["espera_max_sala"]=df["espera_real"]; df["visitas_gps"]=1
    if not df.empty:
        df["espera_max_sala"]=df.groupby(["address_code","planned_date"])["espera_max_sala"].transform("max")
        df["espera_total_sala"]=df.groupby(["address_code","planned_date"])["espera_total_sala"].transform("max")
        df["visitas_gps"]=df.groupby(["address_code","planned_date"])["visitas_gps"].transform("max")
        # Minutos antes de apertura por sala y fecha (suma de las pasadas, sin repetir por pedido)
        _v=df[df["espera_pre_apertura"]>0].drop_duplicates(["vehicle_code","address_code","planned_date","tracked_arrival"])
        _s=_v.groupby(["address_code","planned_date"])["espera_pre_apertura"].sum()
        df["pre_apertura_sala"]=[_s.get((a,f),0) for a,f in zip(df["address_code"],df["planned_date"])]
    return df

# ── Ubicacion functions ─────────────────────────────────────
def ubicacion_vehiculos(df):
    ub={}
    # Get TST variations to know which sala has growing time
    try:
        vcs=df["vehicle_code"].unique().tolist()
        pd_=df["planned_date"].iloc[0] if not df.empty else ""
        variaciones=get_tst_variaciones(vcs,pd_)
    except: variaciones={}
    for v,g in df.groupby("vehicle_code"):
        r0=g.iloc[0]
        if not r0["route_is_started"] and not r0["route_is_finished"]: ub[v]="🔴 Sin iniciar ruta"; continue
        if r0["route_is_finished"]: ub[v]="✅ Ruta finalizada"; continue
        # Prioridad 1: sala con TST creciendo (variación detectada)
        for _,row in g.iterrows():
            if variaciones.get((v,row["address_code"]),False):
                ub[v]=f"📍 En sala {row['address_code']}"; break
        if v in ub: continue
        # Prioridad 2: tracked_arrival sin tracked_leave
        en=g[g["tracked_arrival"].notna()&g["tracked_leave"].isna()]
        if not en.empty: ub[v]=f"📍 En sala {en.iloc[0]['address_code']}"; continue
        # Prioridad 3: tst > 0, sin status, sin leave
        cand=g[(g["tracked_service_time"].notna())&(g["tracked_service_time"]>0)&(~g["status"].isin(["approved","rejected","partial"]))&(g["tracked_leave"].isna())]
        if not cand.empty: ub[v]=f"📍 En sala {cand.loc[cand['tracked_service_time'].idxmax(),'address_code']}"; continue
        # Prioridad 4: próxima sala pendiente
        pend=g[g["tracked_arrival"].isna()].copy()
        if not pend.empty:
            pend["_e"]=pd.to_datetime(pend["planned_date"]+" "+pend["eta"].fillna("23:59"),errors="coerce")
            pend=pend.sort_values("_e"); ub[v]=f"🚛 En ruta hacia sala {pend.iloc[0]['address_code']}"; continue
        ub[v]="🚛 En ruta (todas las salas visitadas)"
    return ub

def ubicacion_por_sala(df):
    sala_actual={}
    # Get TST variations
    try:
        vcs=df["vehicle_code"].unique().tolist()
        pd_=df["planned_date"].iloc[0] if not df.empty else ""
        variaciones=get_tst_variaciones(vcs,pd_)
    except: variaciones={}
    for v,g in df.groupby("vehicle_code"):
        if not g.iloc[0]["route_is_started"] or g.iloc[0]["route_is_finished"]: continue
        # Prioridad 1: sala con TST creciendo
        for idx,row in g.iterrows():
            if variaciones.get((v,row["address_code"]),False):
                sala_actual[v]=idx; break
        if v in sala_actual: continue
        # Prioridad 2: tracked_arrival sin tracked_leave
        en=g[g["tracked_arrival"].notna()&g["tracked_leave"].isna()]
        if not en.empty: sala_actual[v]=en.index[0]; continue
        # Prioridad 3: tst > 0, sin status, sin leave
        c=g[(g["tracked_service_time"].notna())&(g["tracked_service_time"]>0)&(~g["status"].isin(["approved","rejected","partial"]))&(g["tracked_leave"].isna())]
        if not c.empty: sala_actual[v]=c["tracked_service_time"].idxmax()
    def f(row):
        if not row["route_is_started"] and not row["route_is_finished"]: return "🔴 Sin iniciar ruta"
        s=str(row.get("status","")).lower(); reason=str(row.get("reason",""))
        if s in("approved","rejected","partial") or (reason not in("-","","nan","None") and pd.notna(row.get("reason"))): return "✅ Entregada"
        if row["route_is_finished"]: return "✅ Ruta finalizada"
        if row["vehicle_code"] in sala_actual and sala_actual[row["vehicle_code"]]==row.name: return f"📍 En sala {row['address_code']}"
        tst=row.get("tracked_service_time")
        if pd.notna(tst) and tst>0: return "🔵 Visitada (sin status)"
        return "🚛 Pendiente"
    return df.apply(f,axis=1)

# ── CSS ─────────────────────────────────────────────────────
st.markdown("""<style>
.stApp,[data-testid="stAppViewContainer"]{background:#fff!important;color:#1a1a2e!important}
section[data-testid="stSidebar"]{background:linear-gradient(180deg,"""+BIMBO_BLUE+""" 0%,#001a4d 100%)!important}
section[data-testid="stSidebar"] *{color:#e2e8f0!important}
section[data-testid="stSidebar"] .stSelectbox label,section[data-testid="stSidebar"] .stDateInput label,
section[data-testid="stSidebar"] .stRadio label{color:#94a3b8!important;font-size:.82rem!important}
section[data-testid="stSidebar"] [data-baseweb="select"] > div{background:#fff!important;border-color:#cbd5e1!important;color:#0f172a!important}
section[data-testid="stSidebar"] [data-baseweb="select"] div,section[data-testid="stSidebar"] [data-baseweb="select"] span,
section[data-testid="stSidebar"] [data-baseweb="select"] input{color:#0f172a!important;-webkit-text-fill-color:#0f172a!important}
section[data-testid="stSidebar"] [data-baseweb="select"] svg{fill:#0f172a!important;color:#0f172a!important}
section[data-testid="stSidebar"] [data-baseweb="input"],section[data-testid="stSidebar"] [data-baseweb="input"] > div,
section[data-testid="stSidebar"] .stDateInput > div > div{background:#fff!important;border-color:#cbd5e1!important}
section[data-testid="stSidebar"] input,section[data-testid="stSidebar"] .stDateInput input,
section[data-testid="stSidebar"] [data-baseweb="input"] div{color:#0f172a!important;-webkit-text-fill-color:#0f172a!important;font-weight:600!important}
section[data-testid="stSidebar"] .stDateInput svg{fill:#0f172a!important;color:#0f172a!important}
[data-baseweb="popover"] li,[data-baseweb="popover"] div[role="option"],[data-baseweb="menu"] li{color:#0f172a!important}
[data-baseweb="calendar"] *{color:#0f172a!important}
section[data-testid="stSidebar"] [data-testid="stDateInput"] [data-baseweb="input"],
section[data-testid="stSidebar"] [data-testid="stDateInput"] [data-baseweb="input"] *{background:#fff!important;color:#0f172a!important;-webkit-text-fill-color:#0f172a!important;opacity:1!important}
section[data-testid="stSidebar"] [data-testid="stDateInput"] input{font-weight:600!important;caret-color:#0f172a!important}
section[data-testid="stSidebar"] [data-testid="stDateInput"] input::placeholder{color:#0f172a!important;-webkit-text-fill-color:#0f172a!important;opacity:1!important}
section[data-testid="stSidebar"] [data-testid="stDateInput"] svg{fill:#0f172a!important;color:#0f172a!important}
div[data-testid="metric-container"]{background:linear-gradient(135deg,#f7faff,#edf2fa);border:1px solid #cdd9e5;border-radius:12px;padding:14px;box-shadow:0 1px 4px rgba(0,48,135,.06)}
div[data-testid="metric-container"] label{color:#5a6a7e!important;font-size:.78rem!important;font-weight:600!important;text-transform:uppercase}
div[data-testid="metric-container"] [data-testid="stMetricValue"]{font-size:1.6rem!important;font-weight:800!important;color:"""+BIMBO_BLUE+"""!important}
.stDataFrame thead tr th{background:"""+BIMBO_BLUE+"""!important;color:#fff!important;font-weight:700!important}
.alerta-box{background:linear-gradient(135deg,#fff5f5,#fee2e2);border:1px solid #f87171;border-radius:10px;padding:12px 18px;color:#b91c1c;font-weight:600;margin-bottom:.8rem}
.alerta-yellow{background:linear-gradient(135deg,#fffbeb,#fef3c7);border:1px solid #f59e0b;border-radius:10px;padding:12px 18px;color:#92400e;font-weight:600;margin-bottom:.8rem}
.alerta-blue{background:linear-gradient(135deg,#eff6ff,#dbeafe);border:1px solid #3b82f6;border-radius:10px;padding:12px 18px;color:#1e40af;font-weight:600;margin-bottom:.8rem}
.section-title{font-size:1.05rem;font-weight:700;color:"""+BIMBO_BLUE+""";margin-bottom:.5rem;padding-bottom:4px;border-bottom:2px solid """+BIMBO_CELESTE+""";display:inline-block}
.sidebar-title{font-size:1.3rem;font-weight:800;color:#fff;text-align:center;margin-bottom:1.5rem;padding:10px 0;border-bottom:2px solid """+BIMBO_CELESTE+"""}
.credito-autor{text-align:center;font-size:.72rem;line-height:1.5;color:#94a3b8!important;margin:.2rem 0 .8rem 0}
.credito-autor b{color:#e2e8f0!important;font-size:.78rem;font-weight:700}
.credito-autor span{color:"""+BIMBO_CELESTE+"""!important;font-weight:600;letter-spacing:.3px}
hr{border-color:#e2e8f0!important}
</style>""",unsafe_allow_html=True)

# ── Sidebar ─────────────────────────────────────────────────
with st.sidebar:
    st.markdown('<div class="sidebar-title">🚛 Drivin Dashboard<br>Bimbo Ideal</div>',unsafe_allow_html=True)
    page=st.radio("📖 Navegación",["🏠 Inicio","🚗 Monitoreo Flota","📦 Status Entregas","🏆 Ranking Salas","📈 Tendencias","💰 CxS por Camión","📊 Rendimiento Operador","⚖️ Plan vs Distribución","🚛 Carga 3D","🚦 Alerta rechazo"],label_visibility="collapsed")
    st.divider()
    st.markdown("**🔍 Filtros**")
    today=NOW_CHILE.date()
    DIAS_FUTURO=3   # permite ver programas ya aprobados en Drivin que aún no salen a ruta
    # Con respaldo configurado se puede ir hasta 1 año atrás; sin él, solo la ventana de la API
    min_fecha=today-timedelta(days=365 if historico_drivin.configurado() else 7)
    # Páginas de operación diaria: se mira UN solo día del plan (selector de fecha simple,
    # sin rango), así no se mezclan entregas de hoy con el plan de mañana.
    PAGINAS_UN_DIA=("🏠 Inicio","🚗 Monitoreo Flota","📦 Status Entregas")
    if page=="📈 Tendencias":
        f_dates=st.date_input("📅 Rango de fechas",value=(today-timedelta(days=6),today),max_value=today,min_value=min_fecha)
    elif page in PAGINAS_UN_DIA:
        f_dates=st.date_input("📅 Fecha del plan",value=today,max_value=today+timedelta(days=DIAS_FUTURO),
                              min_value=min_fecha,key="fecha_un_dia")
    else:
        f_dates=st.date_input("📅 Fecha",value=(today,today),max_value=today+timedelta(days=DIAS_FUTURO),min_value=min_fecha)
    # Normaliza a (inicio, fin): fecha simple, rango completo o rango a medio marcar (1 día)
    if isinstance(f_dates,date) and not isinstance(f_dates,tuple): start_d=end_d=f_dates
    elif isinstance(f_dates,tuple) and len(f_dates)==2: start_d,end_d=f_dates
    elif isinstance(f_dates,tuple) and len(f_dates)==1: start_d=end_d=f_dates[0]
    else: start_d=end_d=today
    es_futuro=start_d>today   # plan aprobado que todavía no comienza
    if es_futuro:
        st.caption("🗓️ Fecha futura: se muestra el plan aprobado en Drivin (rutas aún sin iniciar).")
    if start_d<primer_dia_api():
        # Días anteriores a la ventana de la API: se informa de dónde salen y si falta alguno
        _,sin_respaldo=historico_drivin.cargar(start_d,min(end_d,primer_dia_api()-timedelta(days=1)))
        st.caption(f"🗄️ Días anteriores al {primer_dia_api().strftime('%d/%m')} se leen del respaldo diario.")
        if sin_respaldo:
            st.caption("⚠️ Sin respaldo: "+", ".join(d.strftime("%d/%m") for d in sin_respaldo[:10])
                       +(" …" if len(sin_respaldo)>10 else ""))

# ── Comparador 48h vs 24h: pestaña independiente (no usa /pods) ──
# Esta página tiene su propio selector de fechas interno (permite fechas
# futuras y rangos largos), por eso se renderiza antes de cargar /pods.
if page=="⚖️ Plan vs Distribución":
    with st.sidebar:
        st.divider()
        st.markdown("""<div class="credito-autor">
        Creado y desarrollado por<br><b>Alejandro Salazar Crisóstomo</b><br>
        <span>Torre de Control Chile</span>
        </div>""",unsafe_allow_html=True)
        st.caption(f"Actualizado: {NOW_CHILE.strftime('%d/%m/%Y %H:%M')}")
    import plan_vs_distribucion
    plan_vs_distribucion.render()
    st.divider()
    st.caption("Dashboard Drivin · Plan vs Distribución (MC1 + Drivin)")
    st.stop()

# ── Carga 3D: pestaña independiente (tiene su propio selector de fecha) ──
# Lee rutas y composición de carga (custom_1) directo desde Drivin.
if page=="🚛 Carga 3D":
    with st.sidebar:
        st.divider()
        st.markdown("""<div class="credito-autor">
        Creado y desarrollado por<br><b>Alejandro Salazar Crisóstomo</b><br>
        <span>Torre de Control Chile</span>
        </div>""",unsafe_allow_html=True)
        st.caption(f"Actualizado: {NOW_CHILE.strftime('%d/%m/%Y %H:%M')}")
    import carga_3d
    carga_3d.render()
    st.divider()
    st.caption("Dashboard Drivin · Carga 3D por camión (MC1 + WMS + Drivin)")
    st.stop()

# ── Alerta rechazo: pestaña independiente (tiene su propio selector de fecha) ──
# (14-12-2026) Reemplaza al Semáforo. Alerta pre-despacho que arma cada mañana
# el PC del reporte de rechazo (prediccion_rechazo.py: modelo con la POM de MC1
# y el historial de rechazo), leída del repo privado de respaldo.
if page=="🚦 Alerta rechazo":
    with st.sidebar:
        st.divider()
        st.markdown("""<div class="credito-autor">
        Creado y desarrollado por<br><b>Alejandro Salazar Crisóstomo</b><br>
        <span>Torre de Control Chile</span>
        </div>""",unsafe_allow_html=True)
        st.caption(f"Actualizado: {NOW_CHILE.strftime('%d/%m/%Y %H:%M')}")
    import alerta_tab
    alerta_tab.render()
    st.divider()
    st.caption("Dashboard Drivin · Alerta de rechazo antes de cargar (MC1 + modelo + Drivin)")
    st.stop()

# Load data
df_all=load_data(start_d.strftime("%Y-%m-%d"),end_d.strftime("%Y-%m-%d"))
# Resguardo: dejar solo las paradas cuyo planned_date cae en el día/rango elegido
# (las filas sin fecha legible se conservan para no perder datos)
if not df_all.empty and "planned_date" in df_all.columns:
    _fp=pd.to_datetime(df_all["planned_date"],errors="coerce").dt.date
    df_all=df_all[_fp.isna()|((_fp>=start_d)&(_fp<=end_d))]
if df_all.empty:
    st.warning("⚠️ Sin datos. Verifica API Key en Settings → Secrets."); st.stop()

# Centro de venta filter (global)
with st.sidebar:
    centros=["Todos"]+sorted(df_all["schema_name"].dropna().unique().tolist())
    f_centro=st.selectbox("🏭 Centro de venta",centros)

df=df_all.copy()
if f_centro!="Todos": df=df[df["schema_name"]==f_centro]

# Page-specific filters
with st.sidebar:
    if page=="🚗 Monitoreo Flota":
        ops=["Todos"]+sorted(df["employer_name"].replace("-",pd.NA).dropna().unique().tolist())
        f_op=st.selectbox("🚚 Operador",ops)
        f_estado=st.selectbox("📍 Estado",["Todos","En ruta","Finalizada","Sin iniciar"])
    elif page=="📦 Status Entregas":
        salas_list=["— Todas —"]+sorted(df["address_code"].dropna().unique().tolist())
        f_sala=st.selectbox("🏪 Sala (muestra camión completo)",salas_list)
        vehs=["Todos"]+sorted(df["vehicle_code"].dropna().unique().tolist())
        f_veh=st.selectbox("🚛 Vehículo",vehs)
        ops2=["Todos"]+sorted(df["employer_name"].replace("-",pd.NA).dropna().unique().tolist())
        f_op2=st.selectbox("🚚 Operador",ops2)
        motivos_l=["Todos"]+sorted(df["reason"].replace("-",pd.NA).dropna().unique().tolist())
        f_motivo=st.selectbox("📋 Motivo",motivos_l)
        sups=["Todos"]+sorted(df["address_postal_code"].replace("-",pd.NA).dropna().unique().tolist())
        f_sup=st.selectbox("👤 Supervisor",sups)
    elif page=="💰 CxS por Camión":
        ops3=["Todos"]+sorted(df["employer_name"].replace("-",pd.NA).dropna().unique().tolist())
        f_op3=st.selectbox("🚚 Operador",ops3)
        f_vuelta=st.selectbox("🔄 Vuelta",["Todas","Primera vuelta","Segunda vuelta"])
    elif page=="📊 Rendimiento Operador":
        ops4=["Todos"]+sorted(df["employer_name"].replace("-",pd.NA).dropna().unique().tolist())
        f_op4=st.selectbox("🚚 Operador",ops4)

    st.divider()
    st.markdown("""<div class="credito-autor">
    Creado y desarrollado por<br><b>Alejandro Salazar Crisóstomo</b><br>
    <span>Torre de Control Chile</span>
    </div>""",unsafe_allow_html=True)
    st.markdown("""<style>
    section[data-testid="stSidebar"] [data-testid="stImage"]{background:transparent!important;border:none!important;box-shadow:none!important;overflow:visible!important}
    section[data-testid="stSidebar"] [data-testid="stImage"] img{border-radius:0!important;background:transparent!important;box-shadow:none!important}
    section[data-testid="stSidebar"] [data-testid="stImage"] button{display:none!important}
    section[data-testid="stSidebar"] [data-testid="stImage"] > div{background:transparent!important;border:none!important;box-shadow:none!important}
    section[data-testid="stSidebar"] [data-testid="stImage"] > div > div{background:transparent!important}
    </style>""",unsafe_allow_html=True)
    st.image(".streamlit/osito.png", use_container_width=True)
    st.caption(f"Actualizado: {NOW_CHILE.strftime('%d/%m/%Y %H:%M')}")

# ── KPI Calculations ────────────────────────────────────────
total_ent=len(df)
realizadas=((df["status"]=="approved")|(df["status"]=="partial")).sum()
otd=round(realizadas/total_ent*100,1) if total_ent else 0
otif_si=(df["otif"]=="Si").sum()
otif_pct=round(otif_si/total_ent*100,1) if total_ent else 0
rechazos=(df["status"]=="rejected").sum()
parciales=(df["status"]=="partial").sum()
total_bultos=int(df["units_1"].sum())
total_venta=int(df["units_2"].sum())
vehiculos_u=df.drop_duplicates("vehicle_code")
sin_iniciar=((vehiculos_u["route_is_started"]==False)&(vehiculos_u["route_is_finished"]==False)).sum()
started=df.dropna(subset=["route_started_at"]).drop_duplicates("vehicle_code")
if not started.empty:
    def _tcm(s):
        try:
            dt=pd.to_datetime(s);
            if dt.tzinfo is None: dt=dt.tz_localize("UTC")
            c=dt.astimezone(TZ_CHILE); return c.hour*60+c.minute
        except: return None
    mins=started["route_started_at"].apply(_tcm).dropna()
    hr_prom=f"{int(mins.mean())//60:02d}:{int(mins.mean())%60:02d}" if not mins.empty else "-"
else: hr_prom="-"

# ════════════════════════════════════════════════════════════
# PAGE: INICIO
# ════════════════════════════════════════════════════════════
if page=="🏠 Inicio":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">🏠 Dashboard Operacional — {start_d.strftime("%d/%m/%Y")}</h2>',unsafe_allow_html=True)
    estado_dato.panel(df,"Bultos y venta transportada")
    k1,k2,k3,k4=st.columns(4)
    k1.metric("📦 Entregas",f"{total_ent:,}")
    k2.metric("🚚 OTD",f"{otd}%")
    k3.metric("✅ OTIF",f"{otif_pct}%")
    k4.metric("🕐 Hr Prom. Inicio",hr_prom)
    k5,k6,k7,k8=st.columns(4)
    k5.metric("❌ Rechazos",rechazos)
    k6.metric("⚠️ Parciales",parciales)
    k7.metric("📦 Bultos",f"{total_bultos:,}")
    k8.metric("💰 Venta transportada",f"${total_venta:,}",help="Lo que sale del CV (incluye rechazos posteriores). Distribuido si el CV pasó por el botón 3; si no, validado.")

    st.divider()
    st.markdown(f'<div class="section-title">🔔 Alertas del Día</div>',unsafe_allow_html=True)

    # Alerta: rutas sin iniciar pasadas las 7AM
    if es_futuro:
        # Plan de un día que aún no llega: que no esté iniciado es lo normal, no una alerta
        st.markdown(f'<div class="alerta-blue">🗓️ Plan programado para el {start_d.strftime("%d/%m/%Y")}: {len(vehiculos_u)} vehículos, aún sin salir a ruta</div>',unsafe_allow_html=True)
    elif NOW_CHILE.hour>=ALERTA_HR_INICIO and sin_iniciar>0:
        st.markdown(f'<div class="alerta-box">🔴 {sin_iniciar} ruta(s) sin iniciar (ya pasaron las {ALERTA_HR_INICIO}:00 AM) de {len(vehiculos_u)} vehículos</div>',unsafe_allow_html=True)
    elif sin_iniciar>0:
        st.markdown(f'<div class="alerta-yellow">⚠️ {sin_iniciar} ruta(s) sin iniciar de {len(vehiculos_u)} vehículos</div>',unsafe_allow_html=True)

    # Alerta: camiones con más de 90 min en sala
    # (en la primera sala cuenta desde las 08:00, ver espera_apertura.py)
    en_sala_larga=df[(df["tst_imputable"].notna())&(df["tst_imputable"]>ALERTA_MIN_SALA)&(~df["status"].isin(["approved","rejected","partial"]))].drop_duplicates(["vehicle_code","address_code"])
    if not en_sala_larga.empty:
        st.markdown(f'<div class="alerta-box">⏱️ {len(en_sala_larga)} camión(es) con más de {ALERTA_MIN_SALA} min en sala:</div>',unsafe_allow_html=True)
        for _,r in en_sala_larga.iterrows():
            st.markdown(f"&nbsp;&nbsp;&nbsp;🚛 **{r['vehicle_code']}** → Sala {r['address_code']} ({r['address_name'][:25]}) — **{int(r['tst_imputable'])} min**")

    # Alerta: salas con rechazos
    rech_df=df[df["status"]=="rejected"]
    if not rech_df.empty:
        st.markdown(f'<div class="alerta-yellow">❌ {len(rech_df)} rechazo(s) del día:</div>',unsafe_allow_html=True)
        for _,r in rech_df.iterrows():
            st.markdown(f"&nbsp;&nbsp;&nbsp;Sala {r['address_code']} ({r['address_name'][:25]}) — Motivo: {r['reason']}")

    # Alerta: segunda vuelta con Max Cube < 50%
    fletes,caps=load_vehicle_info()
    df_2da=df[df["trip_number"]==2].copy()
    if not df_2da.empty:
        v2=df_2da.groupby("vehicle_code").agg(bultos=("units_1","sum")).reset_index()
        v2["cap"]=v2["vehicle_code"].map(caps).fillna(0)
        v2["mc"]=v2.apply(lambda r:round(r["bultos"]/r["cap"]*100) if r["cap"]>0 else 0,axis=1)
        low_mc=v2[v2["mc"]<50]
        if not low_mc.empty:
            st.markdown(f'<div class="alerta-yellow">📦 {len(low_mc)} segunda(s) vuelta con Max Cube &lt; 50%:</div>',unsafe_allow_html=True)
            for _,r in low_mc.iterrows():
                st.markdown(f"&nbsp;&nbsp;&nbsp;🚛 **{r['vehicle_code']}** — {r['bultos']} bultos / {int(r['cap'])} cap. = **{r['mc']}%**")

    if sin_iniciar==0 and en_sala_larga.empty and rech_df.empty:
        st.success("✅ Sin alertas por el momento")

# ════════════════════════════════════════════════════════════
# PAGE: MONITOREO FLOTA
# ════════════════════════════════════════════════════════════
elif page=="🚗 Monitoreo Flota":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">🚗 Monitoreo de Flota</h2>',unsafe_allow_html=True)
    ub=ubicacion_vehiculos(df)
    # Calcular cantidad de salas por vehículo
    salas_por_veh=df.groupby("vehicle_code")["address_code"].nunique().to_dict()
    dv=df.drop_duplicates("vehicle_code").copy()
    dv["estado"]=dv.apply(lambda r:"Finalizada" if r["route_is_finished"] else("En ruta" if r["route_is_started"] else "Sin iniciar"),axis=1)
    dv["ubicacion"]=dv["vehicle_code"].map(ub).fillna("-")
    dv["cant_salas"]=dv["vehicle_code"].map(salas_por_veh).fillna(0).astype(int)
    dv["hr_inicio"]=dv["route_started_at"].apply(parse_hour_chile)
    dv["hr_fin"]=dv["route_finished_at"].apply(parse_hour_chile)
    # Filters
    if f_op!="Todos": dv=dv[dv["employer_name"]==f_op]
    if f_estado!="Todos": dv=dv[dv["estado"]==f_estado]
    # KPIs
    c1,c2,c3,c4=st.columns(4)
    c1.metric("🚛 Vehículos",len(dv))
    c2.metric("✅ Finalizadas",(dv["estado"]=="Finalizada").sum())
    c3.metric("🔵 En ruta",(dv["estado"]=="En ruta").sum())
    c4.metric("🔴 Sin iniciar",(dv["estado"]=="Sin iniciar").sum())
    ds=dv[["vehicle_code","driver_name","employer_name","schema_name","estado","ubicacion","cant_salas","hr_inicio","hr_fin"]].copy()
    ds.columns=["Vehículo","Conductor","Operador","Centro","Estado","Ubicación Actual","Salas","Inicio","Fin"]
    st.dataframe(ds.sort_values("Estado").style.map(color_estado,subset=["Estado"]).map(color_ubicacion,subset=["Ubicación Actual"]),use_container_width=True,hide_index=True,height=600)

# ════════════════════════════════════════════════════════════
# PAGE: STATUS ENTREGAS
# ════════════════════════════════════════════════════════════
elif page=="📦 Status Entregas":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">📦 Status de Entregas</h2>',unsafe_allow_html=True)
    df_e=df.copy()
    # Smart sala filter: show sala + all salas from same vehicle
    if f_sala!="— Todas —":
        vehs_sala=df_e[df_e["address_code"]==f_sala]["vehicle_code"].unique()
        df_e=df_e[df_e["vehicle_code"].isin(vehs_sala)]
        st.info(f"Mostrando sala {f_sala} + todas las salas de su(s) camión(es): {', '.join(vehs_sala)}")
    if f_veh!="Todos": df_e=df_e[df_e["vehicle_code"]==f_veh]
    if f_op2!="Todos": df_e=df_e[df_e["employer_name"]==f_op2]
    if f_motivo!="Todos": df_e=df_e[df_e["reason"]==f_motivo]
    if f_sup!="Todos": df_e=df_e[df_e["address_postal_code"]==f_sup]
    df_e["ubicacion"]=ubicacion_por_sala(df_e)
    estado_dato.panel(df_e,"Bultos y venta transportada")
    # KPIs
    c1,c2,c3,c4=st.columns(4)
    c1.metric("📦 Entregas",len(df_e))
    otd_e=round(((df_e["status"]=="approved")|(df_e["status"]=="partial")).sum()/len(df_e)*100,1) if len(df_e) else 0
    c2.metric("🚚 OTD",f"{otd_e}%")
    c3.metric("📦 Bultos",f"{int(df_e['units_1'].sum()):,}")
    c4.metric("💰 Venta transportada",f"${int(df_e['units_2'].sum()):,}")
    ds=df_e[["address_code","address_name","schema_name","vehicle_code","driver_name","employer_name","address_postal_code","ubicacion","tipo_viaje","units_1","units_2","dato_dist","status_display","reason","otif","near_pod","tst_imputable","espera_total_sala","espera_pre_apertura","visitas_gps"]].copy()
    ds["dato_dist"]=ds["dato_dist"].map(lambda x:"Distribuido" if x else "Validado")
    ds.columns=["Código","Sala","CV","Vehículo","Conductor","Operador","Supervisor","Ubicación","Viaje","Bultos","Venta Transportada","Dato","Status","Motivo","OTIF","Near POD","Espera Última","Espera Total","Antes 08:00","Pasadas"]
    for c in ["Espera Última","Espera Total"]: ds[c]=ds[c].apply(lambda x:int(x) if pd.notna(x) and str(x) not in("-","") else "-")
    ds["Antes 08:00"]=ds["Antes 08:00"].apply(lambda x:int(x) if pd.notna(x) and x>0 else "-")   # solo primera sala
    ds["Pasadas"]=ds["Pasadas"].apply(lambda x:int(x) if pd.notna(x) and str(x) not in("-","") else 1)
    ds["Venta Transportada"]=ds["Venta Transportada"].apply(lambda x:f"${x:,}" if x>0 else "-")
    ds=ds.fillna("-")
    st.dataframe(ds.style.map(color_status,subset=["Status"]).map(color_ubicacion,subset=["Ubicación"]).map(color_vuelta,subset=["Viaje"]).map(estado_dato.color,subset=["Dato"]),use_container_width=True,hide_index=True,height=600)
    # Motivos chart
    rd=df_e[df_e["reason"]!="-"]["reason"].value_counts().reset_index(); rd.columns=["Motivo","Cantidad"]
    if not rd.empty:
        st.markdown('<div class="section-title">📊 Distribución de motivos</div>',unsafe_allow_html=True)
        rd["Porcentaje"]=round(rd["Cantidad"]/rd["Cantidad"].sum()*100,1)
        rd["Label"]=rd.apply(lambda r:f"{r['Cantidad']} ({r['Porcentaje']}%)",axis=1)
        fig=px.bar(rd,x="Cantidad",y="Motivo",orientation="h",text="Label",
            color="Motivo",color_discrete_sequence=[BIMBO_BLUE,BIMBO_CELESTE,"#0ea5e9","#7dd3fc","#0369a1","#bae6fd","#1e40af","#60a5fa"])
        fig.update_layout(template="plotly_white",paper_bgcolor="rgba(0,0,0,0)",plot_bgcolor="rgba(255,255,255,1)",
            font=dict(color="#1a1a2e",size=12),height=max(200,len(rd)*50+80),margin=dict(l=10,r=80,t=10,b=10),
            showlegend=False,yaxis=dict(autorange="reversed"))
        fig.update_traces(textposition="outside")
        st.plotly_chart(fig,use_container_width=True)

# ════════════════════════════════════════════════════════════
# PAGE: RANKING SALAS
# ════════════════════════════════════════════════════════════
elif page=="🏆 Ranking Salas":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">🏆 Ranking Salas — Tiempo de Espera GPS</h2>',unsafe_allow_html=True)
    st.caption("Detalle por sala y fecha · Ordenado de mayor a menor espera · En la primera sala del camión la espera cuenta desde las 08:00 (apertura de recepción)")
    dt=df[df["espera_total_sala"].notna()&(df["espera_total_sala"]>0)].copy()
    if dt.empty: st.info("Sin datos de espera GPS.")
    else:
        # Una fila por sala + fecha + CV
        dd=dt.drop_duplicates(["address_code","planned_date","schema_name"])[["address_code","address_name","schema_name","planned_date","espera_max_sala","espera_total_sala","visitas_gps","pre_apertura_sala"]].copy()
        dd["espera_total_sala"]=dd["espera_total_sala"].astype(int)
        dd["espera_max_sala"]=dd["espera_max_sala"].astype(int)
        dd["visitas_gps"]=dd["visitas_gps"].astype(int)
        dd=dd.sort_values("espera_total_sala",ascending=False)
        # Gráfico top 15
        top15=dd.head(15).copy()
        top15["label"]=top15["address_name"]+" ("+top15["planned_date"]+")"
        fig=px.bar(top15,x="espera_total_sala",y="label",orientation="h",text="espera_total_sala",color="espera_total_sala",color_continuous_scale=[[0,BIMBO_CELESTE],[.5,BIMBO_BLUE],[1,BIMBO_RED]],labels={"espera_total_sala":"Espera Total (min)","label":"Sala"},hover_data={"schema_name":True})
        fig.update_layout(**PLOTLY_BASE,height=480,showlegend=False,yaxis=dict(autorange="reversed")); fig.update_traces(textposition="outside"); fig.update_coloraxes(showscale=False)
        st.plotly_chart(fig,use_container_width=True)
        # Tabla completa
        ss=dd[["address_code","address_name","schema_name","planned_date","espera_total_sala","espera_max_sala","visitas_gps","pre_apertura_sala"]].copy()
        ss["pre_apertura_sala"]=ss["pre_apertura_sala"].astype(int)
        ss.columns=["Código","Sala","CV","Fecha","Espera Total (min)","Espera Mayor (min)","Pasadas GPS","Antes 08:00 (min)"]
        st.dataframe(ss,use_container_width=True,hide_index=True,height=500)

# ════════════════════════════════════════════════════════════
# PAGE: TENDENCIAS
# ════════════════════════════════════════════════════════════
elif page=="📈 Tendencias":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">📈 Tendencias</h2>',unsafe_allow_html=True)
    estado_dato.panel(df,"Bultos y venta transportada")
    dt=df.copy(); dt["fecha"]=pd.to_datetime(dt["planned_date"])
    bd=dt.groupby("fecha")["units_1"].sum().reset_index(); bd.columns=["Fecha","Bultos"]
    od=dt.groupby("fecha").apply(lambda x:round((x["otif"]=="Si").sum()/len(x)*100,1) if len(x) else 0).reset_index(); od.columns=["Fecha","OTIF %"]
    td=dt.groupby("fecha").apply(lambda x:round(((x["status"]=="approved")|(x["status"]=="partial")).sum()/len(x)*100,1) if len(x) else 0).reset_index(); td.columns=["Fecha","OTD %"]
    fig=go.Figure(data=[
        go.Scatter(x=bd["Fecha"],y=bd["Bultos"],name="Bultos",mode="lines+markers",line=dict(color=BIMBO_CELESTE,width=3),marker=dict(size=8)),
        go.Scatter(x=td["Fecha"],y=td["OTD %"],name="OTD %",mode="lines+markers",line=dict(color=BIMBO_BLUE,width=3),marker=dict(size=8),yaxis="y2"),
        go.Scatter(x=od["Fecha"],y=od["OTIF %"],name="OTIF %",mode="lines+markers",line=dict(color=BIMBO_GREEN,width=3),marker=dict(size=8),yaxis="y2"),
    ])
    fig.update_layout(template="plotly_white",paper_bgcolor="rgba(0,0,0,0)",plot_bgcolor="rgba(255,255,255,1)",
        font=dict(color="#1a1a2e",size=12),height=400,margin=dict(l=60,r=60,t=30,b=40),
        xaxis=dict(dtick="D1",tickformat="%d/%m/%Y"),
        legend=dict(orientation="h",yanchor="bottom",y=1.02,xanchor="right",x=1))
    fig.update_layout(yaxis=dict(title=dict(text="Bultos",font=dict(color=BIMBO_CELESTE)),tickfont=dict(color=BIMBO_CELESTE),side="left"))
    fig.update_layout(yaxis2=dict(title=dict(text="OTD / OTIF %",font=dict(color=BIMBO_BLUE)),tickfont=dict(color=BIMBO_BLUE),side="right",overlaying="y",range=[0,100]))
    st.plotly_chart(fig,use_container_width=True)
    st.markdown('<div class="section-title">🏭 Entregas por Centro</div>',unsafe_allow_html=True)
    ec=df.groupby("schema_name").agg(ent=("order_code","count"),otd=("status",lambda x:round(((x=="approved")|(x=="partial")).sum()/len(x)*100,1)),otif=("otif",lambda x:round((x=="Si").sum()/len(x)*100,1)),bul=("units_1","sum"),ven=("units_2","sum"),dist=("dato_dist","mean")).reset_index().sort_values("ent",ascending=False)
    ec["bul"]=ec["bul"].astype(int); ec["ven"]=ec["ven"].apply(lambda x:f"${int(x):,}")
    ec["dist"]=ec["dist"].map(lambda f:estado_dato.etiqueta(f).replace("Programado","Validado"))
    ec.columns=["Centro","Entregas","OTD %","OTIF %","Bultos","Venta transportada","Dato"]
    st.dataframe(ec.style.map(estado_dato.color,subset=["Dato"]),use_container_width=True,hide_index=True)

# ════════════════════════════════════════════════════════════
# PAGE: CxS POR CAMIÓN
# ════════════════════════════════════════════════════════════
elif page=="💰 CxS por Camión":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">💰 Costo por Servir (CxS)</h2>',unsafe_allow_html=True)
    estado_dato.panel(df,"CxS")   # franja: qué CV ya tienen dato distribuido (botón 3)
    fletes,caps=load_vehicle_info()
    dc=df.copy(); dc["flete"]=dc["vehicle_code"].map(fletes).fillna(0).astype(int); dc["capacidad"]=dc["vehicle_code"].map(caps).fillna(0).astype(int)
    va=dc.groupby(["vehicle_code","trip_number"]).agg(conductor=("driver_name","first"),operador=("employer_name","first"),centro=("schema_name","first"),salas=("address_code","nunique"),bultos=("units_1","sum"),venta=("units_2","sum"),flete=("flete","max"),capacidad=("capacidad","max"),dist=("dato_dist","mean")).reset_index()
    va["tipo_viaje"]=va["trip_number"].apply(lambda x:"Primera vuelta" if x==1 else "Segunda vuelta")
    va["max_cube"]=va.apply(lambda r:round(r["bultos"]/r["capacidad"]*100) if r["capacidad"]>0 else 0,axis=1)
    va["cxs_pct"]=va.apply(lambda r:round(r["flete"]/r["venta"]*100,2) if r["venta"]>0 else 0,axis=1)
    # Filters
    if f_op3!="Todos": va=va[va["operador"]==f_op3]
    if f_vuelta!="Todas": va=va[va["tipo_viaje"]==f_vuelta]
    va=va.sort_values("cxs_pct",ascending=False)
    tf=int(va["flete"].sum()); tv=int(va["venta"].sum())
    cg=round(tf/tv*100,2) if tv else 0; amc=round(va["max_cube"].mean()) if not va.empty else 0
    c1,c2,c3,c4,c5,c6=st.columns(6)
    c1.metric("💰 CxS Global",f"{cg}%"); c2.metric("📦 Max Cube Prom.",f"{amc}%"); c3.metric("🚛 Camiones",va["vehicle_code"].nunique())
    c4.metric("🔄 Viajes",len(va)); c5.metric("⚠️ 2das Vueltas",int((va["trip_number"]==2).sum())); c6.metric("📦 Flete Total",f"${tf:,}")
    sf=(va["flete"]==0).sum()
    if sf>0: st.markdown(f'<div class="alerta-yellow">⚠️ {sf} viaje(s) sin flete configurado</div>',unsafe_allow_html=True)
    st.divider()
    vs=va[["vehicle_code","conductor","operador","centro","tipo_viaje","salas","bultos","max_cube","venta","flete","cxs_pct","dist"]].copy()
    vs["bultos"]=vs["bultos"].astype(int); vs["max_cube"]=vs["max_cube"].apply(lambda x:f"{x}%"); vs["venta"]=vs["venta"].apply(lambda x:f"${int(x):,}")
    vs["flete"]=vs["flete"].apply(lambda x:f"${int(x):,}" if x>0 else "Sin flete"); vs["cxs_pct"]=vs["cxs_pct"].apply(lambda x:f"{x}%")
    vs["dist"]=vs["dist"].map(lambda f:estado_dato.etiqueta(f).replace("Programado","Validado"))   # Distribuido / Mixto / Validado
    vs.columns=["Vehículo","Conductor","Operador","Centro","Vuelta","Salas","Bultos","Max Cube","Venta","Flete","CxS %","Dato"]
    st.dataframe(vs.style.map(color_vuelta,subset=["Vuelta"]).map(color_cxs,subset=["CxS %"]).map(color_maxcube,subset=["Max Cube"]).map(estado_dato.color,subset=["Dato"]),use_container_width=True,hide_index=True,height=600)
    st.divider()
    st.markdown('<div class="section-title">📊 Resumen del Día</div>',unsafe_allow_html=True)
    r1,r2,r3=st.columns(3); r1.metric("Venta Total",f"${tv:,}"); r2.metric("Flete Total",f"${tf:,}"); r3.metric("CxS Total",f"{cg}%")
    st.markdown('<div class="section-title">🏭 CxS por Operador</div>',unsafe_allow_html=True)
    oa=va.groupby("operador").agg(cam=("vehicle_code","nunique"),viajes=("vehicle_code","count"),venta=("venta","sum"),flete=("flete","sum")).reset_index()
    oa["cxs"]=oa.apply(lambda r:round(r["flete"]/r["venta"]*100,2) if r["venta"]>0 else 0,axis=1)
    oa["venta"]=oa["venta"].apply(lambda x:f"${int(x):,}"); oa["flete"]=oa["flete"].apply(lambda x:f"${int(x):,}"); oa["cxs"]=oa["cxs"].apply(lambda x:f"{x}%")
    oa.columns=["Operador","Camiones","Viajes","Venta","Flete","CxS %"]
    st.dataframe(oa,use_container_width=True,hide_index=True)

# ════════════════════════════════════════════════════════════
# PAGE: RENDIMIENTO OPERADOR
# ════════════════════════════════════════════════════════════
elif page=="📊 Rendimiento Operador":
    st.markdown(f'<h2 style="color:{BIMBO_BLUE}">📊 Rendimiento por Operador Logístico</h2>',unsafe_allow_html=True)
    estado_dato.panel(df,"CxS y bultos")
    fletes,caps=load_vehicle_info()
    dr=df.copy(); dr["flete"]=dr["vehicle_code"].map(fletes).fillna(0).astype(int); dr["capacidad"]=dr["vehicle_code"].map(caps).fillna(0).astype(int)
    if f_op4!="Todos": dr=dr[dr["employer_name"]==f_op4]
    ops=dr[dr["employer_name"]!="-"].groupby("employer_name")
    rows=[]
    for op,g in ops:
        n_cam=g["vehicle_code"].nunique(); n_ent=len(g); n_bul=int(g["units_1"].sum()); n_ven=int(g["units_2"].sum())
        n_rech=(g["status"]=="rejected").sum()
        otd_o=round(((g["status"]=="approved")|(g["status"]=="partial")).sum()/n_ent*100,1) if n_ent else 0
        otif_o=round((g["otif"]=="Si").sum()/n_ent*100,1) if n_ent else 0
        flete_t=int(g.drop_duplicates(["vehicle_code","trip_number"])["flete"].sum())
        cxs_o=round(flete_t/n_ven*100,2) if n_ven else 0
        vg=g.groupby(["vehicle_code","trip_number"]).agg(bul=("units_1","sum"),cap=("capacidad","max")).reset_index()
        vg["mc"]=vg.apply(lambda r:round(r["bul"]/r["cap"]*100) if r["cap"]>0 else 0,axis=1)
        mc_avg=round(vg["mc"].mean()) if not vg.empty else 0
        rows.append({"Operador":op,"Camiones":n_cam,"Entregas":n_ent,"OTD %":otd_o,"OTIF %":otif_o,"Rechazos":n_rech,"Bultos":n_bul,"Venta":n_ven,"Flete":flete_t,"CxS %":cxs_o,"Max Cube %":mc_avg})
    if rows:
        ro=pd.DataFrame(rows).sort_values("CxS %",ascending=False)
        # KPIs
        c1,c2,c3,c4=st.columns(4)
        c1.metric("🚚 Operadores",len(ro)); c2.metric("🚛 Camiones Total",int(ro["Camiones"].sum()))
        c3.metric("📦 Entregas Total",int(ro["Entregas"].sum())); c4.metric("❌ Rechazos Total",int(ro["Rechazos"].sum()))
        st.divider()
        # Format
        ro_d=ro.copy(); ro_d["Venta"]=ro_d["Venta"].apply(lambda x:f"${x:,}"); ro_d["Flete"]=ro_d["Flete"].apply(lambda x:f"${x:,}")
        ro_d["OTD %"]=ro_d["OTD %"].apply(lambda x:f"{x}%"); ro_d["OTIF %"]=ro_d["OTIF %"].apply(lambda x:f"{x}%")
        ro_d["CxS %"]=ro_d["CxS %"].apply(lambda x:f"{x}%"); ro_d["Max Cube %"]=ro_d["Max Cube %"].apply(lambda x:f"{x}%")
        st.dataframe(ro_d.style.map(color_cxs,subset=["CxS %"]).map(color_maxcube,subset=["Max Cube %"]),use_container_width=True,hide_index=True)
        # Charts
        st.markdown('<div class="section-title">📊 Comparativa OTD / OTIF</div>',unsafe_allow_html=True)
        fig=go.Figure(data=[
            go.Bar(name="OTD %",x=ro["Operador"],y=ro["OTD %"],marker_color=BIMBO_BLUE,text=ro["OTD %"],textposition="outside"),
            go.Bar(name="OTIF %",x=ro["Operador"],y=ro["OTIF %"],marker_color=BIMBO_CELESTE,text=ro["OTIF %"],textposition="outside"),
        ])
        fig.update_layout(**PLOTLY_BASE,height=350,barmode="group",legend=dict(orientation="h",yanchor="bottom",y=1.02))
        st.plotly_chart(fig,use_container_width=True)
    else: st.info("Sin datos de operadores.")

# ── Footer ──────────────────────────────────────────────────
st.divider()
st.caption(f"Dashboard Drivin · {start_d.strftime('%d/%m/%Y')} al {end_d.strftime('%d/%m/%Y')} · {total_ent} entregas")
st.caption("Creado y desarrollado por Alejandro Salazar Crisóstomo · Torre de Control Chile")
