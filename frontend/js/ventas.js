import { $, apiUrlInput, apiFetch } from './api.js';
import { money, esc, coincideBusqueda, desformatearMiles, attachFormateoMiles, renderPaginacion, detallePago, parseFechaUTC, formatoFechaHora, hoyISO } from './utils.js';
import { variantesIndex, cargarIndiceBusqueda } from './productos.js';
import { botonNota, abrirModalNota } from './nota-modal.js';

/** Lo que se muestra en la columna de productos de un ingreso genérico. */
export const TEXTO_INGRESO_GENERICO = '<em style="color:var(--muted)">Ingreso genérico</em>';

/** Etiqueta que se muestra junto al estado de un regalo. */
export const BADGE_REGALO = '<span class="badge regalo">🎁 Regalo</span>';

let paginaVentas = 1;
// El modal de venta también se usa para registrar regalos.
let modoRegalo = false;
let ventasCache = [];
export let carrito = [];


/**
 * Carga y muestra las ventas registradas de forma paginada.
 *
 * Permite filtrar las ventas por fecha y muestra información del cliente,
 * productos, forma de pago, total, ganancia y estado de cada venta.
 *
 * @param {number} [page=1] - Número de página que se desea cargar.
 * @returns {Promise<void>}
 */
export async function cargarVentas(page = 1) {
  if (!apiUrlInput.value) return;
  paginaVentas = page;
  const fecha = $('#fechaVentas').value;
  const params = new URLSearchParams({ page, page_size: 20 });
  if (fecha) params.set('fecha', fecha);

  const res = await apiFetch('/api/ventas?' + params.toString());
  const { data, total, page_size } = await res.json();
  ventasCache = data;

  $('#tablaVentas').innerHTML = data.length ? data.map(v => `
    <tr>
      <td>${formatoFechaHora(parseFechaUTC(v.fecha))}</td>
      <td>${esc(v.codigo) || '—'}</td>
      <td>${esc(v.cliente) || '—'}</td>
      <td>${v.generica ? TEXTO_INGRESO_GENERICO : (v.venta_items || []).map(i => `${i.cantidad}× ${esc(i.variantes_producto?.productos?.nombre)} (${esc(i.variantes_producto?.codigo)})`).join('<br>')}</td>
      <td>${detallePago(v)}</td>
      <td>${money(v.total)}</td>
      <td>${money(v.ganancia)}</td>
      <td>
        <span class="badge ${esc(v.estado)}">${esc(v.estado)}</span>
        ${v.canal === 'virtual' ? '<span class="badge virtual">Virtual</span>' : '<span class="badge local">Local</span>'}
        ${v.regalo ? BADGE_REGALO : ''}
        ${v.tiene_cambio ? '<span class="badge cambio">Cambio</span>' : ''}
      </td>
      <td>
        <div class="row-actions">
          <button class="btn icon small" onclick="abrirEditarVenta('${v.id}')">✏️</button>
          <button class="btn danger small" onclick="borrarVenta('${v.id}')">🗑</button>
          ${v.estado === 'realizada' ? `<button class="btn danger small" onclick="marcarDevolucion('${v.id}')">Devolución</button>` : ''}
        </div>
        ${botonNota(v.nota, `abrirNotaVenta('${v.id}')`)}
      </td>
    </tr>`).join('') : '<tr><td colspan="8" class="empty">No hay ventas para este filtro</td></tr>';

  renderPaginacion('paginacionVentas', page, page_size, total, 'cargarVentas');
}

/**
 * Abre el modal para ver o editar la nota de una venta.
 *
 * @param {number|string} id - Identificador de la venta.
 */
