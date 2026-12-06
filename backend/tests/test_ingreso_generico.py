"""Ingresos genéricos: ventas con solo un monto, sin productos ni stock."""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import assert_stock_consistente, stock_variante, venta


def _hoy_local():
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date()


@pytest.fixture
def ingresar(client):
    """Registra un ingreso genérico (por defecto hoy, en efectivo) y devuelve el JSON."""

    def _ingresar(**datos):
        body = {"fecha": _hoy_local().isoformat(), "metodo_pago": "efectivo", **datos}
        res = client.post("/api/ventas/generica", json=body)
        assert res.status_code == 201, res.get_json()
        return res.get_json()

    return _ingresar


def test_ingreso_generico_de_hoy_queda_como_venta_realizada_sin_items(client, ingresar):
    v = ingresar(monto=15000, ganancia=6000, cliente="Ana", canal="virtual", nota="viejo")

    assert v["generica"] == 1
    assert v["estado"] == "realizada"
    assert v["total"] == v["total_base"] == 15000
    assert v["ganancia"] == v["ganancia_base"] == 6000
    assert v["monto_pagado"] is None and v["vuelto"] is None
    assert v["canal"] == "virtual"
    assert v["codigo"].startswith(_hoy_local().strftime("%d%m%y"))

    listado = client.get(f"/api/ventas?fecha={_hoy_local().isoformat()}").get_json()["data"]
    assert [x["id"] for x in listado] == [v["id"]]
    assert listado[0]["venta_items"] == []


def test_ingreso_generico_sin_ganancia_queda_en_cero(ingresar):
    v = ingresar(monto=8000)
    assert v["ganancia"] == 0


def test_ingreso_con_fecha_pasada_cae_en_ese_dia_y_numera_su_codigo(client, ingresar):
    dia = _hoy_local() - timedelta(days=40)

    v1 = ingresar(monto=1000, fecha=dia.isoformat())
    v2 = ingresar(monto=2000, fecha=dia.isoformat())

    clave = dia.strftime("%d%m%y")
    assert v1["codigo"] == f"{clave}001V"
    assert v2["codigo"] == f"{clave}002V"
    # Mediodía local (UTC-3) = 15:00 UTC del mismo día.
    assert v1["fecha"] == f"{dia.isoformat()} 15:00:00"

    del_dia = client.get(f"/api/ventas?fecha={dia.isoformat()}").get_json()["data"]
    assert {x["id"] for x in del_dia} == {v1["id"], v2["id"]}
    hoy = client.get(f"/api/ventas?fecha={_hoy_local().isoformat()}").get_json()["data"]
    assert hoy == []


def test_ingreso_generico_suma_en_el_dashboard(client, ingresar):
    ingresar(monto=10000, ganancia=4000)

    resumen = client.get("/api/dashboard/resumen").get_json()

    assert resumen["ventas_hoy"] == 1
    assert resumen["ingresos_hoy"] == 10000
    assert resumen["ganancia_mes"] == 4000


@pytest.mark.parametrize("datos, motivo", [
    ({"monto": 0}, "monto cero"),
    ({"monto": -5}, "monto negativo"),
    ({"monto": "abc"}, "monto no numérico"),
    ({}, "sin monto"),
    ({"monto": 1000, "ganancia": 1500}, "ganancia mayor que el monto"),
    ({"monto": 1000, "ganancia": -1}, "ganancia negativa"),
    ({"monto": 1000, "ganancia": "x"}, "ganancia no numérica"),
    ({"monto": 1000, "fecha": None}, "sin fecha"),
    ({"monto": 1000, "fecha": "19/11/2026"}, "fecha con otro formato"),
    ({"monto": 1000, "canal": "otro"}, "canal inválido"),
    ({"monto": 1000, "metodo_pago": None}, "sin método de pago"),
])
def test_ingreso_generico_invalido_da_400_y_no_crea_nada(client, datos, motivo):
    body = {"fecha": _hoy_local().isoformat(), "metodo_pago": "efectivo", **datos}
    res = client.post("/api/ventas/generica", json=body)

    assert res.status_code == 400, motivo
    assert client.get("/api/ventas").get_json()["total"] == 0


def test_ingreso_generico_con_fecha_futura_da_400(client):
    manana = (_hoy_local() + timedelta(days=1)).isoformat()
    res = client.post("/api/ventas/generica",
                      json={"fecha": manana, "monto": 1000, "metodo_pago": "efectivo"})
    assert res.status_code == 400


def test_ingreso_con_tarjeta_admite_tipo_opcional(ingresar):
    sin_tipo = ingresar(monto=1000, metodo_pago="tarjeta_credito")
    con_tipo = ingresar(monto=1000, metodo_pago="tarjeta_debito", tipo_tarjeta="Visa")
    transferencia = ingresar(monto=1000, metodo_pago="transferencia", tipo_tarjeta="Visa")

    assert sin_tipo["tipo_tarjeta"] is None
    assert con_tipo["tipo_tarjeta"] == "Visa"
    assert transferencia["tipo_tarjeta"] is None


def test_ingreso_generico_no_toca_stock(crear_producto, ingresar):
    producto = crear_producto([{"stock": 5, "costo": 100, "precio": 200}])
    a = producto["variantes_producto"][0]["id"]

    ingresar(monto=200)

    assert stock_variante(a) == 5
    assert_stock_consistente()


def test_no_se_puede_hacer_un_cambio_sobre_un_ingreso_generico(client, crear_producto, ingresar):
    producto = crear_producto([{"stock": 5, "costo": 100, "precio": 200}])
    a = producto["variantes_producto"][0]["id"]
    v = ingresar(monto=200)

    res = client.post("/api/cambios", json={
        "venta_id": v["id"],
        "items_nuevos": [{"variante_id": a, "cantidad": 1}],
    })

    assert res.status_code == 400
    assert stock_variante(a) == 5
    assert venta(v["id"])["tiene_cambio"] == 0


def test_buscador_excluye_genericos_solo_si_se_pide(client, ingresar):
    v = ingresar(monto=500, cliente="Zulema")

    todos = client.get("/api/ventas/buscar?q=Zulema").get_json()
    para_cambio = client.get("/api/ventas/buscar?q=Zulema&para_cambio=1").get_json()

    assert [x["id"] for x in todos] == [v["id"]]
    assert para_cambio == []


def test_ingreso_generico_se_puede_devolver_y_borrar(client, ingresar):
    v = ingresar(monto=500)

    res = client.post(f"/api/ventas/{v['id']}/devolucion")
    assert res.status_code == 200
    assert res.get_json()["estado"] == "devolucion"

    assert client.delete(f"/api/ventas/{v['id']}").status_code == 200
    assert venta(v["id"]) is None


def test_exportar_muestra_ingreso_generico(client, ingresar):
    ingresar(monto=1234)
    hoy = _hoy_local().isoformat()

    texto = client.get(f"/api/exportar/ventas.csv?desde={hoy}&hasta={hoy}").get_data(as_text=True)

    assert "Ingreso genérico" in texto


def test_migracion_agrega_columna_generica_a_base_vieja(client):
    import app.database as database

    conn = database.get_db()
    conn.execute("ALTER TABLE ventas DROP COLUMN generica")
    conn.execute("INSERT INTO ventas (codigo, metodo_pago, total) VALUES ('X1', 'efectivo', 10)")
    conn.commit()
    conn.close()

    database.init_db()

    assert venta(1)["generica"] == 0
