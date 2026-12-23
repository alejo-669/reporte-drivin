"""
Espera en sala contada desde la apertura de recepción
=====================================================
Regla (definida por Jano, 23/12/2026; antes solo valía para la primera sala del camión):
- Las salas abren a las 08:00. Si el camión llega antes, esos minutos NO son espera
  imputable a la cadena: la espera empieza a contar a las 08:00, en TODAS las salas.
- Si llega después de las 08:00 se mide igual que siempre (llegada → salida).
Misma regla que alerta_teams.py.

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


def minutos_antes_apertura(llegada: pd.Series) -> pd.Series:
    """Minutos entre la llegada y las 08:00 (0 si llegó después o no hay llegada).
    Sin tope: cada métrica lo descuenta con piso 0 (ver `descontar`)."""
    return llegada.apply(antes_apertura).astype(float)


def antes_apertura(ts) -> float:
    """Minutos entre una llegada (en hora de Chile) y las 08:00 de ese día."""
    if pd.isna(ts):
        return 0.0
    apertura = ts.replace(hour=HORA_APERTURA_SALA.hour, minute=HORA_APERTURA_SALA.minute,
                          second=0, microsecond=0, nanosecond=0)
    return max((apertura - ts).total_seconds() / 60, 0.0)


def descontar(espera: pd.Series, antes_apertura: pd.Series) -> pd.Series:
    """Espera imputable = espera − minutos antes de apertura (nunca negativa).
    Mantiene vacío lo que venía vacío."""
    return (espera - antes_apertura).clip(lower=0).where(espera.notna())


# Uso público (otras páginas: "hace X min", hora de inicio de ruta)
a_hora_chile = _a_hora_chile
