from django.apps import AppConfig


def _limpiar_cache_de_roles(instance, **kwargs):
    """Olvida los roles cacheados por ``roles.roles_de`` cuando cambian.

    Sin esto, cambiar los grupos de un usuario ya consultado en la misma
    petición (o en la misma prueba) seguiría viendo los roles viejos.
    """
    if hasattr(instance, "_roles_cache"):
        del instance._roles_cache


def _olvidar_extensiones(**kwargs):
    """Invalida la lista de extensiones cacheada al tocarla desde el panel.

    Tiene que vivir al nivel del módulo: Django conecta los receptores con
    referencia débil, así que una función definida dentro de ``ready()`` se
    recolecta en cuanto ``ready()`` termina y la señal deja de llegar, sin aviso.
    """
    from .validadores import limpiar_cache_de_extensiones

    limpiar_cache_de_extensiones()


# Campos de fecha cuyo cambio deja rastro.
_CAMPOS_DE_PLAZO = ("fecha_programada", "fecha_vencimiento")


def _recordar_plazo_anterior(sender, instance, **kwargs):
    """Guarda en el objeto las fechas que había ANTES de este guardado.

    Hay que leerlas en `pre_save` porque en `post_save` ya se perdieron: la fila
    de la base tiene las nuevas. El registro se escribe después, en `post_save`,
    para que no quede rastro de un guardado que falló.
    """
    if kwargs.get("raw") or not instance.pk:
        return  # alta nueva o restauración de respaldo: no hay plazo anterior
    # Si el guardado declara qué campos toca y ninguno es una fecha, no hace
    # falta ir a la base: así los guardados del flujo (que solo mueven `estado`)
    # no pagan una consulta extra por este rastro.
    campos = kwargs.get("update_fields")
    if campos is not None and not set(campos) & set(_CAMPOS_DE_PLAZO):
        return
    setattr(
        instance, "_plazo_anterior",
        sender.objects.filter(pk=instance.pk).values(*_CAMPOS_DE_PLAZO).first(),
    )


def _registrar_ajuste_de_plazo(sender, instance, created, **kwargs):
    """Escribe el rastro si alguna de las dos fechas cambió.

    Va por señal y no en la vista a propósito: así queda constancia de **todo**
    lo que pase por el ORM, incluido el admin, el shell y un comando de gestión.
    Poner la regla solo en la vista de edición habría dejado el admin cambiando
    plazos sin dejar nada, que es el mismo hueco que ya se cerró dos veces con
    las subidas y con la validación de los modelos.

    No cubre `bulk_create`, `queryset.update()` ni el SQL crudo, que no emiten
    esta señal: ahí no hay rastro posible sin tocar `models.py`.
    """
    anterior = instance.__dict__.pop("_plazo_anterior", None)
    if kwargs.get("raw") or created or not anterior:
        return
    if all(anterior[c] == getattr(instance, c) for c in _CAMPOS_DE_PLAZO):
        return  # se guardó la actividad, pero las fechas son las mismas
    from .models import AjusteDePlazo

    from .trazabilidad import ATRIBUTO_ACTOR

    AjusteDePlazo.objects.create(
        actividad=instance,
        usuario=getattr(instance, ATRIBUTO_ACTOR, None),
        vencimiento_anterior=anterior["fecha_vencimiento"],
        vencimiento_nuevo=instance.fecha_vencimiento,
        programada_anterior=anterior["fecha_programada"],
        programada_nueva=instance.fecha_programada,
    )


class CuentasConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "cuentas"
    verbose_name = "Cuentas y accesos"

    def ready(self):
        from django.contrib.auth.models import User
        from django.db.models.signals import m2m_changed, post_delete, post_save

        m2m_changed.connect(
            _limpiar_cache_de_roles,
            sender=User.groups.through,
            dispatch_uid="cuentas.limpiar_cache_de_roles",
        )

        # La lista de extensiones admitidas se cachea por proceso (se consulta en
        # cada subida); sin esto, activar o desactivar una desde el panel no
        # surtiría efecto hasta reiniciar.
        from .models import ExtensionArchivo

        for nombre, senal in (("save", post_save), ("delete", post_delete)):
            senal.connect(
                _olvidar_extensiones,
                sender=ExtensionArchivo,
                dispatch_uid=f"cuentas.limpiar_cache_de_extensiones.{nombre}",
            )

        # Rastro de los cambios de plazo de una actividad. Dos señales porque el
        # valor anterior solo se puede leer antes del guardado, y la fila solo
        # debe escribirse si el guardado llegó a ocurrir.
        from django.db.models.signals import pre_save

        from contenido.models import Actividades

        pre_save.connect(
            _recordar_plazo_anterior,
            sender=Actividades,
            dispatch_uid="cuentas.recordar_plazo_anterior",
        )
        post_save.connect(
            _registrar_ajuste_de_plazo,
            sender=Actividades,
            dispatch_uid="cuentas.registrar_ajuste_de_plazo",
        )
