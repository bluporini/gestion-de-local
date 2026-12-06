"""Regalos: productos que salen del stock sin cobrarse."""

from datetime import datetime, timedelta, timezone

import pytest

from conftest import assert_stock_consistente, stock_variante, venta


def _hoy_local():
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date()


@pytest.fixture
def variante(crear_producto):
    """Una variante con stock 5, costo 1000 y precio 2500."""
    producto = crear_producto([{"stock": 5, "costo": 1000, "precio": 2500}])
    return producto["variantes_producto"][0]["id"]


@pytest.fixture
def regalar(client):
    """Registra un regalo (por defecto hoy) y devuelve el JSON."""

    def _regalar(items, **datos):
        body = {"fecha": _hoy_local().isoformat(), "items": items, **datos}
        res = client.post("/api/ventas/regalo", json=body)
        assert res.status_code == 201, res.get_json()
        return res.get_json()

    return _regalar


def _items(venta_id):
    import app.database as database
    conn = database.get_db()
    filas = conn.execute("SELECT * FROM venta_items WHERE venta_id = ?", (venta_id,)).fetchall()
    conn.close()
    return [dict(f) for f in filas]


def test_regalo_baja_stock_con_total_cero_y_sin_ganancia(variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 2}], cliente="Influencer", nota="canje")

    assert stock_variante(variante) == 3
    assert_stock_consistente()
    assert r["regalo"] == 1
    assert r["estado"] == "realizada"
    assert r["metodo_pago"] == "regalo"
    assert r["total"] == r["total_base"] == 0
    assert r["ganancia"] == r["ganancia_base"] == 0
    assert r["cliente"] == "Influencer"

    [item] = _items(r["id"])
    assert item["cantidad"] == 2
    assert item["precio_unitario"] == 0 and item["subtotal"] == 0
    assert item["costo_unitario"] == 1000
    assert item["ganancia_item"] == 0


def test_regalo_puede_restar_el_costo_de_la_ganancia(variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 2}], restar_costo=True)

    assert r["ganancia"] == r["ganancia_base"] == -2000
    assert _items(r["id"])[0]["ganancia_item"] == -2000


def test_regalo_no_cuenta_como_venta_pero_su_costo_si_resta_en_el_dashboard(
        client, variante, regalar, vender):
    vender([{"variante_id": variante, "cantidad": 1}])            # 2500, ganancia 1500
    regalar([{"variante_id": variante, "cantidad": 1}], restar_costo=True)  # ganancia -1000

    resumen = client.get("/api/dashboard/resumen").get_json()

    assert resumen["ventas_hoy"] == 1
    assert resumen["ventas_mes"] == 1
    assert resumen["ingresos_hoy"] == 2500
    assert resumen["ganancia_mes"] == 1500 - 1000


def test_regalo_no_cuenta_como_venta_en_estadisticas(client, variante, regalar, vender):
    vender([{"variante_id": variante, "cantidad": 1}], canal="virtual")
    regalar([{"variante_id": variante, "cantidad": 1}], restar_costo=True, canal="virtual")

    actual = client.get("/api/estadisticas/mensual").get_json()["meses"][-1]

    assert actual["ventas"] == 1
    assert actual["ventas_virtual"] == 1
    assert actual["ingresos"] == 2500
    assert actual["ganancia"] == 1500 - 1000


def test_regalo_con_fecha_pasada_cae_en_ese_dia(client, variante, regalar):
    dia = _hoy_local() - timedelta(days=20)

    r = regalar([{"variante_id": variante, "cantidad": 1}], fecha=dia.isoformat())

    assert r["codigo"] == f"{dia.strftime('%d%m%y')}001V"
    assert r["fecha"] == f"{dia.isoformat()} 15:00:00"
    del_dia = client.get(f"/api/ventas?fecha={dia.isoformat()}").get_json()["data"]
    assert [x["id"] for x in del_dia] == [r["id"]]


@pytest.mark.parametrize("datos, motivo", [
    ({"items": []}, "sin productos"),
    ({"items": None}, "items vacío"),
    ({"cantidad": 6}, "más que el stock"),
    ({"cantidad": 0}, "cantidad cero"),
    ({"fecha": None}, "sin fecha"),
    ({"fecha": "manana"}, "fecha futura"),
    ({"canal": "otro"}, "canal inválido"),
])
def test_regalo_invalido_da_400_y_no_toca_stock(client, variante, datos, motivo):
    body = {
        "fecha": _hoy_local().isoformat(),
        "items": [{"variante_id": variante, "cantidad": datos.pop("cantidad", 1)}],
        **datos,
    }
    if body["fecha"] == "manana":
        body["fecha"] = (_hoy_local() + timedelta(days=1)).isoformat()

    res = client.post("/api/ventas/regalo", json=body)

    assert res.status_code == 400, motivo
    assert stock_variante(variante) == 5
    assert client.get("/api/ventas").get_json()["total"] == 0


