"""Actualización manual desde Configuración (routes/update.py).

No se corre ningún updater de verdad: subprocess se reemplaza por uno falso
que escribe update_status.json como lo haría `updater.exe --check`.
"""

import json
import subprocess
import sys

import pytest

import app.routes.update as update
import app.supabase_backup as respaldo


@pytest.fixture
def instalada(client, tmp_path, monkeypatch):
    """Simula la app compilada con updater.exe al lado."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "GestionDeLocal.exe"))
    (tmp_path / "updater.exe").write_bytes(b"")
    monkeypatch.setattr(respaldo, "hacer_backup_si_hay_cambios", lambda: None)
    return tmp_path


def _status(carpeta, **datos):
    (carpeta / "update_status.json").write_text(json.dumps(datos), encoding="utf-8")


def _check_falso(carpeta, llamadas, **status):
    def run(cmd, **kwargs):
        llamadas.append(cmd)
        _status(carpeta, **status)
        return subprocess.CompletedProcess(cmd, 0)
    return run


def test_en_desarrollo_no_se_puede_actualizar(client):
    assert client.get("/api/update/version").get_json()["puede_actualizar"] is False
    assert client.post("/api/update/buscar").status_code == 400
    assert client.post("/api/update/aplicar").status_code == 400


def test_version_de_la_app_instalada(client, instalada):
    datos = client.get("/api/update/version").get_json()
    assert datos["puede_actualizar"] is True


def test_buscar_encuentra_version_nueva(client, instalada, monkeypatch):
    llamadas = []
    monkeypatch.setattr(update.subprocess, "run", _check_falso(
        instalada, llamadas, update_available=True, current_version="1.8.0",
        latest_version="v1.9.0", error=""))

    res = client.post("/api/update/buscar")

    assert res.status_code == 200
    assert res.get_json()["update_available"] is True
    assert res.get_json()["latest_version"] == "v1.9.0"
    assert llamadas[0][1:] == ["--check"]


def test_buscar_sin_novedades(client, instalada, monkeypatch):
    monkeypatch.setattr(update.subprocess, "run", _check_falso(
        instalada, [], update_available=False, latest_version="v1.8.0", error=""))

    res = client.post("/api/update/buscar")

    assert res.status_code == 200
    assert res.get_json()["update_available"] is False


def test_buscar_con_error_del_updater_lo_muestra(client, instalada, monkeypatch):
    monkeypatch.setattr(update.subprocess, "run", _check_falso(
        instalada, [], update_available=False, error="[ERROR] Token de GitHub inválido o sin permisos."))

    res = client.post("/api/update/buscar")

    assert res.status_code == 502
    assert "Token" in res.get_json()["error"]


def test_buscar_que_tarda_demasiado_da_error(client, instalada, monkeypatch):
    def lento(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
    monkeypatch.setattr(update.subprocess, "run", lento)

    res = client.post("/api/update/buscar")

    assert res.status_code == 504


def test_aplicar_sin_actualizacion_pendiente_no_lanza_nada(client, instalada, monkeypatch):
    _status(instalada, update_available=False)
    monkeypatch.setattr(update.subprocess, "Popen", lambda *a, **k: pytest.fail("no debería lanzar"))

    assert client.post("/api/update/aplicar").status_code == 400


def test_aplicar_respalda_borra_el_status_y_lanza_el_updater(client, instalada, monkeypatch):
    _status(instalada, update_available=True, latest_version="v1.9.0")
    orden = []
    monkeypatch.setattr(respaldo, "hacer_backup_si_hay_cambios",
                        lambda: orden.append("respaldo") or {"ok": True})
    monkeypatch.setattr(update.subprocess, "Popen",
                        lambda cmd, **k: orden.append(("updater", cmd)))

    res = client.post("/api/update/aplicar")

    assert res.status_code == 200
    assert res.get_json()["version"] == "v1.9.0"
    assert orden[0] == "respaldo"
    assert orden[1] == ("updater", [str(instalada / "updater.exe")])   # sin --check
    assert not (instalada / "update_status.json").exists()


def test_aplicar_si_falla_el_respaldo_no_actualiza(client, instalada, monkeypatch):
    _status(instalada, update_available=True, latest_version="v1.9.0")
    monkeypatch.setattr(respaldo, "hacer_backup_si_hay_cambios",
                        lambda: {"ok": False, "error": "sin internet"})
    monkeypatch.setattr(update.subprocess, "Popen", lambda *a, **k: pytest.fail("no debería lanzar"))

    res = client.post("/api/update/aplicar")

    assert res.status_code == 502
    assert "sin internet" in res.get_json()["error"]
    assert (instalada / "update_status.json").exists()
