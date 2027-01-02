import io
import os
from uuid import UUID

from adrf import viewsets
from adrf.generics import GenericAPIView
from asgiref.sync import sync_to_async
from django.db.models import Count
from django.db.models import ProtectedError
from django.db.models import Q
from django.http import FileResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.family import model_family_ids
from at_ontology.apps.ontology_model.family import ontology_model_ids
from at_ontology.apps.ontology_model.models import ConstraintDefinition
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology.apps.ontology_api.exceptions import Conflict
from at_ontology.apps.ontology_api.export_service import export_ontology_model_sync
from at_ontology.apps.ontology_api.export_service import export_ontology_sync
from at_ontology.apps.ontology_api.import_service import import_model_upload
from at_ontology.apps.ontology_api.import_service import import_ontology_upload
from at_ontology.apps.ontology_api.permissions import check_ontology_write
from at_ontology.apps.ontology_api.permissions import get_accessible_ontology
from at_ontology.apps.ontology_api.permissions import ontologies_queryset_for_user
from at_ontology.apps.ontology_api.permissions import require_superuser
from at_ontology.apps.ontology_api.serializers import ConstraintSerializer
from at_ontology.apps.ontology_api.serializers import DataTypeSerializer
from at_ontology.apps.ontology_api.serializers import MeSerializer
from at_ontology.apps.ontology_api.serializers import OntologyModelSerializer
from at_ontology.apps.ontology_api.serializers import OntologySerializer
from at_ontology.apps.ontology_api.serializers import RelationshipArtifactSerializer
from at_ontology.apps.ontology_api.serializers import RelationshipPropertySerializer
from at_ontology.apps.ontology_api.serializers import RelationshipSerializer
from at_ontology.apps.ontology_api.serializers import RelationshipTypeArtifactSerializer
from at_ontology.apps.ontology_api.serializers import RelationshipTypePropertySerializer
from at_ontology.apps.ontology_api.serializers import RelationshipTypeSerializer
from at_ontology.apps.ontology_api.serializers import VertexArtifactSerializer
from at_ontology.apps.ontology_api.serializers import VertexPropertySerializer
from at_ontology.apps.ontology_api.serializers import VertexSerializer
from at_ontology.apps.ontology_api.serializers import VertexTypeArtifactSerializer
from at_ontology.apps.ontology_api.serializers import VertexTypePropertySerializer
from at_ontology.apps.ontology_api.serializers import VertexTypeSerializer
from at_ontology.utils.authentication import get_is_superuser
from at_ontology.utils.authentication import get_user_id
from at_ontology.utils.mixins import ComponentMixin


def _apply_search(qs, search: str):
    return qs.filter(
        Q(name__icontains=search) | Q(label__icontains=search) | Q(description__icontains=search)
    )


def _filter_by_uuid(qs, params, param_name: str, field_name: str | None = None):
    raw = params.get(param_name)
    if not raw:
        return qs
    try:
        value = UUID(str(raw))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError({param_name: "Некорректный UUID"}) from exc
    return qs.filter(**{field_name or f"{param_name}_id": value})


_TRUE_VALUES = {"1", "true", "yes"}
_FALSE_VALUES = {"0", "false", "no"}


async def _apply_model_family_filters(qs, request, params):
    raw_ontology_model = params.get("ontology_model")
    raw_include_imports = params.get("include_imports")
    include_imports = False
    if raw_include_imports not in (None, ""):
        normalized = str(raw_include_imports).strip().lower()
        if normalized in _TRUE_VALUES:
            include_imports = True
        elif normalized in _FALSE_VALUES:
            include_imports = False
        else:
            raise ValidationError({"include_imports": "Ожидается логическое значение"})
    if include_imports and not raw_ontology_model:
        raise ValidationError(
            {"include_imports": "Параметр требует ontology_model"}
        )

    if raw_ontology_model:
        try:
            model_id = UUID(str(raw_ontology_model))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError({"ontology_model": "Некорректный UUID"}) from exc
        if include_imports:
            qs = qs.filter(
                ontology_model_id__in=await model_family_ids(model_id)
            )
        else:
            qs = qs.filter(ontology_model_id=model_id)

    raw_ontology = params.get("ontology")
    if raw_ontology:
        try:
            ontology_id = UUID(str(raw_ontology))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError({"ontology": "Некорректный UUID"}) from exc
        ontology = await get_accessible_ontology(
            ontology_id, get_user_id(request)
        )
        qs = qs.filter(
            ontology_model_id__in=await ontology_model_ids(ontology.id)
        )
    return qs


class MeView(GenericAPIView):
    serializer_class = MeSerializer

    async def get(self, request):
        user = request.user
        user_id = get_user_id(request)
        return Response(
            {
                "id": user_id,
                "username": getattr(user, "username", None) if user_id is not None else None,
                "is_superuser": get_is_superuser(request),
            }
        )


