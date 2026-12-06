"""
Reporte de la instalación a Supabase.

Cada vez que se abre la app (desde ``launcher.py``) se agrega una fila a la
tabla ``reportes`` con la versión que corre, el estado del updater y el
último respaldo. Sirve para saber, sin preguntarle a la clienta, si las
actualizaciones le están llegando.

No se manda nada de la base (ventas, clientes, productos), ni rutas de la
PC (llevan el nombre de usuario de Windows), ni el token del updater: de
``updater_config.json`` solo se informa si existe.

La clave anon de la app solo puede **agregar** filas a esa tabla (política
de Supabase, ver ``docs/reportes.md``): no puede leer, modificar ni borrar.
Por eso el insert pide ``returning=minimal``; si pidiera la fila insertada,
Supabase lo rechazaría por falta de permiso de lectura.
"""

import json
import os
import platform
import sys

from postgrest.types import ReturnMethod

from app.supabase_backup import ESTADO_FILENAME, _get_supabase, supabase_configurado
from app.database import get_db_path

TABLA = "reportes"

# Mismos nombres que usan updater.py y launcher.py.
UPDATER_EXE = "updater.exe"
UPDATER_CONFIG = "updater_config.json"
UPDATE_STATUS = "update_status.json"
UPDATE_RESULTADO = "update_resultado.json"
VERSION_FILENAME = "version.json"


def _es_compilada() -> bool:
    return bool(getattr(sys, "frozen", False))


def carpeta_instalacion() -> str:
    """Carpeta del ejecutable (compilada) o raíz del repo (desarrollo).

    Ahí viven ``version.json``, ``updater.exe`` y los archivos de estado
    del updater.
    """
    if _es_compilada():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _leer_json(ruta):
    """Devuelve el contenido de un JSON, o None si no existe o está roto."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _version_de(ruta):
    datos = _leer_json(ruta)
    if isinstance(datos, dict) and isinstance(datos.get("version"), str):
        return datos["version"]
    return None


def version_de_la_app():
    """Versión con la que se compiló el ejecutable que está corriendo.

    En la app compilada sale del ``version.json`` embebido en el exe (no del
    que está junto a él, que lo escribe el updater y puede no coincidir si
    una actualización falló a mitad de camino).
    """
    if _es_compilada():
        return _version_de(os.path.join(getattr(sys, "_MEIPASS", ""), VERSION_FILENAME))
    return _version_de(os.path.join(carpeta_instalacion(), VERSION_FILENAME))


def armar_reporte() -> dict:
    """Junta los datos del reporte. Nunca levanta excepciones."""
    carpeta = carpeta_instalacion()

    estado_respaldo = _leer_json(os.path.join(os.path.dirname(get_db_path()), ESTADO_FILENAME))
    ultimo_respaldo = estado_respaldo.get("ultimo_backup") if isinstance(estado_respaldo, dict) else None

    return {
        "origen": "clienta" if _es_compilada() else "desarrollo",
        "version_app": version_de_la_app(),
        "version_instalada": _version_de(os.path.join(carpeta, VERSION_FILENAME)),
        "sistema": platform.platform(),
        "tiene_updater": os.path.exists(os.path.join(carpeta, UPDATER_EXE)),
        "tiene_config_updater": os.path.exists(os.path.join(carpeta, UPDATER_CONFIG)),
        "update_status": _leer_json(os.path.join(carpeta, UPDATE_STATUS)),
        "update_resultado": _leer_json(os.path.join(carpeta, UPDATE_RESULTADO)),
        "ultimo_respaldo": ultimo_respaldo,
    }


def enviar_reporte() -> dict:
    """Agrega el reporte a la tabla de Supabase.

    Returns
    -------
    dict
        ``{"ok": True}`` o ``{"ok": False, "error": ...}``. Nunca levanta
        excepciones: un reporte que no llega no debe trabar la app.
    """
    if not supabase_configurado():
        return {"ok": False, "error": "Supabase no está configurado"}
    try:
        _get_supabase().table(TABLA).insert(
            armar_reporte(), returning=ReturnMethod.minimal
        ).execute()
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
