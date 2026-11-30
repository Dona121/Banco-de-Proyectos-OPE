"""Vistas de la aplicación web de negocio (MVT)."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from django.contrib.contenttypes.models import ContentType

from contenido.models import (
    Actividades,
    ActividadEntrega,
    Documentos,
    Proyectos,
    Revisiones,
)
from cuentas.decorators import rol_requerido
from cuentas.models import AdjuntoDeRevision
from cuentas.subidas import confirmar_subida, firmar_subida, url_de_descarga
from cuentas.validadores import validar_extension
from cuentas.mixins import (
    DirectorRequeridoMixin,
    GestionRequeridoMixin,
    ModuloProyectosRequeridoMixin,
)
from cuentas.roles import (
    COORDINADOR,
    DIRECTOR,
    ROLES_MODULO,
    es_consulta,
    es_coordinador,
    es_director,
    es_formulador,
)

from . import metrics, selectors, services
from .reports import excel as report_excel
from .reports import pdf as report_pdf
from .reports import queries as report_queries
from .reports.forms import ReporteAvanceForm, ReporteFormuladosForm
from .forms import (
    ActividadEditForm,
    ActividadForm,
    DocumentoForm,
    EntregaForm,
    ProyectoForm,
    RevisionForm,
    SubactividadForm,
)

Estado = Actividades.EstadoActividad


# =========================================================================== #
# Dashboard (indicadores por rol)
# =========================================================================== #
class DashboardView(LoginRequiredMixin, TemplateView):
    """Panel de inicio, con indicadores según el rol.

    Es la pantalla de entrada común (el login de TODOS los roles aterriza aquí),
    así que no lleva mixin de dominio: ponérselo dejaría fuera a los roles de
    cuentas de cobro. En su lugar, a quien solo pertenece a ese módulo se le
    manda a su bandeja.
    """

    def get(self, request, *args, **kwargs):
        if self._rol() == "generico":
            # Import diferido: no acoplar los dominios al importar (mismo motivo
            # que en `metrics.consulta`).
            from cuentas_de_cobro.roles import usa_modulo

            if usa_modulo(request.user):
                return redirect("cuentas_cobro:bandeja")
        return super().get(request, *args, **kwargs)

    def _rol(self):
        user = self.request.user
        # Prioridad: Director > Coordinador > Formulador (superuser = Director).
        if es_director(user):
            return "director"
        if es_coordinador(user):
            return "coordinador"
        if es_formulador(user):
            return "formulador"
        if es_consulta(user):
            return "consulta"
        return "generico"

    def get_template_names(self):
        return [f"web/dashboard/{self._rol()}.html"]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["breadcrumbs"] = [("Inicio", None)]
        rol = self._rol()
        constructor = {
            "director": metrics.director,
            "coordinador": metrics.coordinador,
            "formulador": metrics.formulador,
            "consulta": metrics.consulta,
        }.get(rol)
        if constructor:
            ctx.update(constructor(self.request.user))
        return ctx


# =========================================================================== #
# Proyectos
# =========================================================================== #
class ProyectoListView(ModuloProyectosRequeridoMixin, ListView):
    template_name = "web/proyectos/lista.html"
    context_object_name = "proyectos"
    paginate_by = 12

    # Parámetro de la querystring → campo por el que filtra.
    FILTROS = {
        "director": "creador_por_id",
        "coordinador": "asignado_a_id",
        "formulador": "actividades__asignado_a_id",
    }

    def get_queryset(self):
        qs = selectors.proyectos_visibles(self.request.user)
        self.filtros = {}
        for parametro, campo in self.FILTROS.items():
            # Los ids llegan de la querystring: filtrar por algo que no sea un
            # número hace que el ORM lance ValueError y la página responda 500.
            valor = self.request.GET.get(parametro, "").strip()
            self.filtros[parametro] = valor if valor.isdigit() else ""
            if self.filtros[parametro]:
                qs = qs.filter(**{campo: self.filtros[parametro]})
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(nombre__icontains=q)
        # `distinct` por el filtro de formulador, que entra por las actividades y
        # repetiría el proyecto una vez por actividad suya.
        # El orden se deja por fecha de creación a propósito: el resumen de la
        # tarjeta dice si hubo movimiento, pero no reordena la lista.
        return selectors.con_seguimiento(qs).distinct().order_by("-fecha_creacion")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["q"] = self.request.GET.get("q", "")
        ctx["filtros"] = self.filtros
        ctx.update(selectors.opciones_de_filtro(self.request.user))
        ctx["breadcrumbs"] = [("Proyectos", None)]
        return ctx


class ProyectoDetailView(ModuloProyectosRequeridoMixin, DetailView):
    template_name = "web/proyectos/detalle.html"
    context_object_name = "proyecto"

    def get_queryset(self):
        return selectors.proyectos_visibles(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        proyecto = self.object
        ctx["actividades"] = (
            selectors.actividades_visibles(self.request.user)
            .filter(proyecto=proyecto)
            .order_by("fecha_vencimiento")
        )
        ctx["puede_crear_actividad"] = (
            self.request.user.is_superuser
            or es_director(self.request.user)
            or (
                es_coordinador(self.request.user)
                and proyecto.asignado_a_id == self.request.user.id
            )
        )
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            (proyecto.nombre, None),
        ]
        return ctx


class ProyectoCreateView(DirectorRequeridoMixin, CreateView):
    template_name = "web/proyectos/form.html"
    form_class = ProyectoForm

    def form_valid(self, form):
        form.instance.creador_por = self.request.user
        messages.success(self.request, "Proyecto creado correctamente.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("web:proyecto_detalle", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["titulo"] = "Nuevo proyecto"
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            ("Nuevo", None),
        ]
        return ctx


class ProyectoUpdateView(DirectorRequeridoMixin, UpdateView):
    template_name = "web/proyectos/form.html"
    form_class = ProyectoForm

    def get_queryset(self):
        # Solo proyectos creados por el director (o superuser).
        return selectors.proyectos_visibles(self.request.user)

    def form_valid(self, form):
        messages.success(self.request, "Proyecto actualizado.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("web:proyecto_detalle", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["titulo"] = "Editar proyecto"
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            (self.object.nombre, reverse("web:proyecto_detalle", args=[self.object.pk])),
            ("Editar", None),
        ]
        return ctx


# =========================================================================== #
# Actividades
# =========================================================================== #
class ActividadListView(ModuloProyectosRequeridoMixin, ListView):
    template_name = "web/actividades/lista.html"
    context_object_name = "actividades"
    paginate_by = 15

    def get_queryset(self):
        qs = selectors.actividades_visibles(self.request.user)
        estado = self.request.GET.get("estado", "")
        q = self.request.GET.get("q", "").strip()
        # El id llega de la querystring: si no es un número, filtrar por él hace
        # que el ORM lance ValueError y la página responda 500.
        proyecto = self.request.GET.get("proyecto", "").strip()
        self.proyecto_sel = proyecto if proyecto.isdigit() else ""
        if estado:
            qs = qs.filter(estado=estado)
        if self.proyecto_sel:
            qs = qs.filter(proyecto_id=self.proyecto_sel)
        if q:
            qs = qs.filter(Q(nombre__icontains=q) | Q(proyecto__nombre__icontains=q))
        return qs.order_by("fecha_vencimiento")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["estados"] = Estado.choices
        ctx["estado_sel"] = self.request.GET.get("estado", "")
        ctx["q"] = self.request.GET.get("q", "")
        ctx["proyectos"] = selectors.proyectos_visibles(self.request.user)
        ctx["proyecto_sel"] = self.proyecto_sel
        ctx["ahora"] = timezone.now()
        ctx["breadcrumbs"] = [("Actividades", None)]
        return ctx


class ActividadDetailView(ModuloProyectosRequeridoMixin, DetailView):
    template_name = "web/actividades/detalle.html"
    context_object_name = "actividad"

    def get_queryset(self):
        return selectors.actividades_visibles(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        actividad = self.object
        user = self.request.user
        ctx["subactividades"] = actividad.subactividades_set.order_by("id")
        entregas = (
            actividad.actividadentrega_set
            .select_related("usuario")
            .prefetch_related("documentos_set")
            .order_by("-numero_version")
        )
        ctx["entregas"] = entregas
        # Línea de tiempo combinada (entregas + revisiones).
        eventos = []
        for e in entregas:
            eventos.append({"tipo": "entrega", "obj": e, "fecha": e.fecha_creacion})
            rev = getattr(e, "revisiones", None) if hasattr(e, "revisiones") else None
            if rev:
                eventos.append({"tipo": "revision", "obj": rev, "fecha": rev.fecha_creacion})
        ctx["timeline"] = sorted(eventos, key=lambda x: x["fecha"], reverse=True)
        ctx["puede_entregar"] = selectors.puede_crear_entrega(user, actividad)
        ctx["puede_gestionar"] = (
            es_coordinador(user) and actividad.proyecto.asignado_a_id == user.id
        ) or user.is_superuser
        ctx["puede_editar"] = selectors.puede_editar_actividad(user, actividad)
        # Historia de los cambios de plazo: la ven todos los involucrados, que
        # son exactamente los que `actividades_visibles` deja llegar aquí.
        ctx["ajustes"] = selectors.ajustes_de_plazo(actividad)
        ctx["subactividad_form"] = SubactividadForm()
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            (actividad.proyecto.nombre,
             reverse("web:proyecto_detalle", args=[actividad.proyecto_id])),
            (actividad.nombre, None),
        ]
        return ctx


class ActividadCreateView(GestionRequeridoMixin, CreateView):
    """Crear/asignar actividad dentro de un proyecto.

    La crea el coordinador del proyecto o el director (dueño del proyecto). El
    alcance de `proyectos_visibles` ya limita cada rol a sus propios proyectos.
    """

    template_name = "web/actividades/form.html"
    form_class = ActividadForm
    roles_permitidos = (DIRECTOR, COORDINADOR)

    def dispatch(self, request, *args, **kwargs):
        # Sin sesión no se resuelve nada: el mixin de abajo lleva al login.
        # Si se resolviera antes, un visitante anónimo recibiría un 404
        # ("no existe") en vez de la pantalla de entrada, porque los
        # selectores no le devuelven ningún objeto.
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.proyecto = get_object_or_404(
            selectors.proyectos_visibles(request.user), pk=kwargs["proyecto_pk"]
        )
        if not (
            request.user.is_superuser
            or es_director(request.user)
            or self.proyecto.asignado_a_id == request.user.id
        ):
            raise PermissionDenied(
                "Solo el director o el coordinador del proyecto crea actividades."
            )
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.proyecto = self.proyecto
        form.instance.asignado_por = self.request.user
        form.instance.estado = Estado.PENDIENTE
        try:
            form.instance.full_clean()
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(self.request, "Actividad creada y asignada.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("web:actividad_detalle", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["titulo"] = "Nueva actividad"
        ctx["proyecto"] = self.proyecto
        ctx["boton"] = "Crear actividad"
        ctx["cancelar_url"] = reverse("web:proyecto_detalle", args=[self.proyecto.pk])
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            (self.proyecto.nombre,
             reverse("web:proyecto_detalle", args=[self.proyecto.pk])),
            ("Nueva actividad", None),
        ]
        return ctx


class ActividadUpdateView(GestionRequeridoMixin, UpdateView):
    """Editar el nombre y las fechas de una actividad.

    Solo el director o el coordinador que la creó (``asignado_por``). No cambia el
    ejecutor ni el estado, así que no altera el flujo de entregas/revisiones.
    """

    template_name = "web/actividades/form.html"
    form_class = ActividadEditForm
    roles_permitidos = (DIRECTOR, COORDINADOR)

    def get_queryset(self):
        return selectors.actividades_visibles(self.request.user)

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        if not selectors.puede_editar_actividad(self.request.user, obj):
            raise PermissionDenied("Solo quien creó la actividad puede editarla.")
        return obj

    def form_valid(self, form):
        # Antes de guardar, para que el rastro del cambio de plazo sepa quién
        # lo hizo: la señal que lo escribe no ve la petición.
        services.registrar_quien_ajusta(form.instance, self.request.user)
        messages.success(self.request, "Actividad actualizada.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("web:actividad_detalle", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["titulo"] = "Editar actividad"
        ctx["proyecto"] = self.object.proyecto
        ctx["boton"] = "Guardar cambios"
        ctx["cancelar_url"] = reverse("web:actividad_detalle", args=[self.object.pk])
        ctx["breadcrumbs"] = [
            ("Proyectos", reverse("web:proyectos")),
            (self.object.proyecto.nombre,
             reverse("web:proyecto_detalle", args=[self.object.proyecto_id])),
            (self.object.nombre,
             reverse("web:actividad_detalle", args=[self.object.pk])),
            ("Editar", None),
        ]
        return ctx


class SubactividadCreateView(GestionRequeridoMixin, View):
    """Alta rápida de subactividad desde el detalle de la actividad."""

    roles_permitidos = (COORDINADOR,)

    def post(self, request, actividad_pk):
        actividad = get_object_or_404(
            selectors.actividades_visibles(request.user), pk=actividad_pk
        )
        if not request.user.is_superuser and actividad.proyecto.asignado_a_id != request.user.id:
            raise PermissionDenied()
        form = SubactividadForm(request.POST)
        if form.is_valid():
            sub = form.save(commit=False)
            sub.actividad = actividad
            sub.save()
            messages.success(request, "Subactividad agregada.")
        else:
            messages.error(request, "No se pudo agregar la subactividad.")
        return redirect("web:actividad_detalle", pk=actividad.pk)


# =========================================================================== #
# Entregas
# =========================================================================== #
class EntregaCreateView(ModuloProyectosRequeridoMixin, FormView):
    """El formulador registra una nueva entrega (versión) de su actividad."""

    template_name = "web/entregas/form.html"
    form_class = EntregaForm

    def dispatch(self, request, *args, **kwargs):
        # Sin sesión no se resuelve nada: el mixin de abajo lleva al login.
        # Si se resolviera antes, un visitante anónimo recibiría un 404
        # ("no existe") en vez de la pantalla de entrada, porque los
        # selectores no le devuelven ningún objeto.
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.actividad = get_object_or_404(
            selectors.actividades_visibles(request.user), pk=kwargs["actividad_pk"]
        )
        if not selectors.puede_crear_entrega(request.user, self.actividad):
            raise PermissionDenied(
                "No puedes registrar entregas para esta actividad."
            )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            entrega = services.crear_entrega(
                self.actividad, self.request.user, form.cleaned_data["comentario"]
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Entrega v{entrega.numero_version} registrada. "
            "Ahora puedes adjuntar documentos.",
        )
        return redirect("web:entrega_detalle", pk=entrega.pk)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["titulo"] = "Nueva entrega"
        ctx["actividad"] = self.actividad
        ctx["breadcrumbs"] = [
            ("Actividades", reverse("web:actividades")),
            (self.actividad.nombre,
             reverse("web:actividad_detalle", args=[self.actividad.pk])),
            ("Nueva entrega", None),
        ]
        return ctx


class EntregaDetailView(ModuloProyectosRequeridoMixin, DetailView):
    template_name = "web/entregas/detalle.html"
    context_object_name = "entrega"

    def get_queryset(self):
        return selectors.entregas_visibles(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        entrega = self.object
        user = self.request.user
        ctx["documentos"] = entrega.documentos_set.order_by("nombre")
        ctx["revision"] = getattr(entrega, "revisiones", None) if hasattr(
            entrega, "revisiones"
        ) else None
        # Documenta el ejecutor (quien hizo la entrega), sea formulador o
        # coordinador; nunca el revisor.
        ctx["es_borrador"] = not selectors.entrega_enviada(entrega)
        ctx["puede_documentar"] = selectors.puede_documentar(user, entrega)
        ctx["puede_realizar"] = selectors.puede_realizar_entrega(user, entrega)
        ctx["puede_revisar"] = selectors.puede_revisar(user, entrega)
        # Soportes que adjunta quien revisa. Opcionales, y visibles para quien
        # entregó: son las observaciones dirigidas a él.
        ctx["puede_adjuntar_revision"] = selectors.puede_adjuntar_en_revision(
            user, entrega
        )
        ctx["adjuntos_revision"] = [
            {
                "adjunto": a,
                "puede_quitar": selectors.puede_quitar_adjunto_de_revision(
                    user, a, entrega
                ),
            }
            for a in AdjuntoDeRevision.de(entrega)
        ]
        ctx["documento_form"] = DocumentoForm()
        ctx["revision_form"] = RevisionForm()
        ctx["breadcrumbs"] = [
            ("Actividades", reverse("web:actividades")),
            (entrega.actividad.nombre,
             reverse("web:actividad_detalle", args=[entrega.actividad_id])),
            (f"Entrega v{entrega.numero_version}", None),
        ]
        return ctx


class EntregaRealizarView(ModuloProyectosRequeridoMixin, View):
    """Envía la entrega a revisión: el momento de cierre que faltaba.

    Hasta aquí la versión es un borrador que solo ve su autor; a partir de aquí
    el paquete queda congelado y la actividad pasa a En revisión.
    """

    def post(self, request, pk):
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=pk
        )
        try:
            services.realizar_entrega(entrega, request.user)
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
        else:
            messages.success(
                request,
                f"Entrega v{entrega.numero_version} realizada. "
                "Queda en revisión y ya no admite cambios.",
            )
        return redirect("web:entrega_detalle", pk=entrega.pk)


class DocumentoCreateView(ModuloProyectosRequeridoMixin, View):
    """Adjunta un documento a una entrega (formulador dueño de la entrega)."""

    def post(self, request, entrega_pk):
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=entrega_pk
        )
        if not selectors.puede_documentar(request.user, entrega):
            raise PermissionDenied()
        form = DocumentoForm(request.POST, request.FILES)
        if form.is_valid():
            doc = form.save(commit=False)
            doc.actividad_entrega = entrega
            doc.save()
            messages.success(request, "Documento adjuntado.")
        else:
            messages.error(request, "Revisa el archivo y el nombre del documento.")
        return redirect("web:entrega_detalle", pk=entrega.pk)


# =========================================================================== #
# Revisiones
# =========================================================================== #
# =========================================================================== #
# Subida directa al bucket (con porcentaje de avance)
# =========================================================================== #
# El archivo no pasa por el servidor; el por qué y el flujo completo están en
# `cuentas/subidas.py`. Aquí solo el permiso y el registro.
PREFIJO_DOCUMENTOS = "documentos/%Y/%m/"


class _SubidaEntregaMixin(ModuloProyectosRequeridoMixin, View):
    """Base de los dos pasos: misma entrega, mismo permiso."""

    def entrega_permitida(self, request, entrega_pk):
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=entrega_pk
        )
        # El mismo criterio que `DocumentoCreateView`: documenta el ejecutor de
        # la entrega, y solo mientras siga siendo un borrador. Comprobarlo aquí
        # es lo que de verdad cierra la subida: esconder el botón en la
        # plantilla no impide un POST directo a estos dos endpoints.
        if not selectors.puede_documentar(request.user, entrega):
            raise PermissionDenied(
                "Esta entrega ya se realizó y no admite más documentos."
            )
        return entrega


class SubidaFirmarView(_SubidaEntregaMixin):
    def post(self, request, entrega_pk):
        entrega = self.entrega_permitida(request, entrega_pk)
        try:
            nombre = (request.POST.get("nombre_documento") or "").strip()
            if not nombre:
                raise ValidationError("Escribe el nombre del documento.")
            archivo = request.POST.get("nombre", "")
            validar_extension(archivo)
            datos = firmar_subida(
                prefijo=PREFIJO_DOCUMENTOS,
                nombre_archivo=archivo,
                content_type=request.POST.get("content_type")
                or "application/octet-stream",
                contexto={"entrega": entrega.pk},
            )
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        return JsonResponse(datos)


class SubidaConfirmarView(_SubidaEntregaMixin):
    def post(self, request, entrega_pk):
        entrega = self.entrega_permitida(request, entrega_pk)
        try:
            datos = confirmar_subida(request.POST.get("token", ""))
            if datos.get("entrega") != entrega.pk:
                raise ValidationError("La confirmación no corresponde a esta entrega.")
            nombre = (request.POST.get("nombre_documento") or "").strip()
            if not nombre:
                raise ValidationError("Escribe el nombre del documento.")
            documento = Documentos(actividad_entrega=entrega, nombre=nombre)
            # Solo se guarda la ruta: el navegador ya subió el archivo al bucket.
            documento.archivo.name = datos["clave"]
            documento.save()
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        messages.success(request, "Documento adjuntado.")
        return JsonResponse({"ok": True})


class _AdjuntoRevisionMixin(ModuloProyectosRequeridoMixin, View):
    """Base de la subida de soportes de revisión: misma entrega, mismo permiso."""

    PREFIJO = "revisiones/%Y/%m/"

    def entrega_revisable(self, request, entrega_pk):
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=entrega_pk
        )
        if not selectors.puede_adjuntar_en_revision(request.user, entrega):
            raise PermissionDenied(
                "Solo quien revisa esta entrega puede adjuntar soportes."
            )
        return entrega


class AdjuntoRevisionFirmarView(_AdjuntoRevisionMixin):
    def post(self, request, entrega_pk):
        entrega = self.entrega_revisable(request, entrega_pk)
        try:
            nombre = (request.POST.get("nombre_documento") or "").strip()
            if not nombre:
                raise ValidationError("Escribe el nombre del documento.")
            archivo = request.POST.get("nombre", "")
            validar_extension(archivo)
            datos = firmar_subida(
                prefijo=self.PREFIJO,
                nombre_archivo=archivo,
                content_type=request.POST.get("content_type")
                or "application/octet-stream",
                contexto={"entrega": entrega.pk, "destino": "adjunto_revision"},
            )
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        return JsonResponse(datos)


class AdjuntoRevisionConfirmarView(_AdjuntoRevisionMixin):
    def post(self, request, entrega_pk):
        entrega = self.entrega_revisable(request, entrega_pk)
        try:
            datos = confirmar_subida(request.POST.get("token", ""))
            if (datos.get("entrega") != entrega.pk
                    or datos.get("destino") != "adjunto_revision"):
                raise ValidationError("La confirmación no corresponde a esta entrega.")
            nombre = (request.POST.get("nombre_documento") or "").strip()
            if not nombre:
                raise ValidationError("Escribe el nombre del documento.")
            AdjuntoDeRevision.objects.create(
                content_type=ContentType.objects.get_for_model(ActividadEntrega),
                object_id=entrega.pk, usuario=request.user,
                nombre=nombre, archivo=datos["clave"],
            )
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        messages.success(request, "Soporte adjuntado.")
        return JsonResponse({"ok": True})


class AdjuntoRevisionEliminarView(ModuloProyectosRequeridoMixin, View):
    """Quita un soporte propio, mientras la revisión no esté registrada."""

    def post(self, request, pk):
        adjunto = get_object_or_404(
            AdjuntoDeRevision.objects.filter(
                content_type=ContentType.objects.get_for_model(ActividadEntrega)
            ),
            pk=pk,
        )
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=adjunto.object_id
        )
        if not selectors.puede_quitar_adjunto_de_revision(
            request.user, adjunto, entrega
        ):
            raise PermissionDenied()
        nombre = adjunto.nombre
        adjunto.delete()   # el archivo se va con la fila (post_delete)
        messages.success(request, f"Se quitó «{nombre}».")
        return redirect("web:entrega_detalle", pk=entrega.pk)


class AdjuntoRevisionDescargarView(ModuloProyectosRequeridoMixin, View):
    """Descarga un soporte de revisión con su nombre legible."""

    def get(self, request, pk):
        adjunto = get_object_or_404(
            AdjuntoDeRevision.objects.filter(
                content_type=ContentType.objects.get_for_model(ActividadEntrega)
            ),
            pk=pk,
        )
        # El alcance lo da la entrega: quien no la ve, no baja su soporte.
        get_object_or_404(
            selectors.entregas_visibles(request.user), pk=adjunto.object_id
        )
        extension = (adjunto.archivo.name or "").rsplit(".", 1)
        nombre = adjunto.nombre
        if len(extension) == 2:
            nombre = f"{nombre}.{extension[1]}"
        try:
            return redirect(url_de_descarga(adjunto.archivo, nombre))
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("web:entrega_detalle", pk=adjunto.object_id)


class DocumentoEliminarView(ModuloProyectosRequeridoMixin, View):
    """Quita un documento adjunto de una entrega, y su archivo del bucket.

    Mismo criterio que para adjuntarlo: lo hace quien hizo la entrega, mientras
    la actividad no esté aprobada. Una actividad aprobada cierra el expediente, y
    los documentos que respaldan esa aprobación no se tocan.
    """

    def post(self, request, pk):
        documento = get_object_or_404(
            Documentos.objects.select_related("actividad_entrega__actividad"), pk=pk
        )
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user),
            pk=documento.actividad_entrega_id,
        )
        if not selectors.puede_documentar(request.user, entrega):
            raise PermissionDenied()
        nombre, archivo = documento.nombre, documento.archivo
        documento.delete()
        # Tras confirmar: si falla el borrado del archivo, lo que queda es un
        # objeto huérfano, no una fila apuntando a algo que ya no está.
        transaction.on_commit(lambda: archivo.delete(save=False))
        messages.success(request, f"Se quitó «{nombre}».")
        return redirect("web:entrega_detalle", pk=entrega.pk)


class DescargaDocumentoView(ModuloProyectosRequeridoMixin, View):
    """Descarga un documento de una entrega con su nombre legible.

    Pasa por el servidor para comprobar que la entrega es visible para quien
    descarga, y para que el archivo baje con el nombre que le puso el usuario en
    vez de la clave con que quedó guardado.
    """

    def get(self, request, pk):
        documento = get_object_or_404(
            Documentos.objects.select_related("actividad_entrega__actividad"), pk=pk
        )
        get_object_or_404(
            selectors.entregas_visibles(request.user),
            pk=documento.actividad_entrega_id,
        )
        extension = (documento.archivo.name or "").rsplit(".", 1)
        nombre = documento.nombre
        if len(extension) == 2:
            nombre = f"{nombre}.{extension[1]}"
        try:
            return redirect(url_de_descarga(documento.archivo, nombre))
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return redirect("web:entrega_detalle", pk=documento.actividad_entrega_id)


class RevisionCreateView(ModuloProyectosRequeridoMixin, View):
    """Aprueba o solicita ajustes sobre una entrega. Quién revisa lo decide
    ``selectors.responsable_revision`` (coordinador del proyecto para el trabajo
    de un formulador; director del proyecto para el de un coordinador)."""

    def post(self, request, entrega_pk):
        entrega = get_object_or_404(
            selectors.entregas_visibles(request.user), pk=entrega_pk
        )
        if not selectors.puede_revisar(request.user, entrega):
            raise PermissionDenied("No puedes revisar esta entrega.")
        form = RevisionForm(request.POST)
        if form.is_valid():
            try:
                services.registrar_revision(
                    entrega,
                    request.user,
                    form.cleaned_data["resultado"],
                    form.cleaned_data["comentario"],
                )
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
                return redirect("web:entrega_detalle", pk=entrega.pk)
            messages.success(request, "Revisión registrada.")
        else:
            messages.error(request, "Completa el resultado y las observaciones.")
        return redirect("web:entrega_detalle", pk=entrega.pk)


# =========================================================================== #
# Reportes
# =========================================================================== #
class ReportesIndexView(ModuloProyectosRequeridoMixin, TemplateView):
    """Página de Reportes con los formularios de filtros."""

    template_name = "web/reportes/index.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form_formulados"] = ReporteFormuladosForm(self.request.user)
        ctx["form_avance"] = ReporteAvanceForm(self.request.user)
        ctx["breadcrumbs"] = [("Reportes", None)]
        return ctx


def _filtros_validos(form, request):
    """Filtros limpios del formulario, o None si el usuario envió algo inválido.

    Un filtro mal formado (una fecha que no es fecha, un proyecto que no existe)
    se descartaba en silencio y salía el reporte COMPLETO, que es justo lo que no
    se pidió y encima pasa desapercibido. Mejor devolver a la página de reportes
    con el motivo.
    """
    if not request.GET:
        return {}  # sin filtros: el reporte completo es lo que se espera
    if form.is_valid():
        return form.cleaned_data
    errores = "; ".join(
        f"{form.fields[campo].label or campo}: {' '.join(msgs)}"
        for campo, msgs in form.errors.items()
        if campo in form.fields
    )
    messages.error(
        request,
        f"No se generó el reporte porque hay filtros inválidos. {errores}".strip(),
    )
    return None


@rol_requerido(*ROLES_MODULO)
def reporte_formulados_excel(request):
    """Genera bajo demanda el .xlsx de Proyectos Formulados."""
    form = ReporteFormuladosForm(request.user, request.GET or None)
    f = _filtros_validos(form, request)
    if f is None:
        return redirect("web:reportes")
    filas = report_queries.proyectos_formulados(
        request.user,
        proyecto=f.get("proyecto"), responsable=f.get("responsable"),
        desde=f.get("desde"), hasta=f.get("hasta"),
    )
    contenido = report_excel.proyectos_formulados_xlsx(
        filas,
        generado_por=request.user.get_full_name() or request.user.username,
        generado_en=timezone.localtime(),
    )
    resp = HttpResponse(
        contenido,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = (
        f'attachment; filename="proyectos_formulados_{timezone.now():%Y%m%d}.xlsx"'
    )
    return resp


@rol_requerido(*ROLES_MODULO)
def reporte_avance_pdf(request):
    """Genera bajo demanda el PDF de Avance por Proyecto."""
    form = ReporteAvanceForm(request.user, request.GET or None)
    f = _filtros_validos(form, request)
    if f is None:
        return redirect("web:reportes")
    data = report_queries.avance_por_proyecto(
        request.user,
        proyecto=f.get("proyecto"), responsable=f.get("responsable"),
        desde=f.get("desde"), hasta=f.get("hasta"), estados=f.get("estados"),
    )
    contenido = report_pdf.avance_pdf(
        data,
        generado_por=request.user.get_full_name() or request.user.username,
        generado_en=timezone.localtime(),
    )
    resp = HttpResponse(contenido, content_type="application/pdf")
    resp["Content-Disposition"] = (
        f'attachment; filename="avance_por_proyecto_{timezone.now():%Y%m%d}.pdf"'
    )
    return resp