def test_no_se_puede_hacer_un_cambio_sobre_un_regalo(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 1}])

    res = client.post("/api/cambios", json={
        "venta_id": r["id"],
        "items_devueltos": [{"variante_id": variante, "cantidad": 1}],
    })

    assert res.status_code == 400
    assert stock_variante(variante) == 4
    assert venta(r["id"])["tiene_cambio"] == 0


def test_buscador_para_cambios_excluye_regalos(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 1}], cliente="Zoe")

    todos = client.get("/api/ventas/buscar?q=Zoe").get_json()
    para_cambio = client.get("/api/ventas/buscar?q=Zoe&para_cambio=1").get_json()

    assert [x["id"] for x in todos] == [r["id"]]
    assert para_cambio == []


def test_editar_un_regalo_no_cambia_su_metodo_de_pago(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 1}])

    res = client.patch(f"/api/ventas/{r['id']}", json={"cliente": "Otra", "metodo_pago": "efectivo"})

    assert res.status_code == 200
    guardada = venta(r["id"])
    assert guardada["cliente"] == "Otra"
    assert guardada["metodo_pago"] == "regalo"


def test_devolver_un_regalo_repone_el_stock(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 2}])

    res = client.post(f"/api/ventas/{r['id']}/devolucion")

    assert res.status_code == 200
    assert stock_variante(variante) == 5
    assert_stock_consistente()


def test_borrar_un_regalo_repone_el_stock(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 2}])

    assert client.delete(f"/api/ventas/{r['id']}").status_code == 200

    assert stock_variante(variante) == 5
    assert venta(r["id"]) is None
    assert_stock_consistente()


def test_exportar_muestra_el_regalo(client, variante, regalar):
    regalar([{"variante_id": variante, "cantidad": 1}])
    hoy = _hoy_local().isoformat()

    texto = client.get(f"/api/exportar/ventas.csv?desde={hoy}&hasta={hoy}").get_data(as_text=True)

    assert "Regalo" in texto


def test_migracion_agrega_columna_regalo_a_base_vieja(client):
    import app.database as database

    conn = database.get_db()
    conn.execute("ALTER TABLE ventas DROP COLUMN regalo")
    conn.execute("INSERT INTO ventas (codigo, metodo_pago, total) VALUES ('X1', 'efectivo', 10)")
    conn.commit()
    conn.close()

    database.init_db()

    assert venta(1)["regalo"] == 0


def test_editar_regalo_cambia_si_resta_el_costo(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 2}])

    res = client.patch(f"/api/ventas/{r['id']}", json={"restar_costo": True})
    assert res.status_code == 200, res.get_json()
    guardado = venta(r["id"])
    assert guardado["ganancia"] == guardado["ganancia_base"] == -2000
    assert _items(r["id"])[0]["ganancia_item"] == -2000
    assert client.get("/api/dashboard/resumen").get_json()["ganancia_mes"] == -2000

    client.patch(f"/api/ventas/{r['id']}", json={"restar_costo": False})
    guardado = venta(r["id"])
    assert guardado["ganancia"] == guardado["ganancia_base"] == 0
    assert _items(r["id"])[0]["ganancia_item"] == 0
    assert stock_variante(variante) == 3


def test_editar_regalo_usa_el_costo_del_momento_del_regalo(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 1}])
    cambio_costo = client.patch(f"/api/productos/variantes/{variante}", json={"precio_costo": 9999})
    assert cambio_costo.status_code == 200, cambio_costo.get_json()

    client.patch(f"/api/ventas/{r['id']}", json={"restar_costo": True})

    assert venta(r["id"])["ganancia"] == -1000


def test_restar_costo_se_ignora_en_una_venta_normal(client, variante, vender):
    v = vender([{"variante_id": variante, "cantidad": 1}])

    res = client.patch(f"/api/ventas/{v['id']}", json={"restar_costo": True})

    assert res.status_code == 400
    assert venta(v["id"])["ganancia"] == 1500


def test_restar_costo_invalido_da_400(client, variante, regalar):
    r = regalar([{"variante_id": variante, "cantidad": 1}])

    res = client.patch(f"/api/ventas/{r['id']}", json={"restar_costo": "si"})

    assert res.status_code == 400
    assert venta(r["id"])["ganancia"] == 0
