# Registro de cambios

Qué cambió, **respecto a qué** y por qué. Cada entrada contrasta el
comportamiento anterior con el nuevo, porque lo que cuesta recordar meses
después no es qué se añadió sino qué hacía antes y por qué dejó de valer.

Las decisiones permanentes viven en `CLAUDE.md` y en `docs/`; aquí queda la
historia. La bitácora de trabajo con el detalle técnico está en
`docs/Pendientes.md`.

---

## Sin publicar

Lo que hay en la copia de trabajo y todavía no está en `main`. El último commit
subido es `4fdbc8a` (2026-10-07).

---

### 2026-12-01

#### La tarjeta de proyecto dice también cuándo fue la última revisión

| Antes | Ahora |
|---|---|
| La tarjeta decía cuándo fue la última entrega. Con solo ese dato, "entregaron ayer y nadie ha mirado" se ve igual que "esto está al día". | Debajo, la fecha de la última revisión, o **"Sin revisar todavía"** si hay entrega y nadie la ha revisado. Las dos juntas son las que dicen de quién es la pelota. |

La línea solo aparece si hay alguna entrega: sin nada entregado, hablar de
revisión solo ocupa sitio.

Es otra anotación sobre la misma consulta, así que la lista sigue sin pagar una
consulta por tarjeta (hay prueba que lo fija con seis proyectos). No necesita
filtro, a diferencia de `ultima_entrega`: una `Revisiones` solo existe cuando
alguien revisó, así que su presencia **es** la condición.

⚠️ **El riesgo que introduce, y por qué tiene prueba propia.** Esta anotación
añade un JOIN más sobre la misma rama, así que las filas de cada proyecto se
multiplican todavía más. Sin `distinct=True` en cada `Count`, los conteos por
estado saldrían multiplicados por el número de entregas y revisiones. La prueba
monta el escenario que lo destapa (dos actividades, tres entregas, dos
revisiones) y comprueba que los conteos por estado siguen sumando el total de
actividades.

Suite: de 437 a 446 pruebas, en verde.

### 2026-11-30

#### Mover el plazo de una actividad ahora deja rastro

| Antes | Ahora |
|---|---|
| `Actividades` guarda solo la fecha vigente, así que ampliar un plazo **borraba el anterior sin dejar nada**. Después no se podía responder a lo que de verdad se pregunta: si una entrega llegó tarde contra el plazo original, o si el plazo se amplió para que llegara a tiempo. El sistema contaba las dos cosas igual. | `cuentas.models.AjusteDePlazo` conserva cada cambio: la actividad, quién lo hizo, cuándo, y las cuatro fechas (vencimiento y programada, antes y después). Migración `cuentas/0004`. |

Vive en `cuentas` porque `contenido/models.py` es definitivo, igual que
`ExtensionArchivo` y `AdjuntoDeRevision`, y referencia la actividad por cadena
para no importar `contenido` desde ahí.

**Se registra por señal, no en la vista.** Así deja constancia de todo lo que
pase por el ORM, el admin y el shell incluidos. Ponerlo solo en la vista de
edición habría dejado el admin moviendo plazos sin rastro, que es el mismo hueco
que ya se cerró dos veces (las subidas y la validación de los modelos). Son dos
señales porque el valor anterior solo se puede leer **antes** de guardar, y la
fila solo debe escribirse si el guardado llegó a ocurrir.

**Quién lo hizo llega por un canal aparte**, porque una señal no ve la petición:
`cuentas/trazabilidad.py` lo marca en el objeto, la vista lo pide a través del
servicio y el admin lo lleva con un mixin que cubre sus **dos** caminos de
guardado (`save_model` y `save_formset`, el segundo por el inline de actividades
dentro de un proyecto). Una prueba recorre `admin.site._registry` y falla si un
admin que exponga esas fechas se queda sin el marcado.

Tres decisiones que no se explican solas:

- **El autor puede quedar vacío, a propósito.** Un guardado desde el shell o un
  comando no tiene actor, y vale más una fila sin nombre que ninguna fila: que
  el plazo se movió es el dato que no se puede perder.