export function abrirNotaVenta(id) {
  const v = ventasCache.find(x => String(x.id) === String(id));
  if (!v) return;

  abrirModalNota(`Nota de la venta ${v.codigo || ''}`, v.nota, async (nota) => {
    const res = await apiFetch(`/api/ventas/${v.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nota }),
    });
    if (res.ok) cargarVentas(paginaVentas);
    return res;
  });
}

export function limpiarFiltroFechaVentas() {
  $('#fechaVentas').value = '';
  cargarVentas(1);
}



/**
 * Marca una venta como devolución.
 *
 * El backend se encarga de revertir los efectos de la venta,
 * incluyendo la reposición del stock y el ajuste de los ingresos.
 *
 * @param {number|string} ventaId - Identificador de la venta.
 * @param {Function} refrescarTodo - Función utilizada para actualizar la interfaz.
 * @returns {Promise<void>}
 */
export async function marcarDevolucion(ventaId, refrescarTodo) {
  if (!confirm('¿Marcar esta venta como devolución? Se repondrá el stock y se descontará de los ingresos.')) return;
  const res = await apiFetch(`/api/ventas/${ventaId}/devolucion`, { method: 'POST' });
  if (res.ok) { refrescarTodo(); }
  else alert('No se pudo procesar la devolución');
}


/**
 * Elimina una venta.
 *
 * Si la venta estaba realizada, el backend repone el stock correspondiente.
 *
 * @param {number|string} ventaId - Identificador de la venta.
 * @param {Function} refrescarTodo - Función utilizada para actualizar la interfaz.
 * @returns {Promise<void>}
 */
export async function borrarVenta(ventaId, refrescarTodo) {
  if (!confirm('¿Borrar esta venta definitivamente? Si estaba realizada, se repone el stock.')) return;
  const res = await apiFetch(`/api/ventas/${ventaId}`, { method: 'DELETE' });
  if (res.ok) { refrescarTodo(); }
  else alert('No se pudo borrar la venta');
}


/**
 * Devuelve el día local (YYYY-MM-DD) de una fecha guardada en UTC.
 *
 * @param {string} fechaStr - Fecha tal como viene de la API.
 * @returns {string}
 */
function diaLocalISO(fechaStr) {
  const d = parseFechaUTC(fechaStr);
  if (!d) return '';
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}


/**
 * Abre el modal para editar una venta y carga sus datos actuales.
 *
 * @param {number|string} id - Identificador de la venta (se busca en la
 *   página de ventas cargada).
 */
export function abrirEditarVenta(id) {
  const v = ventasCache.find(x => String(x.id) === String(id));
  if (!v) return;
  const metodo = v.metodo_pago || '';
  const canal = v.canal === 'virtual' ? 'virtual' : 'local';

  $('#ventaIdEdit').value = id;
  const dia = diaLocalISO(v.fecha);
  $('#editFechaVenta').value = dia;
  $('#editFechaVenta').dataset.original = dia;
  $('#editFechaVenta').max = hoyISO();
  $('#editCliente').value = v.cliente || '';
  $('#editMetodoPago').value = metodo;
  // Un regalo no se cobró: no tiene método de pago para cambiar, pero sí
  // se puede elegir si su costo resta de la ganancia.
  $('#editBloqueMetodo').style.display = v.regalo ? 'none' : 'block';
  $('#editBloqueRestarCosto').style.display = v.regalo ? 'flex' : 'none';
  const restaCosto = v.regalo && v.ganancia < 0;
  $('#editRestarCosto').checked = restaCosto;
  $('#editRestarCosto').dataset.original = restaCosto ? '1' : '0';
  seleccionarCanal('editCanal', canal || 'local');
  $('#msgEditarVenta').textContent = '';
  $('#modalEditarVenta').classList.add('active');
}


/**
 * Guarda los cambios realizados sobre una venta.
 *
 * Actualiza el cliente y el método de pago y luego refresca
 * la lista de ventas y el dashboard.
 *
 * @param {Function} refrescarDashboard - Función utilizada para actualizar el dashboard.
 * @returns {Promise<void>}
 */
export async function guardarEdicionVenta(refrescarDashboard) {
  const id = $('#ventaIdEdit').value;
  const body = {
    cliente: $('#editCliente').value,
    canal: canalSeleccionado('editCanal'),
  };
  if ($('#editBloqueMetodo').style.display !== 'none') {
    body.metodo_pago = $('#editMetodoPago').value;
  }
  if ($('#editBloqueRestarCosto').style.display !== 'none') {
    const restar = $('#editRestarCosto').checked;
    if (restar !== ($('#editRestarCosto').dataset.original === '1')) body.restar_costo = restar;
  }
  const fecha = $('#editFechaVenta').value;
  if (fecha && fecha !== $('#editFechaVenta').dataset.original) {
    if (fecha > hoyISO()) {
      $('#msgEditarVenta').className = 'msg error';
      $('#msgEditarVenta').textContent = 'La fecha no puede ser futura';
      return;
    }
    body.fecha = fecha;
  }
  const res = await apiFetch(`/api/ventas/${id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });
  if (res.ok) {
    cargarVentas();
    refrescarDashboard();
    setTimeout(() => $('#modalEditarVenta').classList.remove('active'), 300);
  } else {
    const err = await res.json().catch(() => ({}));
    $('#msgEditarVenta').className = 'msg error';
    $('#msgEditarVenta').textContent = err.error || 'No se pudo guardar';
  }
}

// ---- Modal venta / carrito / buscador ----


/**
 * Marca como activo el botón del canal elegido ('local' o 'virtual')
 * dentro de un grupo de botones `.canal-toggle`.
 *
 * @param {string} id - ID del contenedor de los botones.
 * @param {string} canal - Canal a seleccionar.
 */
export function seleccionarCanal(id, canal) {
  document.querySelectorAll(`#${id} [data-canal]`).forEach(b =>
    b.classList.toggle('active', b.dataset.canal === canal));
}


/**
 * Devuelve el canal seleccionado en un grupo de botones `.canal-toggle`.
 *
 * @param {string} id - ID del contenedor de los botones.
 * @returns {string} 'local' o 'virtual'.
 */
function canalSeleccionado(id) {
  return document.querySelector(`#${id} [data-canal].active`)?.dataset.canal || 'local';
}


/**
 * Abre y reinicia el modal de creación de una venta.
 *
 * Vacía el carrito, limpia los campos del formulario, establece efectivo
 * como método de pago predeterminado y carga el índice de búsqueda de productos.
 */
export function abrirModalVenta() {
  abrirModalVentaEnModo(false);
}


/**
 * Abre el modal de venta en modo regalo: mismos productos y carrito, pero
 * sin cobro, con fecha elegible y la opción de restar el costo de la ganancia.
 */
export function abrirModalRegalo() {
  abrirModalVentaEnModo(true);
}


function abrirModalVentaEnModo(regalo) {
  modoRegalo = regalo;
  $('#tituloModalVenta').textContent = regalo ? '🎁 Nuevo regalo' : 'Nueva venta';
  $('#labelCliente').textContent = regalo ? 'A quién se regaló' : 'Cliente';
  $('#inputCliente').placeholder = regalo ? 'Nombre (opcional)' : 'Nombre del cliente (opcional)';
  $('#inputNotaVenta').placeholder = regalo ? 'Motivo del regalo (sorteo, canje, compensación...)' : 'Notas sobre la venta...';
  $('#btnConfirmarVenta').textContent = regalo ? 'Registrar regalo' : 'Confirmar venta';
  $('#labelTotalCarrito').textContent = regalo ? 'Costo de lo regalado' : 'Total';
  $('#bloqueRegalo').style.display = regalo ? 'block' : 'none';
  $('#bloqueMetodoPago').style.display = regalo ? 'none' : 'block';
  const hoy = hoyISO();
  $('#inputFechaRegalo').value = hoy;
  $('#inputFechaRegalo').max = hoy;
  $('#checkRestarCosto').checked = false;

  carrito = [];
  renderCarrito();
  $('#inputCliente').value = '';
  $('#inputNotaVenta').value = '';
  $('#buscadorProducto').value = '';
  $('#varianteSeleccionada').value = '';
  $('#msgVenta').textContent = '';
  $('#selectMetodoPago').value = 'efectivo';
  seleccionarCanal('canalVenta', 'local');
  $('#inputMontoPagado').value = '';
  $('#modalVenta').classList.add('active');
  onCambioMetodoPago();
  cargarIndiceBusqueda();
}


/**
 * Actualiza la sección de pago del formulario según el método seleccionado.
 *
 * Muestra los campos correspondientes a efectivo o tarjeta y recalcula
 * el vuelto cuando se selecciona efectivo.
 */
export function onCambioMetodoPago() {
  const metodo = $('#selectMetodoPago').value;
  $('#pagoEfectivo').style.display = !modoRegalo && metodo === 'efectivo' ? 'block' : 'none';
  $('#pagoTarjeta').style.display = !modoRegalo && (metodo === 'tarjeta_credito' || metodo === 'tarjeta_debito') ? 'block' : 'none';
  if (!modoRegalo && metodo === 'efectivo') calcularVuelto();
}

function totalActualCarrito() {
  return carrito.reduce((a, c) => a + c.precio * c.cantidad, 0);
}

function costoActualCarrito() {
  return carrito.reduce((a, c) => a + (c.costo || 0) * c.cantidad, 0);
}


/**
 * Calcula y muestra el vuelto correspondiente al pago en efectivo.
 *
 * Si el monto pagado es menor al total, muestra cuánto dinero falta.
 */
export function calcularVuelto() {
  const total = totalActualCarrito();
  const pagado = desformatearMiles($('#inputMontoPagado').value) || 0;
  const vuelto = pagado - total;
  const el = $('#vueltoTexto');
  el.textContent = `Vuelto: ${money(Math.max(vuelto, 0))}`;
  el.className = 'vuelto' + (vuelto < 0 ? ' negativo' : '');
  if (vuelto < 0) el.textContent = `Falta: ${money(Math.abs(vuelto))}`;
}


/**
 * Inicializa el buscador de productos del formulario de venta.
 *
 * Filtra las variantes disponibles a medida que el usuario escribe,
 * muestra hasta ocho coincidencias y permite seleccionar una variante.
 *
 * También activa el formateo con puntos de miles del monto pagado en
 * efectivo (se hace acá, y no en abrirModalVenta, porque esta función
 * se llama una sola vez al iniciar la app, evitando así acumular
 * listeners repetidos en el input cada vez que se abre el modal).
 */
export function initBuscadorProducto() {
  attachFormateoMiles($('#inputMontoPagado'), calcularVuelto);

  const buscadorInput = $('#buscadorProducto');
  const buscadorResultados = $('#buscadorResultados');

  buscadorInput.addEventListener('input', () => {
    const q = buscadorInput.value.trim().toLowerCase();
    $('#varianteSeleccionada').value = '';
    if (!q) { buscadorResultados.classList.remove('active'); return; }

    const coincidencias = variantesIndex.filter(v => coincideBusqueda(v.texto, q)).slice(0, 8);
    if (!coincidencias.length) {
      buscadorResultados.innerHTML = '<div class="buscador-item">Sin resultados</div>';
    } else {
      buscadorResultados.innerHTML = coincidencias.map(v => `
      <div class="buscador-item" data-id="${v.variante_id}">
        ${esc(v.texto)}<div class="sub">${esc(v.sub)}</div>
      </div>`).join('');
    }
    buscadorResultados.classList.add('active');
  });

  buscadorResultados.addEventListener('click', (e) => {
    const item = e.target.closest('.buscador-item');
    if (!item || !item.dataset.id) return;
    const v = variantesIndex.find(x => String(x.variante_id) === item.dataset.id);
    if (!v) return;
    buscadorInput.value = v.texto;
    $('#varianteSeleccionada').value = v.variante_id;
    buscadorResultados.classList.remove('active');
  });

  document.addEventListener('click', (e) => {
    if (!e.target.closest('.buscador-wrap')) buscadorResultados.classList.remove('active');
  });
}


/**
 * Agrega al carrito la variante seleccionada en el buscador.
 *
 * La cantidad se obtiene del campo correspondiente. Luego actualiza
 * la representación visual del carrito y limpia la búsqueda.
 */
export function agregarAlCarrito() {
  const varianteId = $('#varianteSeleccionada').value;
  if (!varianteId) { $('#msgVenta').className = 'msg error'; $('#msgVenta').textContent = 'Elegí un producto de la lista de búsqueda'; return; }

  const v = variantesIndex.find(x => String(x.variante_id) === varianteId);
  const cantidad = parseInt($('#inputCantidad').value) || 1;
  if (cantidad < 1) { $('#msgVenta').className = 'msg error'; $('#msgVenta').textContent = 'La cantidad tiene que ser al menos 1'; return; }

  // Si la prenda ya está en el carrito, se suma a esa línea en vez de agregar otra.
  const existente = carrito.find(c => c.variante_id === v.variante_id);
  const yaEnCarrito = existente ? existente.cantidad : 0;
  if (yaEnCarrito + cantidad > v.stock) {
    $('#msgVenta').className = 'msg error';
    $('#msgVenta').textContent = yaEnCarrito
      ? `Solo hay ${v.stock} unidad(es) en stock y ya tenés ${yaEnCarrito} en el carrito`
      : `Solo hay ${v.stock} unidad(es) en stock`;
    return;
  }

  if (existente) {
    existente.cantidad += cantidad;
  } else {
    carrito.push({ variante_id: v.variante_id, nombre: v.texto, precio: v.precio, costo: v.costo, cantidad });
  }
  renderCarrito();

  $('#buscadorProducto').value = '';
  $('#varianteSeleccionada').value = '';
  $('#msgVenta').textContent = '';
}


/**
 * Elimina del carrito el producto ubicado en la posición indicada.
 *
 * @param {number} idx - Índice del producto dentro del carrito.
 */
export function quitarDelCarrito(idx) {
  carrito.splice(idx, 1);
  renderCarrito();
}


/**
 * Actualiza la representación visual del carrito y su total.
 *
 * También recalcula el vuelto cuando el método de pago seleccionado
 * es efectivo.
 */
export function renderCarrito() {
  const cont = $('#carrito');
  if (!carrito.length) {
    cont.innerHTML = '<div class="empty">Carrito vacío. Buscá y agregá productos arriba.</div>';
  } else {
    // En un regalo se muestra el costo, que es lo que el negocio pone.
    cont.innerHTML = carrito.map((c, i) => `
      <div class="carrito-item">
        <span>${c.cantidad}× ${esc(c.nombre)}</span>
        <span>${money((modoRegalo ? (c.costo || 0) : c.precio) * c.cantidad)} <button class="btn danger small" onclick="quitarDelCarrito(${i})">×</button></span>
      </div>`).join('');
  }
  if (modoRegalo) {
    const costo = costoActualCarrito();
    $('#totalCarrito').value = $('#checkRestarCosto').checked ? `-${money(costo)} de ganancia` : money(costo);
    return;
  }
  const total = totalActualCarrito();
  $('#totalCarrito').value = money(total);
  if ($('#selectMetodoPago').value === 'efectivo') calcularVuelto();
}


/**
 * Confirma y registra una nueva venta.
 *
 * Valida que el carrito no esté vacío y, para pagos en efectivo,
 * que el monto abonado cubra el total. Para pagos con tarjeta
 * incorpora además el tipo de tarjeta seleccionado.
 *
 * @param {Function} refrescarTodo - Función utilizada para actualizar la interfaz después de registrar la venta.
 * @returns {Promise<void>}
 */
export async function confirmarVenta(refrescarTodo) {
  if (!carrito.length) { $('#msgVenta').className = 'msg error'; $('#msgVenta').textContent = 'Agregá al menos un producto'; return; }
  if (modoRegalo) return confirmarRegalo(refrescarTodo);

  const metodo = $('#selectMetodoPago').value;
  const body = {
    cliente: $('#inputCliente').value || null,
    metodo_pago: metodo,
    canal: canalSeleccionado('canalVenta'),
    nota: $('#inputNotaVenta').value,
    items: carrito.map(c => ({ variante_id: c.variante_id, cantidad: c.cantidad }))
  };

  if (metodo === 'efectivo') {
    const pagado = desformatearMiles($('#inputMontoPagado').value);
    if (isNaN(pagado) || pagado < totalActualCarrito()) {
      $('#msgVenta').className = 'msg error';
      $('#msgVenta').textContent = 'Ingresá un monto pagado válido (debe cubrir el total)';
      return;
    }
    body.monto_pagado = pagado;
  }

  if (metodo === 'tarjeta_credito' || metodo === 'tarjeta_debito') {
    body.tipo_tarjeta = $('#selectTipoTarjeta').value;
  }

  const res = await apiFetch('/api/ventas', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });

  if (res.ok) {
    $('#msgVenta').className = 'msg ok';
    $('#msgVenta').textContent = 'Venta registrada ✅';
    refrescarTodo();
    setTimeout(() => $('#modalVenta').classList.remove('active'), 700);
  } else {
    const err = await res.json();
    $('#msgVenta').className = 'msg error';
    $('#msgVenta').textContent = err.error || 'Error al registrar la venta';
  }
}


// ---------- Ingreso genérico ----------

/**
 * Activa el formato con puntos de miles en los montos del modal de ingreso
 * genérico. Se llama una sola vez al iniciar la app.
 */
export function initIngresoGenerico() {
  attachFormateoMiles($('#inputMontoIngreso'));
  attachFormateoMiles($('#inputGananciaIngreso'));
}


/**
 * Abre el modal de ingreso genérico con los campos vacíos y la fecha de hoy.
 */
export function abrirModalIngresoGenerico() {
  const hoy = hoyISO();
  $('#inputFechaIngreso').value = hoy;
  $('#inputFechaIngreso').max = hoy;
  $('#inputMontoIngreso').value = '';
  $('#inputGananciaIngreso').value = '';
  $('#selectMetodoIngreso').value = 'efectivo';
  $('#selectTipoTarjetaIngreso').value = '';
  $('#inputClienteIngreso').value = '';
  $('#inputNotaIngreso').value = '';
  $('#msgIngreso').textContent = '';
  seleccionarCanal('canalIngreso', 'local');
  onCambioMetodoIngreso();
  $('#modalIngresoGenerico').classList.add('active');
}


/** Muestra el tipo de tarjeta solo si el método de pago es con tarjeta. */
export function onCambioMetodoIngreso() {
  const metodo = $('#selectMetodoIngreso').value;
  $('#pagoTarjetaIngreso').style.display =
    (metodo === 'tarjeta_credito' || metodo === 'tarjeta_debito') ? 'block' : 'none';
}


/**
 * Valida y registra el ingreso genérico.
 *
 * @param {Function} refrescarTodo - Actualiza la interfaz después de registrarlo.
 * @returns {Promise<void>}
 */
export async function confirmarIngresoGenerico(refrescarTodo) {
  const msg = $('#msgIngreso');
  const error = (texto) => { msg.className = 'msg error'; msg.textContent = texto; };

  const fecha = $('#inputFechaIngreso').value;
  const monto = desformatearMiles($('#inputMontoIngreso').value);
  const gananciaTexto = $('#inputGananciaIngreso').value;
  const ganancia = gananciaTexto ? desformatearMiles(gananciaTexto) : null;

  if (!fecha) return error('Elegí la fecha de la venta');
  if (fecha > hoyISO()) return error('La fecha no puede ser futura');
  if (isNaN(monto) || monto <= 0) return error('Ingresá un monto mayor a cero');
  if (ganancia !== null && ganancia > monto) return error('La ganancia no puede ser mayor que el monto');

  const metodo = $('#selectMetodoIngreso').value;
  const body = {
    fecha,
    monto,
    ganancia,
    metodo_pago: metodo,
    canal: canalSeleccionado('canalIngreso'),
    cliente: $('#inputClienteIngreso').value || null,
    nota: $('#inputNotaIngreso').value,
  };
  if (metodo === 'tarjeta_credito' || metodo === 'tarjeta_debito') {
    body.tipo_tarjeta = $('#selectTipoTarjetaIngreso').value || null;
  }

  const res = await apiFetch('/api/ventas/generica', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });

  if (res.ok) {
    msg.className = 'msg ok';
    msg.textContent = 'Ingreso registrado ✅';
    refrescarTodo();
    setTimeout(() => $('#modalIngresoGenerico').classList.remove('active'), 700);
  } else {
    const err = await res.json().catch(() => ({}));
    error(err.error || 'Error al registrar el ingreso');
  }
}


