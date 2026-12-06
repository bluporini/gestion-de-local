"""
Reporte de la instalación a Supabase (app/reportes.py) y archivo de
resultado del updater. Sin red: el cliente de Supabase es uno falso.
"""

import json
import os
import sys

import pytest
from postgrest.types import ReturnMethod

import app.reportes as reportes

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(RAIZ, "installer", "updater"))
import updater  # noqa: E402


class TablaFalsa:
    def __init__(self, nombre, insertados, fallar=False):
        self.nombre = nombre
        self.insertados = insertados
        self.fallar = fallar

    def insert(self, fila, returning=None):
        self.insertados.append({"tabla": self.nombre, "fila": fila, "returning": returning})
        return self

    def execute(self):
        if self.fallar:
            raise RuntimeError("sin internet")


class ClienteFalso:
    def __init__(self, fallar=False):
        self.insertados = []
        self.fallar = fallar

    def table(self, nombre):
        return TablaFalsa(nombre, self.insertados, self.fallar)


def _escribir(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f)


@pytest.fixture
def instalacion(client, tmp_path, monkeypatch):
    """Simula la app compilada: carpeta del exe y carpeta del bundle."""
    carpeta = tmp_path / "instalacion"
    bundle = tmp_path / "bundle"
    carpeta.mkdir()
    bundle.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(carpeta / "GestionDeLocal.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    _escribir(bundle / "version.json", {"version": "1.9.0"})
    return carpeta


def test_reporte_de_la_app_compilada(instalacion):
    _escribir(instalacion / "version.json", {"version": "1.8.0"})
    (instalacion / "updater.exe").write_bytes(b"")
    _escribir(instalacion / "update_status.json", {"update_available": False, "error": ""})
    _escribir(instalacion / "update_resultado.json", {"ok": True, "to_version": "v1.9.0"})

    reporte = reportes.armar_reporte()

    assert reporte["origen"] == "clienta"
    assert reporte["version_app"] == "1.9.0"           # la embebida en el exe
    assert reporte["version_instalada"] == "1.8.0"     # la del archivo de la instalación
    assert reporte["tiene_updater"] is True
    assert reporte["tiene_config_updater"] is False
    assert reporte["update_status"] == {"update_available": False, "error": ""}
    assert reporte["update_resultado"] == {"ok": True, "to_version": "v1.9.0"}
    assert reporte["sistema"]


def test_reporte_nunca_incluye_el_token_ni_rutas(instalacion):
    _escribir(instalacion / "updater_config.json", {"github_token": "github_pat_SECRETO"})

    reporte = reportes.armar_reporte()

    texto = json.dumps(reporte)
    assert reporte["tiene_config_updater"] is True
    assert "SECRETO" not in texto
    assert str(instalacion) not in texto


def test_reporte_sin_archivos_del_updater(instalacion):
    reporte = reportes.armar_reporte()

    assert reporte["tiene_updater"] is False
    assert reporte["update_status"] is None
    assert reporte["update_resultado"] is None
    assert reporte["version_instalada"] is None


def test_reporte_con_json_roto_no_falla(instalacion):
    (instalacion / "update_status.json").write_text("{roto", encoding="utf-8")

    assert reportes.armar_reporte()["update_status"] is None


def test_en_desarrollo_el_reporte_va_marcado_y_usa_la_version_del_repo(client):
    with open(os.path.join(RAIZ, "version.json"), encoding="utf-8") as f:
        version_repo = json.load(f)["version"]

    reporte = reportes.armar_reporte()

    assert reporte["origen"] == "desarrollo"
    assert reporte["version_app"] == version_repo


def test_enviar_reporte_inserta_sin_pedir_la_fila(client, monkeypatch):
    falso = ClienteFalso()
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "x")
    monkeypatch.setattr(reportes, "_get_supabase", lambda: falso)

    assert reportes.enviar_reporte() == {"ok": True}

    (insertado,) = falso.insertados
    assert insertado["tabla"] == "reportes"
    # La clave anon no puede leer la tabla: pedir la fila haría fallar el insert.
    assert insertado["returning"] == ReturnMethod.minimal
    assert insertado["fila"]["origen"] == "desarrollo"