- **Borrar el usuario no borra el rastro** (`SET_NULL`, no `PROTECT`): una
  auditoría no debe bloquear la limpieza de usuarios, solo sobrevivirla.
- **Guardar la actividad sin tocar las fechas no deja rastro**, para que los
  cambios de estado del flujo no ensucien la bitácora. Y si el guardado declara
  `update_fields` sin fechas, ni se consulta la base.

#### Se ve donde se decide

En el detalle de la actividad, columna lateral, debajo del plazo vigente: cada
cambio con sus dos fechas, si se amplió o se acortó y cuántos días, quién y
cuándo. Solo lectura, y solo aparece si hubo algún ajuste.

**Sin guarda propia, y es deliberado.** Quien llega a esa página ya pasó por
`actividades_visibles`, que restringe a los involucrados: el director del
proyecto, su coordinador y el formulador asignado (más el administrador y el rol
`Consulta`, que ven todo por diseño). Una segunda comprobación habría sido un
segundo sitio que mantener en sincronía. La prueba lo verifica por donde importa:
un formulador ajeno recibe **404**, no una tarjeta oculta.

También hay un inline de solo lectura en el admin de la actividad.

#### Ajustes visuales

| Qué | Antes | Ahora |
|---|---|---|
| Esquina de las tarjetas | `1rem` | **`.75rem`**, un paso en la propia escala del sistema (`rounded-2xl` → `rounded-xl`). Cambian con ella `.table-wrap` (va **dentro** de una tarjeta: con más radio que su contenedor la esquina interior se ve más redonda que la exterior) y la franja de `.kpi` (asoma si no coincide) |
| Nitidez del texto | sin reglas | Suavizado de WebKit/Firefox, `font-kerning` y `letter-spacing: -.006em` en el cuerpo |

⚠️ Del texto conviene saber que **el suavizado no hace nada en Windows**: el
sistema usa su propio ClearType y lo ignora. Lo único que se nota ahí es el
tracking. El dial que de verdad mueve la percepción de nitidez en Windows es el
**contraste** de los grises apagados (139 usos de `text-slate-400`), y se puede
retocar en un solo sitio porque `app.css` carga después de `tailwind.css`: queda
anotado como pendiente, no aplicado.

Suite: de 421 a 437 pruebas, todas en verde.


Una persona no podía subir un archivo de más de 60 MB: le salía "La subida se
interrumpió. Revisa tu conexión". La pregunta era si había algún tiempo límite
definido en el código. **No lo había**, y lo que apareció fue otra cosa.

#### El mensaje de error mandaba a mirar donde no era

| Antes | Ahora |
|---|---|
| Cualquier respuesta no-2xx del bucket se rechazaba con un error **sin el estado**, y caía en el mismo `catch` que un corte de red. El bucket contestaba rechazando el archivo y la persona leía "revisa tu conexión". | El error viaja con su estado y su cuerpo. 413 explica que el tope lo pone el bucket y no la aplicación; 403 que el permiso venció; cualquier otro caso dice el estado y la respuesta literal. Un corte de red real sigue hablando de la conexión, porque ahí sí corresponde. |

#### Los límites que sí existen, medidos

| Límite | Valor | ¿Explicaba el fallo? |
|---|---|---|
| Vida de la URL firmada | 3 horas | No: con 60 MB habría que bajar de 46 kbps |
| Token de confirmación | 3 horas | No |
| Tamaño que valida la app | 1024 MB | No |
| Timeout del `XMLHttpRequest` | ninguno definido | No |
| `gunicorn --timeout 120` | 120 s | No aplica: el archivo no pasa por Django |

**El tope efectivo lo pone Supabase Storage**, en dos números encadenados (el
`file_size_limit` del bucket y el techo del plan, que lo acota), los dos fuera
del repositorio. El caso era un tope de 50 MB que cayó al vencer la suscripción
del proyecto y volvió a subir al reactivarla.

Comprobado por el camino real (`firmar_subida` + PUT firmado): 5, 40, 49, 51,
55, 60 (dos veces), 65 y 80 MB entraron todos con HTTP 200. Los objetos de
prueba se borraron y se verificó que el bucket quedó sin ninguno.