/**
 * Registra el carrito como regalo: baja el stock sin cobrar.
 *
 * @param {Function} refrescarTodo - Actualiza la interfaz después de registrarlo.
 * @returns {Promise<void>}
 */
async function confirmarRegalo(refrescarTodo) {
  const msg = $('#msgVenta');
  const fecha = $('#inputFechaRegalo').value;
  if (!fecha) { msg.className = 'msg error'; msg.textContent = 'Elegí la fecha del regalo'; return; }
  if (fecha > hoyISO()) { msg.className = 'msg error'; msg.textContent = 'La fecha no puede ser futura'; return; }

  const body = {
    fecha,
    restar_costo: $('#checkRestarCosto').checked,
    cliente: $('#inputCliente').value || null,
    canal: canalSeleccionado('canalVenta'),
    nota: $('#inputNotaVenta').value,
    items: carrito.map(c => ({ variante_id: c.variante_id, cantidad: c.cantidad })),
  };

  const res = await apiFetch('/api/ventas/regalo', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });

  if (res.ok) {
    msg.className = 'msg ok';
    msg.textContent = 'Regalo registrado 🎁';
    refrescarTodo();
    setTimeout(() => $('#modalVenta').classList.remove('active'), 700);
  } else {
    const err = await res.json().catch(() => ({}));
    msg.className = 'msg error';
    msg.textContent = err.error || 'Error al registrar el regalo';
  }
}