def test_enviar_reporte_sin_credenciales_no_hace_nada(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    monkeypatch.setattr(reportes, "_get_supabase", lambda: pytest.fail("no debería conectarse"))

    assert reportes.enviar_reporte()["ok"] is False


def test_enviar_reporte_con_error_de_red_no_levanta_excepcion(client, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "x")
    monkeypatch.setattr(reportes, "_get_supabase", lambda: ClienteFalso(fallar=True))

    resultado = reportes.enviar_reporte()

    assert resultado == {"ok": False, "error": "sin internet"}


# ---------- update_resultado.json (updater) ----------

@pytest.fixture
def carpeta_updater(tmp_path, monkeypatch):
    _escribir(tmp_path / "version.json", {"version": "1.8.0"})
    monkeypatch.setattr(updater, "script_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["updater.py"])
    # Este repo no trae repo de releases por defecto (viene de updater_config.json).
    monkeypatch.setenv("REPO_NAME", "releases-de-prueba")
    monkeypatch.setattr(updater, "get_latest_release", lambda cfg: {"tag_name": "v1.9.0", "assets": []})
    return tmp_path


def _resultado(carpeta):
    with open(carpeta / "update_resultado.json", encoding="utf-8") as f:
        return json.load(f)


def test_updater_anota_cuando_falla_al_aplicar(carpeta_updater, monkeypatch):
    def falla(cfg, release, from_version=""):
        raise OSError("archivo en uso")
    monkeypatch.setattr(updater, "run_update", falla)

    with pytest.raises(OSError):
        updater.main()

    resultado = _resultado(carpeta_updater)
    assert resultado["ok"] is False
    assert resultado["from_version"] == "1.8.0" and resultado["to_version"] == "v1.9.0"
    assert "archivo en uso" in resultado["error"]


def test_updater_anota_cuando_no_puede_consultar_github(carpeta_updater, monkeypatch):
    def sin_token(cfg):
        raise SystemExit("[ERROR] Token de GitHub inválido o sin permisos.")
    monkeypatch.setattr(updater, "get_latest_release", sin_token)

    with pytest.raises(SystemExit):
        updater.main()

    resultado = _resultado(carpeta_updater)
    assert resultado["ok"] is False
    assert "Token" in resultado["error"]


def test_updater_anota_el_exito_antes_de_reabrir_la_app(carpeta_updater, monkeypatch):
    nuevo = carpeta_updater / "nuevo.exe"
    nuevo.write_bytes(b"exe nuevo")
    release = {"tag_name": "v1.9.0", "assets": [{"name": "GestionDeLocal.exe", "url": "x", "size": 9}]}
    monkeypatch.setattr(updater, "get_latest_release", lambda cfg: release)
    monkeypatch.setattr(updater, "download_asset", lambda asset, token, dest: dest.write_bytes(nuevo.read_bytes()))
    monkeypatch.setattr(updater, "stop_app", lambda exe: None)
    vio_resultado = {}
    monkeypatch.setattr(updater, "start_app",
                        lambda carpeta, exe: vio_resultado.update(_resultado(carpeta)))

    updater.main()

    assert vio_resultado["ok"] is True
    assert vio_resultado["to_version"] == "v1.9.0"
    assert (carpeta_updater / "GestionDeLocal.exe").read_bytes() == b"exe nuevo"


def test_el_check_no_escribe_resultado(carpeta_updater, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["updater.py", "--check"])

    updater.main()

    assert not (carpeta_updater / "update_resultado.json").exists()
    assert (carpeta_updater / "update_status.json").exists()


# ---------- modo zip (--onedir) ----------

def _zip_onedir(destino, archivos):
    """Arma un zip como el del workflow: una carpeta raíz GestionDeLocal/."""
    import zipfile
    with zipfile.ZipFile(destino, "w") as zf:
        for ruta, contenido in archivos.items():
            zf.writestr(f"GestionDeLocal/{ruta}", contenido)


@pytest.fixture
def instalacion_onedir(carpeta_updater, monkeypatch):
    (carpeta_updater / "GestionDeLocal.exe").write_bytes(b"exe viejo")
    (carpeta_updater / "_internal" / "frontend").mkdir(parents=True)
    (carpeta_updater / "_internal" / "frontend" / "viejo.js").write_text("viejo")
    (carpeta_updater / ".env").write_text("SUPABASE_KEY=propia")
    release = {"tag_name": "v1.9.0", "assets": [
        {"name": "GestionDeLocal_Setup_1.9.0.exe", "url": "x", "size": 9},
        {"name": "GestionDeLocal.zip", "url": "x", "size": 9},
    ]}
    monkeypatch.setattr(updater, "get_latest_release", lambda cfg: release)
    monkeypatch.setattr(updater, "stop_app", lambda exe: None)
    monkeypatch.setattr(updater, "start_app", lambda carpeta, exe: None)
    return carpeta_updater


def test_updater_zip_reemplaza_internal_entera(instalacion_onedir, monkeypatch):
    archivos = {
        "GestionDeLocal.exe": "exe nuevo",
        "_internal/frontend/nuevo.js": "nuevo",
        ".env": "no debería pisar el de la clienta",
    }
    monkeypatch.setattr(updater, "download_asset",
                        lambda asset, token, dest: _zip_onedir(dest, archivos))

    updater.main()

    carpeta = instalacion_onedir
    assert (carpeta / "GestionDeLocal.exe").read_bytes() == b"exe nuevo"
    assert (carpeta / "_internal" / "frontend" / "nuevo.js").exists()
    assert not (carpeta / "_internal" / "frontend" / "viejo.js").exists()
    assert (carpeta / ".env").read_text() == "SUPABASE_KEY=propia"
    backups = list(carpeta.glob("backup_*"))
    assert len(backups) == 1
    assert (backups[0] / "_internal" / "frontend" / "viejo.js").exists()
    assert _resultado(carpeta)["ok"] is True


def test_updater_zip_restaura_si_falla_a_mitad(instalacion_onedir, monkeypatch):
    monkeypatch.setattr(updater, "download_asset",
                        lambda asset, token, dest: _zip_onedir(dest, {
                            "GestionDeLocal.exe": "exe nuevo",
                            "_internal/frontend/nuevo.js": "nuevo",
                        }))
    copiar = updater.shutil.copy2

    def copy2_que_falla(origen, destino, *a, **k):
        if str(destino).endswith("nuevo.js"):
            raise PermissionError("bloqueado")
        return copiar(origen, destino, *a, **k)
    monkeypatch.setattr(updater.shutil, "copy2", copy2_que_falla)

    with pytest.raises(PermissionError):
        updater.main()

    carpeta = instalacion_onedir
    assert (carpeta / "_internal" / "frontend" / "viejo.js").exists()
    assert (carpeta / "GestionDeLocal.exe").read_bytes() == b"exe viejo"
    assert _resultado(carpeta)["ok"] is False


def test_updater_conserva_solo_los_ultimos_backups(carpeta_updater):
    for fecha in ("20260101_000000", "20260201_000000", "20260301_000000"):
        (carpeta_updater / f"backup_{fecha}").mkdir()

    updater.cleanup_old_backup_dirs(carpeta_updater)

    assert sorted(p.name for p in carpeta_updater.glob("backup_*")) == [
        "backup_20260201_000000", "backup_20260301_000000"]
