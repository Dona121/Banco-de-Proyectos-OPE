"""Quién hizo un cambio, para los rastros que una señal no puede averiguar.

Una señal de Django no ve la petición, así que no puede saber qué usuario está
guardando. Quien sí lo tiene a mano (una vista, el admin) lo marca en el objeto
antes de guardar, y el receptor lo lee de ahí.

El rastro se escribe igual sin esto, con el autor vacío: que el plazo se movió
es el dato que no se puede perder, y una fila sin nombre informa más que ninguna.
"""

# Atributo por el que viaja el actor. Es "privado" a propósito: no es un campo
# del modelo, solo contexto de este guardado.
ATRIBUTO_ACTOR = "_actor_del_ajuste"


def marcar_actor(objeto, usuario):
    """Dice quién está haciendo este cambio. Devuelve el objeto, para encadenar."""
    setattr(objeto, ATRIBUTO_ACTOR, usuario)
    return objeto


class ActorDelAjusteAdminMixin:
    """Lleva el actor a los dos caminos por los que el admin guarda.

    `save_model` cubre la pantalla del propio modelo y `save_formset` los
    inlines, que es por donde se editan las actividades desde un proyecto. Sin
    el segundo, cambiar un plazo desde el inline dejaba el rastro **sin autor**:
    el hecho quedaba, pero no quién lo hizo.

    Se mezcla sobre el admin, como `ArchivoValidadoAdminMixin`, en vez de
    repetir el marcado en cada clase. `web.test_invariantes` recorre
    `admin.site._registry` y falla si un admin que puede editar las fechas de una
    actividad se queda sin él, para que el hueco no se reabra en silencio.
    """

    def save_model(self, request, obj, form, change):
        marcar_actor(obj, request.user)
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        for f in getattr(formset, "forms", []):
            if f.instance is not None:
                marcar_actor(f.instance, request.user)
        super().save_formset(request, form, formset, change)