class FileResponseMixin:
    def finalize_response(self, request, response, *args, **kwargs):
        if isinstance(response, FileResponse):
            return response
        return super().finalize_response(request, response, *args, **kwargs)


def _artifact_file_response(content, path, fallback_name, mime_type):
    if content is None:
        raise NotFound("Содержимое артефакта не задано")
    filename = os.path.basename(str(path or fallback_name or "artifact")) or "artifact"
    return FileResponse(
        io.BytesIO(bytes(content)),
        as_attachment=True,
        filename=filename,
        content_type=mime_type or "application/octet-stream",
    )


class ModelAdminViewSet(FileResponseMixin, viewsets.ModelViewSet, ComponentMixin):
    component_name = "ATOntology"
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    async def acreate(self, request, *args, **kwargs):
        require_superuser(request.user)
        return await super().acreate(request, *args, **kwargs)

    async def aupdate(self, request, *args, **kwargs):
        require_superuser(request.user)
        return await super().aupdate(request, *args, **kwargs)

    async def adestroy(self, request, *args, **kwargs):
        require_superuser(request.user)
        return await super().adestroy(request, *args, **kwargs)

    async def perform_adestroy(self, instance):
        try:
            await instance.adelete()
        except ProtectedError as exc:
            raise Conflict("Невозможно удалить объект: на него ссылаются другие записи") from exc


class OntologyModelViewSet(ModelAdminViewSet):
    queryset = OntologyModel.objects.all().order_by("name", "id").prefetch_related("imports")
    serializer_class = OntologyModelSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        search = params.get("search")
        if search:
            qs = _apply_search(qs, search)
        raw_imports = []
        for value in params.getlist("imports"):
            raw_imports.extend(part.strip() for part in str(value).split(",") if part.strip())
        if raw_imports:
            import_ids = []
            for raw in raw_imports:
                try:
                    import_ids.append(UUID(str(raw)))
                except (ValueError, AttributeError, TypeError) as exc:
                    raise ValidationError({"imports": "Некорректный UUID"}) from exc
            qs = qs.filter(imports__id__in=import_ids).distinct()
        return qs

    @action(methods=["POST"], detail=False, url_path="import", parser_classes=[MultiPartParser])
    async def import_model(self, request):
        require_superuser(request.user)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise ValidationError({"file": "Файл обязателен"})
        model = await import_model_upload(uploaded)
        serializer = self.get_serializer(model)
        return Response(await serializer.adata, status=status.HTTP_201_CREATED)

    @action(methods=["GET"], detail=True, url_path="export")
    async def export(self, request, pk=None):
        instance = await self.aget_object()
        filename, content, content_type = await sync_to_async(
            export_ontology_model_sync, thread_sensitive=True
        )(instance.pk)
        return FileResponse(
            io.BytesIO(content),
            as_attachment=True,
            filename=filename,
            content_type=content_type,
        )

    async def perform_adestroy(self, instance):
        if await Ontology.objects.filter(imports=instance).aexists():
            raise Conflict("Модель импортируется онтологиями")
        if (
            await OntologyModel.objects.filter(imports=instance)
            .exclude(pk=instance.pk)
            .aexists()
        ):
            raise Conflict("Модель импортируется другими моделями")
        await super().perform_adestroy(instance)