#### Dos cosas que quedaron sin establecer, y están escritas como tales

- **Qué restauró el valor**: la reactivación, su propagación tardía o un cambio
  a mano. No se vio el sistema en el estado que falla, así que no se puede
  decidir, y la acción preventiva depende de cuál fuera.
- **Hay algo intermitente además del tope.** Un primer intento de 60 MB se
  cortó solo y minutos después 60 MB pasó dos veces sin que cambiara nada.
  `subidas.js` hace un solo PUT, sin multipart, troceado ni reintento: si
  vuelven a reportar subidas cortadas con archivos grandes, la salida es subir
  por partes.

El arreglo del mensaje, conviene decirlo, **no habría diagnosticado este
incidente**: el rechazo por tamaño llegó como conexión cortada, sin estado HTTP,
así que habría caído en la rama que habla de la conexión. Sirve para los
rechazos con respuesta, que antes se disfrazaban todos de problema de red.

### 2026-10-26

Revisión de seguridad de los cambios de ayer frente a los datos de producción, y
barrido adversarial del flujo completo. Suite: de 347 a 403 pruebas.

#### Producción no se ve afectada

| Qué se comprobó | Resultado |
|---|---|
| Las restricciones nuevas contra las filas que ya existen | Las 79 actividades y las 13 cuentas pasan `full_clean()`; ninguna viola un `CHECK` |
| La copia completa (1012 filas) cargada en una base con **todas** las migraciones | Entra limpia |
| Las 171 páginas de la aplicación, para los 70 usuarios activos con rol, sobre esa copia | **11.970 peticiones, ningún 5xx** |
| Lo que el despliegue aplica de verdad | Solo `cuentas/0003_adjuntoderevision`: una tabla nueva. Nada existente se toca, y `makemigrations --check` no detecta deriva |

#### Tres fallos reales encontrados, todos con 500 a la vista

| Síntoma | Causa | Arreglo |
|---|---|---|
| Pulsar **Guardar** en el formulario de actividad con las fechas en blanco daba un **500** | `Actividades.clean()` compara las dos fechas sin comprobar que existan, y Django llama al `clean()` del modelo **aunque el formulario ya tenga errores de campo** | `cuentas/formularios.py`: la validación del modelo se salta mientras el formulario tenga errores propios. `models.py` es definitivo, así que la guarda vive en el formulario |
| Lo mismo en el admin de **entregas** y de **revisiones**, por otra puerta | Sus `clean()` leen una clave ajena (`self.actividad`, `self.actividad_entrega`): en blanco no es un campo vacío, es `RelatedObjectDoesNotExist` | La misma guarda, llevada a los formularios que el admin genera solo (`ModeloValidadoAdminMixin` / `...InlineMixin`) |
| El supervisor podía **decidir dos veces** | `revisar_supervisor` (modelo, definitivo) sobreescribe estado y fecha sin mirar si ya había decisión | Guarda en `decidir_supervisor`. Lo grave no era el doble clic: era poder **rechazar** más tarde una cuenta con el cierre ya cargado y un trámite respondido |

Una prueba recorre `admin.site._registry` y falla si un admin sobre un modelo con
`clean()` propio se queda sin la guarda, igual que la de extensiones hace con los
archivos: el hueco no se reabre en silencio.

#### Un cuarto, menor: 404 donde tocaba el login

Abrir sin sesión "Nueva actividad" o "Nueva entrega" devolvía **404** en vez de
llevar al login: las dos vistas resolvían el objeto en `dispatch` **antes** de
que corriera la comprobación de sesión, y para un anónimo los selectores no
devuelven nada. No se ejecutaba ni se filtraba nada; el mensaje era el
equivocado.

#### Lo que el barrido sí aguantó

`web/test_acceso.py` ataca las **44 rutas de acción** de los dos dominios, en
50 entradas (los cuatro destinos de subida comparten vista, pero cada uno tiene
su propio permiso, así que los cuatro entran):

- **Once roles contra todas las rutas**, ejecutando de verdad, de modo que unas
  van cambiando el estado bajo las siguientes.
