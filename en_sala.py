"""
en_sala.py — ¿El camión sigue en la sala?
=========================================
Drivin siempre llena tracked_leave, aunque el camión siga en la sala: no es la salida
real, es la última vez que el GPS lo vio ahí (comprobado el 22/12/2026 con RHVT-86).
Por eso "sigue en sala" = esa última señal es reciente. Misma regla que alerta_teams.py,
con 10 minutos más de margen porque la app guarda los datos hasta 10 minutos.
"""
import pandas as pd

from espera_apertura import a_hora_chile

SENAL_MAX_MIN = 30        # sin señal en la sala por más de esto = ya se fue
SENAL_CERRADA_MIN = 20    # lo mismo, si el conductor ya cerró la entrega
CERRADOS = ("approved", "rejected", "partial")


def sala_actual(g: pd.DataFrame, ahora):
    """Índice de la fila donde está el camión ahora, o None si va en ruta.
    g: filas de UN camión. Si hay más de una posible, gana la llegada más reciente."""
    mejor, mejor_llegada = None, None
    for idx, r in g.iterrows():
        llegada = a_hora_chile(r["tracked_arrival"])
        if pd.isna(llegada):
            continue
        senal = a_hora_chile(r["tracked_leave"])
        limite = SENAL_CERRADA_MIN if r["status"] in CERRADOS else SENAL_MAX_MIN
        if pd.notna(senal) and (ahora - senal).total_seconds() / 60 > limite:
            continue
        if mejor is None or llegada > mejor_llegada:
            mejor, mejor_llegada = idx, llegada
    return mejor
