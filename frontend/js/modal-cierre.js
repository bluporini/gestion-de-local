// Cierre de modales con click en el fondo oscuro o con la tecla Escape.
//
// Vale para todos los `.modal-backdrop`. Si el usuario escribió o cambió
// algo dentro del modal desde que se abrió, se pide confirmación antes de
// cerrar para no perder lo cargado por un click accidental.

const MENSAJE_DESCARTAR = '¿Cerrar sin guardar? Se van a perder los datos cargados.';

/** Modales con cambios del usuario desde que se abrieron. */
const modificados = new WeakSet();

/**
 * Cierra el modal, pidiendo confirmación si tiene datos cargados.
 *
 * @param {HTMLElement} backdrop - Elemento `.modal-backdrop` a cerrar.
 */
function intentarCerrar(backdrop) {
  if (modificados.has(backdrop) && !confirm(MENSAJE_DESCARTAR)) return;
  backdrop.classList.remove('active');
}

/**
 * Lleva al inicio el scroll del modal y de las listas con scroll que tenga
 * adentro, para que siempre se abra mostrando la parte de arriba.
 *
 * @param {HTMLElement} backdrop
 */
function volverArriba(backdrop) {
  backdrop.scrollTop = 0;
  backdrop.querySelectorAll('*').forEach((el) => {
    if (el.scrollTop > 0) el.scrollTop = 0;
  });
}

/**
 * Prepara un `.modal-backdrop` para cerrarse con click afuera y para
 * detectar si el usuario modificó algo.
 *
 * @param {HTMLElement} backdrop
 */
function prepararModal(backdrop) {
  // Al abrirse (cuando gana la clase `active`), arranca "limpio". Los
  // valores que el código precarga (por ejemplo al editar) no disparan
  // eventos `input`/`change`, así que no cuentan como cambios.
  new MutationObserver(() => {
    if (!backdrop.classList.contains('active')) return;
    modificados.delete(backdrop);
    volverArriba(backdrop);
    // Por si el contenido se arma justo después de abrir (por ejemplo,
    // al editar un producto se cargan las variantes).
    requestAnimationFrame(() => volverArriba(backdrop));
  }).observe(backdrop, { attributes: true, attributeFilter: ['class'] });

  const marcar = (e) => {
    if (!e.target.readOnly) modificados.add(backdrop);
  };
  backdrop.addEventListener('input', marcar);
  backdrop.addEventListener('change', marcar);

  // Solo se cierra si el click empezó y terminó en el fondo: así no se
  // cierra al seleccionar texto dentro del modal y soltar el mouse afuera.
  let empezoEnFondo = false;
  backdrop.addEventListener('mousedown', (e) => {
    empezoEnFondo = e.target === backdrop;
  });
  backdrop.addEventListener('click', (e) => {
    if (empezoEnFondo && e.target === backdrop) intentarCerrar(backdrop);
    empezoEnFondo = false;
  });
}

/**
 * Activa el cierre por click afuera y Escape en todos los modales.
 */
export function initCierreModales() {
  document.querySelectorAll('.modal-backdrop').forEach(prepararModal);

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    // Si hay varios abiertos, se cierra el último (el que queda arriba).
    const abiertos = document.querySelectorAll('.modal-backdrop.active');
    const ultimo = abiertos[abiertos.length - 1];
    if (!ultimo) return;
    e.preventDefault();
    intentarCerrar(ultimo);
  });
}