- **Sin sesión**: todo redirige al login, ni un 200.
- **Aislamiento entre dominios**: un contratista no entra en nada de Proyectos y
  un formulador en nada de cuentas de cobro.
- **`Consulta` no ejecuta ninguna acción**, y tampoco realiza la entrega de otro
  (ahí no hay mixin de rol: quien lo impide es el servicio).
- **Dobles clics** en entregar, radicar, asignar, revisar, decidir, los dos
  trámites finales, realizar entrega, abrir versión, revisar y eliminar: ninguno
  duplica el hecho, y la cuenta cerrada no admite nada más.
- **Ids basura**: inexistentes, 0, 2^31, texto, y el de un documento **de otra
  cuenta** o un soporte de otra entrega.
- **Sesiones mal cerradas**: POST tras cerrar sesión, cambio de usuario en el
  mismo navegador, usuario desactivado, rol retirado a mitad de sesión.
- **Sin token CSRF** no se ejecuta ningún POST.

Y una prueba de cobertura compara la matriz con las `urlpatterns` de los dos
dominios: una ruta nueva que no se añada al barrido hace fallar la suite.

---

### 2026-10-25

Cuatro ajustes pedidos sobre el módulo de cuentas de cobro y el de proyectos.
Los tres primeros apuntaban al mismo hueco: **una devolución no dejaba ver por
qué**. Suite: de 304 a 347 pruebas.

#### 1. El contratista ya puede ver las observaciones de cada versión

| Antes | Ahora |
|---|---|
| El detalle solo mostraba la versión vigente. Al devolver una cuenta, la causal documento a documento quedaba escrita en la versión anterior y **dejaba de verse**. El contratista leía el comentario general en la línea de tiempo, pero no sabía **cuál** documento estaba mal ni por qué. | Tarjeta **Versiones anteriores**, plegada por omisión, con cada versión, sus documentos (estado y causal), sus revisiones (rol, resultado, comentario, autor) y los soportes que se adjuntaron. Solo consulta: abrir y descargar, ninguna acción. |

Llega plegada a propósito: una cuenta con varias devoluciones acumula versiones
y desplegadas empujan el resto de la pantalla fuera de la vista. El chevron a la
izquierda gira al abrir.

#### 2. La devolución ya no obliga a recargarlo todo

| Antes | Ahora |
|---|---|
| **Reinicio total.** La versión nueva nacía **vacía** y el contratista volvía a subir el paquete completo, incluso los documentos que nadie había objetado. | `nueva_version` **arrastra** los documentos en `AP`/`NA` con su estado. Solo quedan por recargar los rechazados. |

⚠️ **Esto invierte una regla que estaba documentada como definitiva.** Lo que no
se arrastra son las **revisiones**: los tres roles vuelven a tener turno desde el
técnico, decisión tomada entre tres opciones. Como lo arrastrado ya viene
aprobado, cada revisor solo mira lo recargado, y nadie firma una versión que no
vio entera. Corregido en `CLAUDE.md`, `ModuloCuentasCobro.md` y `ESTRUCTURA.md`.

Tres cosas cayeron solas (`documentos_faltantes`, el desplegable de carga y
`puede_entregar`, todas derivadas de "catálogo menos lo cargado") y dos no:

- **Un documento aprobado no se quita**, ni uno de una versión anterior. Lo
  segundo lo destapó una prueba: el contratista **podía borrar documentos de
  versiones pasadas**, es decir la prueba de lo que le objetaron.
- **La copia reutiliza la clave del bucket**, así que dos filas comparten
  archivo. `cuentas/borrado.py` cuenta referencias antes de retirarlo. Sin eso,
  borrar una fila dejaba a la otra apuntando a la nada, que es peor que un
  huérfano: el huérfano solo ocupa sitio, la fila rota rompe la descarga y nadie
  se entera hasta que alguien la pulsa.

#### 3 y 4. Quien revisa puede adjuntar documentos

| Antes | Ahora |
|---|---|
| El revisor solo podía escribir un comentario. No tenía dónde dejar el documento que lo sustenta. | Puede adjuntar soportes, **opcionalmente**, apruebe o devuelva, en los **dos dominios**. Los ve y descarga todo el que ve la cuenta o la entrega, **incluido quien entregó**: son observaciones dirigidas a él. |

