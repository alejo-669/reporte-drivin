"""
Espera en la primera sala descontando la apertura de recepción
==============================================================
Regla (definida por Jano, 15/12/2026):
- Solo aplica a la PRIMERA sala de cada camión en el día (la de llegada GPS más temprana).
- Las salas abren a las 08:00. Si el camión llega antes, esos minutos NO son espera
  imputable a la cadena: la espera empieza a contar a las 08:00.
- El resto de las salas se mide igual que siempre (llegada → salida).

Los minutos previos a la apertura no se borran: quedan en la columna
`espera_pre_apertura` para ver llegadas anticipadas (accionable internamente:
hora de salida del CV o secuencia de la ruta).

La data cruda (SQLite, visitas en GitHub) NO se modifica: el ajuste se aplica al mostrar.
"""
from datetime import time
from zoneinfo import ZoneInfo

import pandas as pd

TZ_CHILE = ZoneInfo("America/Santiago")
HORA_APERTURA_SALA = time(8, 0)   # apertura de recepción en las salas


def _a_hora_chile(valor):
    """Convierte un timestamp de Drivin a hora de Chile.
    Mismo criterio que el resto de la app: si viene sin zona horaria, se asume UTC."""
    if valor is None or (not isinstance(valor, str) and pd.isna(valor)) or str(valor).strip() == "":
        return pd.NaT
    try:
        ts = pd.Timestamp(valor)
    except (ValueError, TypeError):
        return pd.NaT
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(TZ_CHILE)


def llegada_chile(df: pd.DataFrame) -> pd.Series:
    """Llegada GPS (tracked_arrival) en hora de Chile, una por fila."""
    if "tracked_arrival" not in df.columns:
        return pd.Series(pd.NaT, index=df.index)
    return df["tracked_arrival"].apply(_a_hora_chile)


def marcar_primera_sala(df: pd.DataFrame, llegada: pd.Series) -> pd.Series:
    """True en las filas de la primera sala del camión en el día
    (llegada GPS más temprana por vehicle_code + planned_date)."""
    if df.empty or llegada.isna().all():
        return pd.Series(False, index=df.index)
    claves = [df["vehicle_code"], df["planned_date"]]
    primera = llegada.groupby(claves).transform("min")
    return llegada.notna() & (llegada == primera)


def minutos_antes_apertura(llegada: pd.Series, es_primera: pd.Series) -> pd.Series:
    """Minutos entre la llegada y las 08:00 (0 si llegó después o no es primera sala).
    Sin tope: cada métrica lo descuenta con piso 0 (ver `descontar`)."""
    out = pd.Series(0.0, index=llegada.index)
    m = es_primera & llegada.notna()
    if not m.any():
        return out
    ll = llegada[m]
    apertura = ll.dt.normalize() + pd.Timedelta(hours=HORA_APERTURA_SALA.hour,
                                                  minutes=HORA_APERTURA_SALA.minute)
    out[m] = ((apertura - ll).dt.total_seconds() / 60).clip(lower=0)
    return out


def descontar(espera: pd.Series, antes_apertura: pd.Series) -> pd.Series:
    """Espera imputable = espera − minutos antes de apertura (nunca negativa).
    Mantiene vacío lo que venía vacío."""
    return (espera - antes_apertura).clip(lower=0).where(espera.notna())


def descuentos_por_visita(df: pd.DataFrame, antes_apertura: pd.Series) -> dict:
    """{(address_code, planned_date, tracked_arrival): minutos} de las primeras salas.
    Sirve para ajustar las pasadas guardadas en el histórico SQLite."""
    m = antes_apertura > 0
    if not m.any():
        return {}
    d = df.loc[m, ["address_code", "planned_date", "tracked_arrival"]].assign(minutos=antes_apertura[m])
    d = d.drop_duplicates(["address_code", "planned_date", "tracked_arrival"])
    return {(r.address_code, r.planned_date, r.tracked_arrival): r.minutos for r in d.itertuples()}


# Uso público (otras páginas: "hace X min", hora de inicio de ruta)
a_hora_chile = _a_hora_chile