class DataTypeViewSet(ModelAdminViewSet):
    queryset = DataType.objects.all().order_by("name", "id").select_related("ontology_model", "derived_from")
    serializer_class = DataTypeSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = await _apply_model_family_filters(qs, self.request, params)
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class VertexTypeViewSet(ModelAdminViewSet):
    queryset = VertexType.objects.all().order_by("name", "id").select_related("ontology_model", "derived_from")
    serializer_class = VertexTypeSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = await _apply_model_family_filters(qs, self.request, params)
        qs = _filter_by_uuid(qs, params, "derived_from", "derived_from_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class RelationshipTypeViewSet(ModelAdminViewSet):
    queryset = (
        RelationshipType.objects.all()
        .order_by("name", "id")
        .select_related("ontology_model", "derived_from")
        .prefetch_related("valid_source_types", "valid_target_types")
    )
    serializer_class = RelationshipTypeSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = await _apply_model_family_filters(qs, self.request, params)
        qs = _filter_by_uuid(qs, params, "derived_from", "derived_from_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class ConstraintViewSet(ModelAdminViewSet):
    queryset = ConstraintDefinition.objects.all().order_by("name", "id").select_related("data_type")
    serializer_class = ConstraintSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        qs = _filter_by_uuid(qs, self.request.query_params, "data_type", "data_type_id")
        return qs


class VertexTypePropertyViewSet(ModelAdminViewSet):
    queryset = VertexTypePropertyDefinition.objects.all().order_by("name", "id").select_related("vertex_type", "type")
    serializer_class = VertexTypePropertySerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "vertex_type", "vertex_type_id")
        qs = _filter_by_uuid(qs, params, "type", "type_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class RelationshipTypePropertyViewSet(ModelAdminViewSet):
    queryset = (
        RelationshipTypePropertyDefinition.objects.all()
        .order_by("name", "id")
        .select_related("relationship_type", "type")
    )
    serializer_class = RelationshipTypePropertySerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "relationship_type", "relationship_type_id")
        qs = _filter_by_uuid(qs, params, "type", "type_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class VertexTypeArtifactViewSet(ModelAdminViewSet):
    queryset = VertexTypeArtifactDefinition.objects.all().order_by("name", "id").select_related("vertex_type")
    serializer_class = VertexTypeArtifactSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "vertex_type", "vertex_type_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs

    @action(methods=["get"], detail=True, url_path="download")
    async def download(self, request, pk=None):
        instance = await self.aget_object()
        return _artifact_file_response(
            instance.default_content, instance.default_path, instance.name, instance.mime_type
        )


class RelationshipTypeArtifactViewSet(ModelAdminViewSet):
    queryset = (
        RelationshipTypeArtifactDefinition.objects.all().order_by("name", "id").select_related("relationship_type")
    )
    serializer_class = RelationshipTypeArtifactSerializer

    async def aget_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "relationship_type", "relationship_type_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs

    @action(methods=["get"], detail=True, url_path="download")
    async def download(self, request, pk=None):
        instance = await self.aget_object()
        return _artifact_file_response(
            instance.default_content, instance.default_path, instance.name, instance.mime_type
        )


class OntologyViewSet(FileResponseMixin, viewsets.ModelViewSet, ComponentMixin):
    component_name = "ATOntology"
    queryset = Ontology.objects.all().prefetch_related("imports")
    serializer_class = OntologySerializer
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    async def aget_queryset(self):
        user_id = get_user_id(self.request)
        qs = (
            Ontology.objects.filter(ontologies_queryset_for_user(user_id))
            .prefetch_related("imports")
            .order_by("name", "id")
        )
        params = self.request.query_params
        scope = params.get("scope")
        if scope == "public":
            qs = qs.filter(user_id__isnull=True)
        elif scope == "personal":
            if user_id is None:
                qs = qs.none()
            else:
                qs = qs.filter(user_id=user_id)
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs

    @action(methods=["POST"], detail=False, url_path="import", parser_classes=[MultiPartParser])
    async def import_ontology(self, request):
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise ValidationError({"file": "Файл обязателен"})
        user_id = get_user_id(request)
        raw_is_public = request.data.get("is_public")
        if raw_is_public is None:
            is_public = user_id is None
        elif isinstance(raw_is_public, bool):
            is_public = raw_is_public
        else:
            is_public = str(raw_is_public).lower() in ("1", "true", "yes", "on")
        if not is_public and user_id is None:
            raise NotAuthenticated("Требуется авторизация для импорта личной онтологии")
        ontology = await import_ontology_upload(uploaded, user_id=user_id, is_public=is_public)
        serializer = self.get_serializer(ontology)
        return Response(await serializer.adata, status=status.HTTP_201_CREATED)

    @action(methods=["GET"], detail=True, url_path="export")
    async def export(self, request, pk=None):
        instance = await self.aget_object()
        filename, content, content_type = await sync_to_async(
            export_ontology_sync, thread_sensitive=True
        )(instance.pk)
        return FileResponse(
            io.BytesIO(content),
            as_attachment=True,
            filename=filename,
            content_type=content_type,
        )


def _ontology_access_filter(prefix: str, user_id: int | None):
    if user_id is None:
        return Q(**{f"{prefix}__user_id__isnull": True})
    return Q(**{f"{prefix}__user_id__isnull": True}) | Q(**{f"{prefix}__user_id": user_id})


class OntologyChildViewSet(FileResponseMixin, viewsets.ModelViewSet, ComponentMixin):
    component_name = "ATOntology"
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]


class VertexViewSet(OntologyChildViewSet):
    queryset = Vertex.objects.all().order_by("name", "id").select_related("ontology", "type")
    serializer_class = VertexSerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "ontology", "ontology_id")
        qs = _filter_by_uuid(qs, params, "type", "type_id")
        if params.get("search"):
            qs = _apply_search(qs, params["search"])
        return qs