Modelo nuevo `cuentas.models.AdjuntoDeRevision` (relación genérica; vive en
`cuentas` porque los dos `models.py` son definitivos). Migración
`cuentas/0003_adjuntoderevision.py`.

La decisión que lo hace funcionar: **cuelga del objeto revisado, no de la
revisión**. Cuando el revisor está escribiendo el formulario la revisión aún no
existe, así que no habría a qué atar el archivo.

#### Correcciones del mismo día, reportadas al probarlo

| Síntoma | Causa | Arreglo |
|---|---|---|
| "Después que revisé me siguió apareciendo el formulario de cargue" | Lo permití a propósito ("por si quiere dejar constancia"), y era **incoherente**: ya no se podía *quitar* un soporte tras revisar, pero sí seguir añadiendo | El cargue se cierra al registrar la revisión, **por rol**: otro revisor que aún no decidió sigue pudiendo |
| El cargue se reabría al devolver, y el soporte adjuntado desaparecía | Al devolver nace la versión siguiente **en el acto**; la pantalla mira la vigente, que ya es otra | El cargue exige además que la versión esté **entregada**; el historial muestra los soportes **de cada versión** |
| Al contratista le salía el icono de eliminar sobre un documento aprobado, y un **403** sin explicación | El icono se decidía con una sola bandera para toda la tabla | Se decide **por documento**, con el mismo selector que manda. Una prueba verifica que lo ofrecido es exactamente lo permitido |

---

### 2026-10-08

Revisión de los paneles tras el cambio a la entrega en dos tiempos. Ninguno de
estos fallos daba error: los números salían, solo que contaban otra cosa.

| Panel | Antes | Ahora |
|---|---|---|
| Pendientes de mi revisión (coordinador) | La antigüedad corría desde que se **abría el borrador**, así que una entrega recién recibida podía aparecer "atrasada 7 días" | Cuenta desde que se **entregó** |
| Backlog por coordinador (director) | Contaba borradores como carga pendiente del coordinador | Solo lo entregado |
| "Sin ninguna entrega" (formulador) | Abrir un borrador sacaba la actividad de su lista de tareas, sin haber entregado nada | Pasa a **"Pendientes de entregar"**: las que están en Pendiente |
| "Tu última entrega fue hace N días" | Contaba el último borrador abierto | Cuenta la última entrega **realizada** |
| Tiempo prom. de revisión | Incluía revisiones hechas **por otros** sobre el trabajo del propio usuario, y medía desde la apertura del borrador | Solo **sus** revisiones, desde el envío |

---

## Publicado

### 2026-10-07 · `4fdbc8a`

Entrega en dos tiempos, extensiones administrables y reglas en el servicio.

- **La entrega tiene un momento de cierre.** Abrir la versión y pulsar "Realizar
  entrega" pasan a ser dos actos. Antes crear la versión mandaba la actividad a
  revisión en el acto, así que se podían abrir varias a la vez y seguir cambiando
  documentos de una que el revisor ya tenía delante: la base de producción tenía
  una actividad con **tres entregas sin revisar simultáneas**.
- **La revisión tiene dos salidas.** "Rechazada" hacía lo mismo que "Requiere
  ajustes" y confundía.
- **Entregar detiene el reloj del vencimiento.**
- **Las reglas viven en el servicio, no en la vista.** Un sondeo que llama a los
  servicios saltándose las vistas destapó seis agujeros, entre ellos revisarse a
  uno mismo y crear una cuenta con mes 0, 13 o -1.
- **Extensiones de archivo administrables** desde el panel, y la validación llega
  también al admin, que dejaba subir un ejecutable.
- **Borrado de datos de prueba** con acciones de superusuario, y los archivos se
  van con la fila.
- **Las páginas ya no se quedan guardadas en el navegador.**
- **`migrate --noinput` entra en el arranque** de Railway.

### 2026-10-06 · `ae7b3f8`

Subida directa al bucket, confirmación antes de enviar y N+1 resuelto. Ver el
mensaje del commit, que es extenso a propósito, y `docs/Pendientes.md`.
