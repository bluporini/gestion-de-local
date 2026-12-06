# Reportes de la instalación

Cada vez que se abre la app, `launcher.py` agrega una fila a la tabla `reportes` de Supabase (mismo proyecto que los respaldos). Sirve para saber, sin preguntarle a la clienta, qué versión tiene y si las actualizaciones le están llegando.

- **Respaldos:** archivos en *Storage* → bucket `backups`.
- **Reportes:** filas en la base del proyecto → *Table Editor* → `reportes`.

## Qué se manda

| Columna | Qué es |
|---|---|
| `creado` | Fecha y hora del reporte (la pone Supabase). |
| `origen` | `clienta` (app compilada) o `desarrollo` (`python launcher.py`). |
| `version_app` | Versión con la que se compiló el exe que está corriendo (`version.json` embebido en el exe). |
| `version_instalada` | Lo que dice el `version.json` junto al exe, que escribe el updater. Si no coincide con `version_app`, una actualización quedó a mitad de camino. |
| `sistema` | Versión de Windows/Linux. |
| `tiene_updater` / `tiene_config_updater` | Si existen `updater.exe` y `updater_config.json` junto al exe. Del config **solo se informa si existe**, nunca el token. |
| `update_status` | Contenido de `update_status.json`: el último `updater.exe --check` (cuándo, qué versión encontró, error si hubo). |
| `update_resultado` | Contenido de `update_resultado.json`: cómo terminó el último intento de **aplicar** una actualización (`ok`, versiones, error). |
| `ultimo_respaldo` | Fecha del último respaldo exitoso (`estado_backup.json`). |

No se manda nada de la base (ventas, clientes, productos) ni rutas de la PC (llevan el nombre de usuario de Windows).

El reporte se manda después de esperar, como máximo 90 segundos, a que termine el chequeo del updater de ese mismo arranque, así muestra el resultado de hoy y no el anterior. Si no hay internet, el reporte se pierde y la app sigue normal.

## Crear la tabla (una sola vez)

En Supabase → *SQL Editor*, pegar y correr:

```sql
create table public.reportes (
  id bigint generated always as identity primary key,
  creado timestamptz not null default now(),
  origen text,
  version_app text,
  version_instalada text,
  sistema text,
  tiene_updater boolean,
  tiene_config_updater boolean,
  update_status jsonb,
  update_resultado jsonb,
  ultimo_respaldo text
);

-- La clave anon (la que va en el exe) solo puede AGREGAR filas:
-- no puede leer, modificar ni borrar reportes.
alter table public.reportes enable row level security;

create policy "la app solo agrega reportes"
  on public.reportes for insert
  to anon
  with check (true);

revoke select, update, delete on public.reportes from anon;
```

La app inserta con `returning=minimal` (no pide la fila de vuelta) justamente porque la clave anon no tiene permiso de lectura.

## Retención: se borran solos a los 30 días

Cada reporte pesa ~1 KB (unos 2 MB por año sin limpiar), así que no es por espacio sino para no acumular. La limpieza es una tarea programada de Supabase (`pg_cron`, incluido en el plan gratis): no toca la app ni el CI. Se crea una sola vez desde el *SQL Editor*:

```sql
create extension if not exists pg_cron;

select cron.schedule(
  'limpiar-reportes',          -- nombre de la tarea
  '0 4 * * *',                 -- todos los días a las 4:00 (UTC)
  $$delete from public.reportes where creado < now() - interval '30 days'$$
);
```

- Ver si está programada: `select * from cron.job;`
- Ver si corrió bien: `select * from cron.job_run_details order by start_time desc limit 5;`
- Quitarla: `select cron.unschedule('limpiar-reportes');`

30 días alcanza para ver desde cuándo falla una actualización aunque la clienta no abra la app por unos días.

## Consultas útiles

Último reporte de la clienta:

```sql
select creado, version_app, version_instalada, tiene_updater,
       update_status, update_resultado
from reportes
where origen = 'clienta'
order by creado desc
limit 1;
```

Reportes con algún problema del updater:

```sql
select creado, version_app, update_status->>'error' as error_check,
       update_resultado
from reportes
where origen = 'clienta'
  and (coalesce(update_status->>'error', '') <> ''
       or (update_resultado->>'ok')::boolean is false
       or version_app is distinct from version_instalada
       or not tiene_updater)
order by creado desc;
```

Para borrar los de desarrollo: `delete from reportes where origen = 'desarrollo';` (desde el SQL Editor, que usa permisos de administrador).

## Cómo leer un reporte

- **`version_app` es la última publicada:** está al día.
- **`update_status.update_available = true` y en el siguiente reporte la misma versión:** detectó la actualización pero no se aplicó. Mirar `update_resultado.error`.
- **`update_status.error` con "Token":** el token de `updater_config.json` no sirve (revocado o sin permisos). Hay que reinstalar con un instalador nuevo.
- **`update_status.error` con "No se pudo conectar con GitHub":** sin internet, timeout o certificado SSL rechazado (`CERTIFICATE_VERIFY_FAILED`). El updater verifica HTTPS con el sistema de Windows (`truststore`), como el navegador; si sigue fallando con SSL, revisar la fecha de la PC o un antivirus que inspeccione conexiones seguras.
- **`update_status` vacío (`null`) y `tiene_updater = true`:** el chequeo nunca terminó. Posible antivirus o firewall bloqueando `updater.exe`. Los updaters anteriores a 1.10.2 también quedaban así ante cualquier error de conexión (por ejemplo, SSL): no lo registraban.
- **`tiene_updater = false`:** no hay updater junto al exe. Reinstalar con el instalador.
- **`version_app` distinta de `version_instalada`:** se reemplazó el exe pero no se actualizó `version.json` (o al revés).

## Limitación

`updater.exe` y `updater_config.json` **no se actualizan solos**: el updater reemplaza únicamente lo que trae `GestionDeLocal.zip` (el exe y `_internal/`). Las mejoras al updater (como `update_resultado.json`) llegan solo al reinstalar con el instalador.