class RelationshipViewSet(OntologyChildViewSet):
    queryset = (
        Relationship.objects.all()
        .order_by("name", "id")
        .select_related("ontology", "type", "source", "target")
    )
    serializer_class = RelationshipSerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "ontology", "ontology_id")
        qs = _filter_by_uuid(qs, params, "type", "type_id")
        qs = _filter_by_uuid(qs, params, "source", "source_id")
        qs = _filter_by_uuid(qs, params, "target", "target_id")
        if params.get("search"):
            search = params["search"]
            qs = qs.filter(
                Q(name__icontains=search)
                | Q(label__icontains=search)
                | Q(description__icontains=search)
                | Q(source__name__icontains=search)
                | Q(source__label__icontains=search)
                | Q(target__name__icontains=search)
                | Q(target__label__icontains=search)
            )
        return qs

    @action(methods=["get"], detail=False, url_path="type-counts")
    async def type_counts(self, request):
        raw_ontology = request.query_params.get("ontology")
        if not raw_ontology:
            raise ValidationError({"detail": "Параметр ontology обязателен"})
        try:
            ontology_id = UUID(str(raw_ontology))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError({"detail": "Некорректный UUID"}) from exc
        user_id = get_user_id(request)
        await get_accessible_ontology(ontology_id, user_id)
        queryset = (
            Relationship.objects.filter(ontology_id=ontology_id)
            .values("type")
            .annotate(count=Count("id"))
            .order_by("-count", "type")
        )
        counts = []
        async for row in queryset:
            counts.append({"type": str(row["type"]), "count": row["count"]})
        return Response(counts)

    @action(methods=["delete"], detail=False, url_path="delete-by-type")
    async def delete_by_type(self, request):
        raw_ontology = request.query_params.get("ontology")
        raw_type = request.query_params.get("type")
        if not raw_ontology or not raw_type:
            raise ValidationError(
                {"detail": "Параметры ontology и type обязательны"}
            )
        try:
            ontology_id = UUID(str(raw_ontology))
            relationship_type_id = UUID(str(raw_type))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError({"detail": "Некорректный UUID"}) from exc
        user_id = get_user_id(request)
        ontology = await get_accessible_ontology(ontology_id, user_id)
        await check_ontology_write(ontology, user_id)
        queryset = Relationship.objects.filter(
            ontology_id=ontology.id, type_id=relationship_type_id
        )
        deleted = await queryset.acount()
        await queryset.adelete()
        return Response(
            {
                "ontology": str(ontology.id),
                "type": str(relationship_type_id),
                "deleted": deleted,
            }
        )


class VertexPropertyViewSet(OntologyChildViewSet):
    queryset = (
        VertexPropertyAssignment.objects.all()
        .select_related("vertex__ontology", "definition")
        .order_by("id")
    )
    serializer_class = VertexPropertySerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("vertex__ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "vertex", "vertex_id")
        qs = _filter_by_uuid(qs, params, "definition", "definition_id")
        return qs


class VertexArtifactViewSet(OntologyChildViewSet):
    queryset = (
        VertexArtifactAssignment.objects.all()
        .select_related("vertex__ontology", "definition")
        .order_by("id")
    )
    serializer_class = VertexArtifactSerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("vertex__ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "vertex", "vertex_id")
        qs = _filter_by_uuid(qs, params, "definition", "definition_id")
        return qs

    @action(methods=["get"], detail=True, url_path="download")
    async def download(self, request, pk=None):
        instance = await self.aget_object()
        return _artifact_file_response(
            instance.content,
            instance.path,
            instance.definition.name,
            getattr(instance.definition, "mime_type", None),
        )


class RelationshipPropertyViewSet(OntologyChildViewSet):
    queryset = (
        RelationshipPropertyAssignment.objects.all()
        .select_related("relationship__ontology", "definition")
        .order_by("id")
    )
    serializer_class = RelationshipPropertySerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("relationship__ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "relationship", "relationship_id")
        qs = _filter_by_uuid(qs, params, "definition", "definition_id")
        return qs


class RelationshipArtifactViewSet(OntologyChildViewSet):
    queryset = (
        RelationshipArtifactAssignment.objects.all()
        .select_related("relationship__ontology", "definition")
        .order_by("id")
    )
    serializer_class = RelationshipArtifactSerializer

    async def aget_queryset(self):
        qs = super().get_queryset().filter(
            _ontology_access_filter("relationship__ontology", get_user_id(self.request))
        )
        params = self.request.query_params
        qs = _filter_by_uuid(qs, params, "relationship", "relationship_id")
        qs = _filter_by_uuid(qs, params, "definition", "definition_id")
        return qs

    @action(methods=["get"], detail=True, url_path="download")
    async def download(self, request, pk=None):
        instance = await self.aget_object()
        return _artifact_file_response(
            instance.content,
            instance.path,
            instance.definition.name,
            getattr(instance.definition, "mime_type", None),
        )
