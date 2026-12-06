"""
Punto de entrada alternativo a wsgi.py: en vez de una ventana de consola,
muestra una ventanita simple con botones para abrir la app, cerrarla,
y ver info del autor. El servidor Flask corre en un hilo de fondo.

Para compilarlo con PyInstaller (en vez de backend/wsgi.py):
    pyinstaller --onedir --windowed --name GestionDeLocal --paths backend --add-data "frontend:frontend" launcher.py
    # En Windows, --add-data usa ; en vez de ':' -> "frontend;frontend"
    # Comando completo en .github/workflows/build-windows.yml.

--windowed oculta la consola negra (ya no hace falta, porque ahora
la interfaz es esta ventana).
"""

import os
import sys
import json
import threading
import time
import subprocess
import webbrowser
import tkinter as tk
from tkinter import font as tkfont, messagebox

from dotenv import load_dotenv

# --- Mismo manejo de .env que wsgi.py ---
if getattr(sys, "frozen", False):
    env_path = os.path.join(os.path.dirname(sys.executable), ".env")
else:
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")

load_dotenv(env_path)

if not getattr(sys, "frozen", False):
    # En desarrollo (corriendo `python launcher.py` sin compilar), el
    # paquete `app` vive en backend/app, así que lo agregamos a sys.path.
    # En el ejecutable ya compilado esto NO hace falta ni corresponde:
    # el paquete `app` queda embebido en la raíz del bundle directamente
    # (ver --paths backend en el comando de PyInstaller), por eso el
    # import de abajo funciona igual en ambos casos sin tocar sys.path.
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))
from app.main import create_app  # noqa: E402
from app.supabase_backup import hacer_backup_si_hay_cambios  # noqa: E402
from app.reportes import enviar_reporte  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", 5000))
URL = f"http://{HOST}:{PORT}/"
IS_FROZEN = getattr(sys, "frozen", False)
# La pone el CI al probar el exe recién compilado: sin esto, esa prueba
# subiría su base vacía a los respaldos de la clienta y mandaría un
# reporte como si fuera ella.
MODO_PRUEBA = os.environ.get("APP_MODO_PRUEBA") == "1"
UPDATE_STATUS_FILENAME = "update_status.json"

AUTOR_NOMBRE = "BriProducciones"
AUTOR_MENSAJE = (
    "Gestión de Local: stock, ventas, cambios y caja para comercios.\n\n"
    "Desarrollada por BriProducciones."
)


# Se marca cuando create_app() terminó (y con eso init_db()). El respaldo
# del arranque lo espera: si corría en paralelo con la creación de una
# base nueva, subía una foto a medio crear (pasó en las pruebas de CI,
# que arrancan sin base: respaldos con solo la tabla tipos_prenda).
_base_lista = threading.Event()

# Tope para esperar a init_db() antes del respaldo del arranque.
ESPERA_BASE_SEGUNDOS = 120


def run_server():
    """Levanta Flask en un hilo aparte. debug siempre en False acá:
    esta ventana reemplaza a la consola, no tiene sentido el reloader."""
    app = create_app()
    _base_lista.set()
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)


# Evita que el respaldo del arranque y el del cierre corran a la vez.
_backup_lock = threading.Lock()


def subir_respaldo():
    """Sube un respaldo a Supabase si la base cambió desde el último y
    devuelve el resultado ({"ok": ..., "error": ...}). Solo empaquetado:
    en desarrollo no queremos subir la base de prueba al bucket real.
    Nunca levanta excepciones (no debe trabar la app)."""
    if not IS_FROZEN or MODO_PRUEBA:
        return {"ok": True}

    if not _base_lista.wait(timeout=ESPERA_BASE_SEGUNDOS):
        return {"ok": False, "error": "la base no terminó de inicializarse"}

    with _backup_lock:
        try:
            return hacer_backup_si_hay_cambios() or {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}


def respaldo_automatico():
    """Respaldo del arranque y del cierre: si falla solo avisa por consola."""
    resultado = subir_respaldo()
    if not resultado.get("ok"):
        print(f"[WARN] No se pudo hacer el respaldo automático: {resultado.get('error')}")


# Cuánto esperar, como máximo, a que el chequeo del updater de este
# arranque escriba update_status.json antes de mandar el reporte.
ESPERA_CHEQUEO_SEGUNDOS = 90


def reporte_automatico(inicio):
    """Manda el reporte de la instalación a Supabase (ver app/reportes.py).

    Espera a que el `updater.exe --check` lanzado en este arranque deje su
    resultado, así el reporte muestra el chequeo de hoy y no el anterior.
    Si el updater no existe o tarda demasiado, manda igual lo que haya.
    En desarrollo también se manda, marcado como "desarrollo". Nunca
    levanta excepciones.
    """
    if MODO_PRUEBA:
        return
    try:
        exe_dir = os.path.dirname(sys.executable)
        updater_path = os.path.join(exe_dir, "updater.exe")
        status_path = os.path.join(exe_dir, UPDATE_STATUS_FILENAME)
        if IS_FROZEN and os.path.exists(updater_path):
            limite = inicio + ESPERA_CHEQUEO_SEGUNDOS
            while time.time() < limite:
                try:
                    if os.path.getmtime(status_path) >= inicio:
                        break
                except OSError:
                    pass
                time.sleep(2)

        resultado = enviar_reporte()
        if not resultado.get("ok"):
            print(f"[WARN] No se pudo mandar el reporte: {resultado.get('error')}")
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] No se pudo mandar el reporte: {e}")


