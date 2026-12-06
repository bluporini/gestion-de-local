import json
import os
import subprocess
import sys

from flask import Blueprint, jsonify

update_bp = Blueprint("update", __name__, url_prefix="/api/update")

STATUS_FILENAME = "update_status.json"
UPDATER_EXE = "updater.exe"

# Tope para el chequeo manual: sin internet, urllib puede tardar bastante.
TIMEOUT_CHEQUEO_SEGUNDOS = 60


def _carpeta_app():
    """
    Carpeta donde viven updater.exe y update_status.json.
    Empaquetado: junto al ejecutable. En desarrollo: raíz del repo,
    para poder probar el banner con un archivo armado a mano.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.join(os.path.dirname(__file__), "..", "..", "..")


def _status_path():
    return os.path.join(_carpeta_app(), STATUS_FILENAME)


def _updater_path():
    return os.path.join(_carpeta_app(), UPDATER_EXE)


def _puede_actualizar():
    """Solo la app compilada con su updater.exe al lado puede actualizarse."""
    return bool(getattr(sys, "frozen", False)) and os.path.exists(_updater_path())


def _leer_status():
    try:
        with open(_status_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _sin_ventana():
    """Flags para que updater.exe no abra una consola en Windows."""
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


@update_bp.get("/status")
def status():
    """Devuelve el estado de actualización, o update_available=False si no hay info."""
    data = _leer_status()
    if data is None:
        return jsonify({"update_available": False})
    return jsonify(data)


@update_bp.get("/version")
def version():
    """Versión que está corriendo y si se puede actualizar desde la app."""
    from app.reportes import version_de_la_app
    return jsonify({
        "version": version_de_la_app(),
        "puede_actualizar": _puede_actualizar(),
    })


@update_bp.post("/buscar")
def buscar():
    """Corre ``updater.exe --check`` y devuelve el resultado.

    Es el mismo chequeo que se hace solo al abrir la app, pero a pedido y
    esperando la respuesta (con tope de tiempo).
    """
    if not _puede_actualizar():
        return jsonify({"error": "Las actualizaciones solo funcionan en la app instalada."}), 400

    try:
        subprocess.run(
            [_updater_path(), "--check"],
            cwd=_carpeta_app(),
            capture_output=True,
            timeout=TIMEOUT_CHEQUEO_SEGUNDOS,
            creationflags=_sin_ventana(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return jsonify({"error": "El chequeo tardó demasiado. Revisá la conexión a internet."}), 504
    except OSError as e:
        return jsonify({"error": f"No se pudo ejecutar el actualizador: {e}"}), 500

    data = _leer_status()
    if data is None:
        return jsonify({"error": "El actualizador no dejó resultado."}), 500
    if data.get("error"):
        return jsonify({**data, "error": f"No se pudo buscar actualizaciones: {data['error']}"}), 502
    return jsonify(data)


@update_bp.post("/aplicar")
def aplicar():
    """Lanza ``updater.exe`` para que instale la versión nueva.

    El updater cierra la app (a la fuerza), reemplaza el exe y la vuelve a
    abrir. Como ese cierre se saltea el respaldo de "Cerrar aplicación",
    antes se sube uno si la base cambió. Solo se permite si el último
    chequeo encontró una versión nueva.
    """
    if not _puede_actualizar():
        return jsonify({"error": "Las actualizaciones solo funcionan en la app instalada."}), 400

    data = _leer_status()
    if not data or not data.get("update_available"):
        return jsonify({"error": "No hay una actualización pendiente. Buscá actualizaciones primero."}), 400

    from app.supabase_backup import hacer_backup_si_hay_cambios
    try:
        respaldo = hacer_backup_si_hay_cambios()
    except Exception as e:  # noqa: BLE001
        respaldo = {"ok": False, "error": str(e)}
    if respaldo and not respaldo.get("ok"):
        return jsonify({
            "error": f"No se pudo guardar el respaldo antes de actualizar: {respaldo.get('error')}. "
                     "No se actualizó; probá de nuevo con internet."
        }), 502

    # Igual que launcher.apply_pending_update: si la actualización falla,
    # el próximo arranque es normal (no queda en loop).
    try:
        os.remove(_status_path())
    except OSError:
        pass

    try:
        subprocess.Popen(
            [_updater_path()],
            cwd=_carpeta_app(),
            creationflags=(
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                if os.name == "nt" else 0
            ),
        )
    except OSError as e:
        return jsonify({"error": f"No se pudo lanzar el actualizador: {e}"}), 500

    return jsonify({"ok": True, "version": data.get("latest_version")})