def _rutas_updater():
    """(carpeta del exe, updater.exe, update_status.json)."""
    exe_dir = os.path.dirname(sys.executable)
    return (
        exe_dir,
        os.path.join(exe_dir, "updater.exe"),
        os.path.join(exe_dir, UPDATE_STATUS_FILENAME),
    )


def puede_actualizar():
    """Solo la app compilada con su updater.exe al lado puede actualizarse."""
    return IS_FROZEN and os.path.exists(_rutas_updater()[1])


def _leer_status():
    try:
        with open(_rutas_updater()[2], "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def lanzar_updater():
    """Borra update_status.json y lanza updater.exe (sin --check), que
    cierra la app, la reemplaza y la vuelve a abrir.

    El status se borra ANTES de lanzar el updater: si la actualización
    falla, el próximo arranque es normal (no queda en loop) y el --check
    en segundo plano vuelve a avisar. Devuelve True si se pudo lanzar.
    """
    exe_dir, updater_path, status_path = _rutas_updater()
    try:
        if os.path.exists(status_path):
            os.remove(status_path)
        subprocess.Popen(
            [updater_path],
            cwd=exe_dir,
            creationflags=(
                subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                if os.name == "nt" else 0
            ),
        )
    except OSError as e:
        print(f"[WARN] No se pudo lanzar la actualización: {e}")
        return False
    return True


# Tope para el chequeo a pedido: sin internet, urllib puede tardar bastante.
TIMEOUT_CHEQUEO_SEGUNDOS = 60


def buscar_actualizacion():
    """Corre ``updater.exe --check`` esperando el resultado (con tope de
    tiempo) y devuelve el contenido de update_status.json, o un dict con
    "error". Lo usa el botón de la ventana; bloquea, así que va en un hilo.
    """
    exe_dir, updater_path, _ = _rutas_updater()
    try:
        subprocess.run(
            [updater_path, "--check"],
            cwd=exe_dir,
            capture_output=True,
            timeout=TIMEOUT_CHEQUEO_SEGUNDOS,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"error": "El chequeo tardó demasiado. Revisá la conexión a internet."}
    except OSError as e:
        return {"error": f"No se pudo ejecutar el actualizador: {e}"}

    data = _leer_status()
    if data is None:
        return {"error": "El actualizador no dejó resultado."}
    if data.get("error"):
        return {**data, "error": f"No se pudo buscar actualizaciones: {data['error']}"}
    return data


def check_for_updates():
    """Idéntico a wsgi.py: dispara updater.exe --check sin bloquear,
    solo informa (no aplica nada). Solo tiene sentido empaquetado."""
    if not IS_FROZEN:
        return

    exe_dir = os.path.dirname(sys.executable)
    updater_path = os.path.join(exe_dir, "updater.exe")

    if not os.path.exists(updater_path):
        return

    try:
        subprocess.Popen(
            [updater_path, "--check"],
            cwd=exe_dir,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as e:
        print(f"[WARN] No se pudo lanzar el chequeo de actualizaciones: {e}")


def apply_pending_update():
    """
    Si el último `updater.exe --check` dejó registrada una versión nueva,
    lanza updater.exe (sin --check) y devuelve True para que la app se
    cierre: el updater reemplaza la app (GestionDeLocal.exe + _internal) y
    la vuelve a abrir.
    """
    if not puede_actualizar():
        return False

    status = _leer_status()
    if not status or not status.get("update_available"):
        return False

    return lanzar_updater()


def main():
    if apply_pending_update():
        return

    inicio = time.time()
    threading.Thread(target=run_server, daemon=True).start()
    threading.Thread(target=check_for_updates, daemon=True).start()
    threading.Thread(target=reporte_automatico, args=(inicio,), daemon=True).start()
    # Cubre el caso de que la última vez la app no se haya cerrado con el
    # botón (PC apagada, cierre forzado): sube lo que haya quedado sin respaldar.
    threading.Thread(target=respaldo_automatico, daemon=True).start()

    root = tk.Tk()
    root.title("Gestión de Local")
    root.geometry("420x460")
    root.resizable(False, False)
    root.configure(bg="#fdf2f8")

    titulo_font = tkfont.Font(family="Segoe UI", size=17, weight="bold")
    texto_font = tkfont.Font(family="Segoe UI", size=10)
    boton_font = tkfont.Font(family="Segoe UI", size=10, weight="bold")

    tk.Label(
        root, text="Gestión de Local", font=titulo_font, bg="#fdf2f8", fg="#be185d"
    ).pack(pady=(25, 5))

    tk.Label(
        root,
        text="Stock, ventas, cambios y caja\n"
             "de tu local, en tu computadora.",
        font=texto_font, bg="#fdf2f8", fg="#4b5563", justify="center",
    ).pack(pady=(0, 25))

    def abrir_navegador():
        webbrowser.open(URL)

    def cerrar_app():
        if IS_FROZEN:
            estado.config(text="Guardando respaldo, un momento...")
            root.config(cursor="watch")
            root.update()
            # Con tope de tiempo: sin internet no queremos que la app
            # quede colgada al cerrar. Lo que no se suba ahora se sube
            # en el próximo arranque.
            hilo = threading.Thread(target=respaldo_automatico, daemon=True)
            hilo.start()
            hilo.join(timeout=30)
        root.destroy()
        os._exit(0)  # corta también el hilo del servidor Flask

    def actualizar():
        """Botón "Buscar actualizaciones": chequea en un hilo (no congela
        la ventana) y, si hay versión nueva y la clienta confirma, sube un
        respaldo y lanza el updater. Los cambios de la ventana vuelven al
        hilo de tkinter con root.after (tkinter no es thread-safe)."""
        boton_update.config(state="disabled")
        estado.config(text="Buscando actualizaciones...")
        root.config(cursor="watch")

        def terminar(texto):
            estado.config(text=texto)
            root.config(cursor="")
            boton_update.config(state="normal")

        def chequear():
            data = buscar_actualizacion()
            root.after(0, lambda: resultado_chequeo(data))

        def resultado_chequeo(data):
            if data.get("error"):
                terminar("")
                messagebox.showerror("Actualizaciones", data["error"])
                return
            if not data.get("update_available"):
                version = data.get("current_version")
                terminar(f"Ya tenés la última versión{f' ({version})' if version else ''}.")
                return
            confirmar = messagebox.askyesno(
                "Hay una versión nueva",
                f"Hay una versión nueva: {data.get('latest_version')} "
                f"(tenés la {data.get('current_version')}).\n\n"
                "¿Actualizar ahora? La aplicación se va a cerrar y "
                "volver a abrir sola en un ratito.",
            )
            if not confirmar:
                terminar("")
                return
            estado.config(text="Guardando respaldo antes de actualizar...")
            threading.Thread(target=respaldar_y_actualizar, daemon=True).start()

        def respaldar_y_actualizar():
            # El updater cierra la app con taskkill: el respaldo de
            # "Cerrar aplicación" no llegaría a correr, por eso va acá.
            respaldo = subir_respaldo()
            root.after(0, lambda: lanzar(respaldo))

        def lanzar(respaldo):
            if not respaldo.get("ok"):
                terminar("")
                messagebox.showerror(
                    "Actualizaciones",
                    f"No se pudo guardar el respaldo antes de actualizar: "
                    f"{respaldo.get('error')}.\n\nNo se actualizó; probá de nuevo con internet.",
                )
                return
            if not lanzar_updater():
                terminar("")
                messagebox.showerror("Actualizaciones", "No se pudo lanzar el actualizador.")
                return
            estado.config(text="Actualizando, la app se va a volver a abrir sola...")
            root.update()
            os._exit(0)

        threading.Thread(target=chequear, daemon=True).start()

    def ver_autor():
        messagebox.showinfo(
            f"Sobre {AUTOR_NOMBRE}",
            f"{AUTOR_MENSAJE}",
        )

    tk.Button(
        root, text="🌐  Abrir en el navegador", font=boton_font,
        bg="#ec4899", fg="white", activebackground="#db2777",
        relief="flat", padx=10, pady=10, cursor="hand2",
        command=abrir_navegador,
    ).pack(pady=6, ipadx=10, fill="x", padx=40)

    tk.Button(
        root, text="Cerrar aplicación", font=texto_font,
        bg="#e5e7eb", fg="#374151", relief="flat", padx=10, pady=8,
        cursor="hand2", command=cerrar_app,
    ).pack(pady=6, fill="x", padx=60)

    boton_update = tk.Button(
        root, text="🔄  Buscar actualizaciones", font=texto_font,
        bg="#fce7f3", fg="#9d174d", activebackground="#fbcfe8",
        relief="flat", padx=10, pady=8, cursor="hand2", command=actualizar,
    )
    # Solo en la app instalada (con updater.exe al lado).
    if puede_actualizar():
        boton_update.pack(pady=6, fill="x", padx=60)

    tk.Button(
        root, text="ℹ️  Sobre el autor", font=texto_font,
        bg="#fdf2f8", fg="#9ca3af", relief="flat", cursor="hand2",
        command=ver_autor,
    ).pack(pady=(15, 0))

    estado = tk.Label(root, text="", font=texto_font, bg="#fdf2f8", fg="#6b7280")
    estado.pack(pady=(10, 0))

    root.protocol("WM_DELETE_WINDOW", cerrar_app)

    root.mainloop()


if __name__ == "__main__":
    main()