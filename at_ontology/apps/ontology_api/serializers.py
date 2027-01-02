from adrf import fields
from adrf import serializers
from asgiref.sync import sync_to_async
from adrf.relations import PrimaryKeyRelatedField
from django.db import transaction
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology_model.models import ConstraintDefinition
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_api.fields import AsyncUUIDField
from at_ontology.apps.ontology_api.validators import ensure_unique_name
from at_ontology.apps.ontology_api.validators import model_family_ids
from at_ontology.apps.ontology_api.validators import validate_constraint_data_value
from at_ontology.apps.ontology_api.imports_cascade import apply_model_imports_cascade
from at_ontology.apps.ontology_api.imports_cascade import apply_ontology_imports_cascade


class ValidatedModelSerializer(serializers.ModelSerializer):
    async def _validate(self, attrs, instance):
        pass

    async def acreate(self, validated_data):
        await self._validate(validated_data, None)
        return await super().acreate(validated_data)

    async def aupdate(self, instance, validated_data):
        await self._validate(validated_data, instance)
        return await super().aupdate(instance, validated_data)


class OntologyModelSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    imports = PrimaryKeyRelatedField(
        queryset=OntologyModel.objects.all(), many=True, required=False
    )

    class Meta:
        model = OntologyModel
        fields = ("id", "name", "label", "description", "imports")
        validators = []

    async def _validate(self, attrs, instance):
        name = attrs.get("name", instance.name if instance else None)
        await ensure_unique_name(OntologyModel, name, exclude_pk=instance.pk if instance else None)

    async def aupdate(self, instance, validated_data):
        await self._validate(validated_data, instance)
        import_ids = None
        if "imports" in validated_data:
            import_ids = [model.id for model in validated_data.pop("imports")]
        data = dict(validated_data)
        pk = await sync_to_async(_update_model_atomic, thread_sensitive=True)(
            instance.pk, data, import_ids
        )
        return await OntologyModel.objects.prefetch_related("imports").aget(pk=pk)


class DataTypeSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology_model = PrimaryKeyRelatedField(queryset=OntologyModel.objects.all(), required=True)
    derived_from = PrimaryKeyRelatedField(queryset=DataType.objects.all(), required=False, allow_null=True)

    class Meta:
        model = DataType
        fields = ("id", "name", "label", "description", "ontology_model", "derived_from", "object_schema")
        validators = []

    async def _validate(self, attrs, instance):
        ontology_model = attrs.get("ontology_model")
        model_id = ontology_model.id if ontology_model is not None else (
            instance.ontology_model_id if instance is not None else None
        )
        if model_id is None:
            raise ValidationError({"ontology_model": "Обязательное поле"})
        if instance is not None and ontology_model is not None and model_id != instance.ontology_model_id:
            await _validate_reparenting(instance, "dataType", model_id)

        family = await model_family_ids(model_id)
        if "derived_from" in attrs:
            derived = attrs["derived_from"]
            derived_model_id = derived.ontology_model_id if derived else None
        elif instance is not None:
            derived_model_id = await DataType.objects.filter(pk=instance.pk).values_list(
                "derived_from__ontology_model_id", flat=True
            ).afirst()
        else:
            derived_model_id = None
        if derived_model_id is not None and derived_model_id not in family:
            raise ValidationError(
                {"derived_from": "Тип данных должен принадлежать той же модели или импортируемым моделям"}
            )

        name = attrs.get("name", instance.name if instance is not None else None)
        await ensure_unique_name(
            DataType, name, exclude_pk=instance.pk if instance is not None else None, ontology_model_id=model_id
        )


class ConstraintSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    data_type = PrimaryKeyRelatedField(queryset=DataType.objects.all(), required=True)

    class Meta:
        model = ConstraintDefinition
        fields = ("id", "data_type", "name", "data")
        validators = []

    async def _validate(self, attrs, instance):
        data = attrs.get("data", instance.data if instance is not None else None)
        validate_constraint_data_value(data)


async def _validate_derived_from(instance, attrs, family, model_cls):
    if "derived_from" in attrs:
        derived = attrs["derived_from"]
        derived_model_id = derived.ontology_model_id if derived else None
    elif instance is not None:
        derived_model_id = await model_cls.objects.filter(pk=instance.pk).values_list(
            "derived_from__ontology_model_id", flat=True
        ).afirst()
    else:
        derived_model_id = None
    if derived_model_id is not None and derived_model_id not in family:
        raise ValidationError(
            {"derived_from": "Тип должен принадлежать той же модели или импортируемым моделям"}
        )


class VertexTypeSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology_model = PrimaryKeyRelatedField(queryset=OntologyModel.objects.all(), required=True)
    derived_from = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), required=False, allow_null=True)

    class Meta:
        model = VertexType
        fields = ("id", "name", "label", "description", "ontology_model", "derived_from", "metadata")
        validators = []

    async def _validate(self, attrs, instance):
        ontology_model = attrs.get("ontology_model")
        model_id = ontology_model.id if ontology_model is not None else (
            instance.ontology_model_id if instance is not None else None
        )
        if model_id is None:
            raise ValidationError({"ontology_model": "Обязательное поле"})
        if instance is not None and ontology_model is not None and model_id != instance.ontology_model_id:
            await _validate_reparenting(instance, "vertexType", model_id)
        family = await model_family_ids(model_id)
        await _validate_derived_from(instance, attrs, family, VertexType)
        name = attrs.get("name", instance.name if instance is not None else None)
        await ensure_unique_name(
            VertexType, name, exclude_pk=instance.pk if instance is not None else None, ontology_model_id=model_id
        )


class RelationshipTypeSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology_model = PrimaryKeyRelatedField(queryset=OntologyModel.objects.all(), required=True)
    derived_from = PrimaryKeyRelatedField(queryset=RelationshipType.objects.all(), required=False, allow_null=True)
    valid_source_types = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), many=True, required=False)
    valid_target_types = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), many=True, required=False)

    class Meta:
        model = RelationshipType
        fields = (
            "id",
            "name",
            "label",
            "description",
            "ontology_model",
            "derived_from",
            "metadata",
            "valid_source_types",
            "valid_target_types",
        )
        validators = []

    async def _validate(self, attrs, instance):
        ontology_model = attrs.get("ontology_model")
        model_id = ontology_model.id if ontology_model is not None else (
            instance.ontology_model_id if instance is not None else None
        )
        if model_id is None:
            raise ValidationError({"ontology_model": "Обязательное поле"})
        if instance is not None and ontology_model is not None and model_id != instance.ontology_model_id:
            await _validate_reparenting(instance, "relationshipType", model_id)
        family = await model_family_ids(model_id)
        await _validate_derived_from(instance, attrs, family, RelationshipType)

        for field_name in ("valid_source_types", "valid_target_types"):
            if field_name in attrs:
                types = attrs[field_name]
            elif instance is not None:
                types = [vt async for vt in getattr(instance, field_name).all()]
            else:
                types = []
            for vt in types:
                if vt.ontology_model_id not in family:
                    raise ValidationError(
                        {
                            field_name: (
                                "Тип вершины должен принадлежать той же модели или импортируемым моделям"
                            )
                        }
                    )

        name = attrs.get("name", instance.name if instance is not None else None)
        await ensure_unique_name(
            RelationshipType,
            name,
            exclude_pk=instance.pk if instance is not None else None,
            ontology_model_id=model_id,
        )


from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology.apps.ontology_api.fields import ArtifactBinaryField


async def _parent_model_id(parent, instance, parent_field: str, parent_cls):
    if parent is not None:
        return parent.ontology_model_id
    if instance is not None:
        return await parent_cls.objects.filter(pk=instance.pk).values_list(
            f"{parent_field}__ontology_model_id", flat=True
        ).afirst()
    raise ValidationError({parent_field: "Обязательное поле"})


async def _reject_parent_change_with_assignments(instance, attrs, parent_field: str, assignment_cls):
    if instance is None or parent_field not in attrs:
        return
    new_parent = attrs[parent_field]
    if new_parent is not None and getattr(instance, f"{parent_field}_id") != new_parent.id:
        if await assignment_cls.objects.filter(definition=instance).aexists():
            raise ValidationError(
                {parent_field: "Нельзя менять тип у определения, на которое уже есть ссылки в онтологиях"}
            )


class VertexTypePropertySerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    vertex_type = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), required=True)
    type = PrimaryKeyRelatedField(queryset=DataType.objects.all(), required=False, allow_null=True)

    class Meta:
        model = VertexTypePropertyDefinition
        fields = (
            "id",
            "name",
            "label",
            "description",
            "vertex_type",
            "type",
            "required",
            "default",
            "initializable",
            "allows_multiple",
            "min_assignments",
            "max_assignments",
        )
        validators = []

    async def _validate(self, attrs, instance):
        await _reject_parent_change_with_assignments(
            instance, attrs, "vertex_type", VertexPropertyAssignment
        )
        model_id = await _parent_model_id(
            attrs.get("vertex_type"), instance, "vertex_type", VertexTypePropertyDefinition
        )
        if "type" in attrs:
            data_type = attrs["type"]
            data_type_model_id = data_type.ontology_model_id if data_type else None
        elif instance is not None:
            data_type_model_id = await VertexTypePropertyDefinition.objects.filter(pk=instance.pk).values_list(
                "type__ontology_model_id", flat=True
            ).afirst()
        else:
            data_type_model_id = None
        if data_type_model_id is not None:
            family = await model_family_ids(model_id)
            if data_type_model_id not in family:
                raise ValidationError(
                    {"type": "Тип данных должен принадлежать той же модели или импортируемым моделям"}
                )


class RelationshipTypePropertySerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    relationship_type = PrimaryKeyRelatedField(queryset=RelationshipType.objects.all(), required=True)
    type = PrimaryKeyRelatedField(queryset=DataType.objects.all(), required=False, allow_null=True)

    class Meta:
        model = RelationshipTypePropertyDefinition
        fields = (
            "id",
            "name",
            "label",
            "description",
            "relationship_type",
            "type",
            "required",
            "default",
            "initializable",
            "allows_multiple",
            "min_assignments",
            "max_assignments",
        )
        validators = []

    async def _validate(self, attrs, instance):
        await _reject_parent_change_with_assignments(
            instance, attrs, "relationship_type", RelationshipPropertyAssignment
        )
        model_id = await _parent_model_id(
            attrs.get("relationship_type"), instance, "relationship_type", RelationshipTypePropertyDefinition
        )
        if "type" in attrs:
            data_type = attrs["type"]
            data_type_model_id = data_type.ontology_model_id if data_type else None
        elif instance is not None:
            data_type_model_id = await RelationshipTypePropertyDefinition.objects.filter(pk=instance.pk).values_list(
                "type__ontology_model_id", flat=True
            ).afirst()
        else:
            data_type_model_id = None
        if data_type_model_id is not None:
            family = await model_family_ids(model_id)
            if data_type_model_id not in family:
                raise ValidationError(
                    {"type": "Тип данных должен принадлежать той же модели или импортируемым моделям"}
                )


class VertexTypeArtifactSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    vertex_type = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), required=True)
    default_content = ArtifactBinaryField()

    class Meta:
        model = VertexTypeArtifactDefinition
        fields = (
            "id",
            "name",
            "label",
            "description",
            "vertex_type",
            "default_path",
            "default_content",
            "mime_type",
            "required",
            "allows_multiple",
            "min_assignments",
            "max_assignments",
        )
        validators = []

    async def _validate(self, attrs, instance):
        await _reject_parent_change_with_assignments(
            instance, attrs, "vertex_type", VertexArtifactAssignment
        )
        await _parent_model_id(attrs.get("vertex_type"), instance, "vertex_type", VertexTypeArtifactDefinition)


class RelationshipTypeArtifactSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    relationship_type = PrimaryKeyRelatedField(queryset=RelationshipType.objects.all(), required=True)
    default_content = ArtifactBinaryField()

    class Meta:
        model = RelationshipTypeArtifactDefinition
        fields = (
            "id",
            "name",
            "label",
            "description",
            "relationship_type",
            "default_path",
            "default_content",
            "mime_type",
            "required",
            "allows_multiple",
            "min_assignments",
            "max_assignments",
        )
        validators = []

    async def _validate(self, attrs, instance):
        await _reject_parent_change_with_assignments(
            instance, attrs, "relationship_type", RelationshipArtifactAssignment
        )
        await _parent_model_id(
            attrs.get("relationship_type"), instance, "relationship_type", RelationshipTypeArtifactDefinition
        )


from django.db import IntegrityError
from rest_framework.exceptions import NotAuthenticated

from at_ontology.apps.ontology.models import Ontology


def _set_ontology_imports_sync(ontology: Ontology, import_ids: list) -> None:
    ontology.imports.set(import_ids)


def _update_model_atomic(model_id, data: dict, import_ids: list | None) -> str:
    with transaction.atomic():
        model = OntologyModel.objects.select_for_update().get(pk=model_id)
        for field, value in data.items():
            if field == "imports":
                continue
            setattr(model, field, value)
        model.save()
        if import_ids is not None:
            model.imports.set(import_ids)
            apply_model_imports_cascade(model, import_ids)
        return str(model.pk)


def _create_ontology_atomic(*, name, label, description, owner_id, import_ids: list) -> str:
    with transaction.atomic():
        ontology = Ontology.objects.create(
            name=name,
            label=label,
            description=description,
            user_id=owner_id,
        )
        _set_ontology_imports_sync(ontology, import_ids)
        return str(ontology.pk)


def _update_ontology_atomic(ontology_id, data: dict, import_ids: list | None) -> str:
    with transaction.atomic():
        ontology = Ontology.objects.select_for_update().get(pk=ontology_id)
        for field, value in data.items():
            if field in ("imports", "is_public"):
                continue
            setattr(ontology, field, value)
        ontology.save()
        if import_ids is not None:
            _set_ontology_imports_sync(ontology, import_ids)
            apply_ontology_imports_cascade(ontology, import_ids)
        return str(ontology.pk)


class OntologySerializer(serializers.ModelSerializer):
    id = AsyncUUIDField(read_only=True)
    imports = PrimaryKeyRelatedField(queryset=OntologyModel.objects.all(), many=True, required=False)
    user_id = fields.IntegerField(read_only=True, allow_null=True)
    is_public = fields.BooleanField(write_only=True, required=False)

    class Meta:
        model = Ontology
        fields = ("id", "name", "label", "description", "imports", "user_id", "is_public")
        validators = []

    async def ato_representation(self, instance):
        data = await super().ato_representation(instance)
        data["is_public"] = instance.user_id is None
        return data

    async def acreate(self, validated_data):
        is_public = validated_data.pop("is_public", None)
        imports = validated_data.pop("imports", [])
        request = self.context.get("request")
        user = getattr(request, "user", None)
        user_id = int(user.pk) if user is not None and getattr(user, "is_authenticated", False) else None
        if is_public is None:
            is_public = user_id is None
        if not is_public and user_id is None:
            raise NotAuthenticated("Требуется авторизация для создания личной онтологии")
        owner_id = None if is_public else user_id
        await ensure_unique_name(Ontology, validated_data.get("name"))
        import_ids = [model.id for model in imports]
        try:
            pk = await sync_to_async(_create_ontology_atomic, thread_sensitive=True)(
                name=validated_data.get("name"),
                label=validated_data.get("label"),
                description=validated_data.get("description"),
                owner_id=owner_id,
                import_ids=import_ids,
            )
        except IntegrityError as exc:
            raise ValidationError({"name": "Онтология с таким именем уже существует"}) from exc
        return await Ontology.objects.aget(pk=pk)

    async def aupdate(self, instance, validated_data):
        validated_data.pop("is_public", None)
        if "name" in validated_data:
            await ensure_unique_name(Ontology, validated_data["name"], exclude_pk=instance.pk)
        import_ids = None
        if "imports" in validated_data:
            imports = validated_data.pop("imports")
            import_ids = [model.id for model in imports]
        try:
            pk = await sync_to_async(_update_ontology_atomic, thread_sensitive=True)(
                instance.pk, dict(validated_data), import_ids
            )
        except IntegrityError as exc:
            raise ValidationError({"name": "Онтология с таким именем уже существует"}) from exc
        return await Ontology.objects.aget(pk=pk)


from django.db.models import Q

from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_api.permissions import check_ontology_write
from at_ontology.apps.ontology_api.validators import ontology_model_ids
from at_ontology.utils.authentication import get_user_id


def _request_user_id(serializer):
    request = serializer.context.get("request")
    if request is None:
        return None
    return get_user_id(request)


async def _ontology_by_id(ontology_id) -> Ontology:
    return await Ontology.objects.aget(pk=ontology_id)


class VertexSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology = PrimaryKeyRelatedField(queryset=Ontology.objects.all(), required=True)
    type = PrimaryKeyRelatedField(queryset=VertexType.objects.all(), required=True)

    class Meta:
        model = Vertex
        fields = ("id", "name", "label", "description", "ontology", "type", "metadata")
        validators = []

    async def _validate(self, attrs, instance):
        ontology = attrs.get("ontology")
        if ontology is None:
            ontology = await _ontology_by_id(instance.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))

        vertex_type = attrs.get("type")
        if vertex_type is None and instance is not None:
            vertex_type = await VertexType.objects.aget(pk=instance.type_id)
        if vertex_type is not None:
            family = await ontology_model_ids(ontology.id)
            if vertex_type.ontology_model_id not in family:
                raise ValidationError(
                    {"type": "Тип вершины должен принадлежать модели, импортированной онтологией"}
                )
            if instance is not None and "type" in attrs and vertex_type.id != instance.type_id:
                has_assignments = (
                    await VertexPropertyAssignment.objects.filter(vertex_id=instance.pk).aexists()
                    or await VertexArtifactAssignment.objects.filter(vertex_id=instance.pk).aexists()
                )
                if has_assignments:
                    raise ValidationError(
                        {"type": "Нельзя менять тип вершины, у которой уже есть свойства или артефакты"}
                    )
        if instance is not None and "ontology" in attrs and ontology.id != instance.ontology_id:
            has_links = (
                await Relationship.objects.filter(Q(source_id=instance.pk) | Q(target_id=instance.pk)).aexists()
                or await VertexPropertyAssignment.objects.filter(vertex_id=instance.pk).aexists()
                or await VertexArtifactAssignment.objects.filter(vertex_id=instance.pk).aexists()
            )
            if has_links:
                raise ValidationError({"ontology": "Нельзя переносить вершину со связями или назначениями"})

        name = attrs.get("name", instance.name if instance is not None else None)
        await ensure_unique_name(
            Vertex, name, exclude_pk=instance.pk if instance is not None else None, ontology_id=ontology.id
        )


class RelationshipSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    ontology = PrimaryKeyRelatedField(queryset=Ontology.objects.all(), required=True)
    type = PrimaryKeyRelatedField(queryset=RelationshipType.objects.all(), required=True)
    source = PrimaryKeyRelatedField(queryset=Vertex.objects.all(), required=True)
    target = PrimaryKeyRelatedField(queryset=Vertex.objects.all(), required=True)
    source_name = fields.SerializerMethodField()
    source_label = fields.SerializerMethodField()
    target_name = fields.SerializerMethodField()
    target_label = fields.SerializerMethodField()

    async def _related_attr(self, obj, relation_name: str, attr: str):
        related = obj._state.fields_cache.get(relation_name)
        if related is None:
            model = Relationship._meta.get_field(relation_name).related_model
            related = await model.objects.aget(pk=getattr(obj, f"{relation_name}_id"))
            obj._state.fields_cache[relation_name] = related
        return getattr(related, attr)

    async def get_source_name(self, obj) -> str:
        return await self._related_attr(obj, "source", "name")

    async def get_source_label(self, obj) -> str | None:
        return await self._related_attr(obj, "source", "label")

    async def get_target_name(self, obj) -> str:
        return await self._related_attr(obj, "target", "name")

    async def get_target_label(self, obj) -> str | None:
        return await self._related_attr(obj, "target", "label")

    class Meta:
        model = Relationship
        fields = (
            "id",
            "name",
            "label",
            "description",
            "ontology",
            "type",
            "source",
            "target",
            "source_name",
            "source_label",
            "target_name",
            "target_label",
            "metadata",
        )
        validators = []

    async def _validate(self, attrs, instance):
        ontology = attrs.get("ontology")
        if ontology is None:
            ontology = await _ontology_by_id(instance.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))

        rel_type = attrs.get("type")
        if rel_type is None and instance is not None:
            rel_type = await RelationshipType.objects.aget(pk=instance.type_id)
        if rel_type is not None:
            family = await ontology_model_ids(ontology.id)
            if rel_type.ontology_model_id not in family:
                raise ValidationError(
                    {"type": "Тип связи должен принадлежать модели, импортированной онтологией"}
                )
            if instance is not None and "type" in attrs and rel_type.id != instance.type_id:
                has_assignments = (
                    await RelationshipPropertyAssignment.objects.filter(relationship_id=instance.pk).aexists()
                    or await RelationshipArtifactAssignment.objects.filter(
                        relationship_id=instance.pk
                    ).aexists()
                )
                if has_assignments:
                    raise ValidationError(
                        {"type": "Нельзя менять тип связи, у которой уже есть свойства или артефакты"}
                    )

        source = attrs.get("source")
        if source is None and instance is not None:
            source = await Vertex.objects.aget(pk=instance.source_id)
        target = attrs.get("target")
        if target is None and instance is not None:
            target = await Vertex.objects.aget(pk=instance.target_id)
        if source is not None and source.ontology_id != ontology.id:
            raise ValidationError({"source": "Вершина источника должна принадлежать той же онтологии"})
        if target is not None and target.ontology_id != ontology.id:
            raise ValidationError({"target": "Вершина цели должна принадлежать той же онтологии"})

        name = attrs.get("name", instance.name if instance is not None else None)
        await ensure_unique_name(
            Relationship,
            name,
            exclude_pk=instance.pk if instance is not None else None,
            ontology_id=ontology.id,
        )


class VertexPropertySerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    vertex = PrimaryKeyRelatedField(queryset=Vertex.objects.all(), required=True)
    definition = PrimaryKeyRelatedField(queryset=VertexTypePropertyDefinition.objects.all(), required=True)
    value = fields.JSONField(required=True)

    class Meta:
        model = VertexPropertyAssignment
        fields = ("id", "vertex", "definition", "value")
        validators = []

    async def _validate(self, attrs, instance):
        vertex = attrs.get("vertex")
        if vertex is None and instance is not None:
            vertex = await Vertex.objects.aget(pk=instance.vertex_id)
        ontology = await _ontology_by_id(vertex.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))
        definition = attrs.get("definition")
        if definition is None and instance is not None:
            definition = await VertexTypePropertyDefinition.objects.aget(pk=instance.definition_id)
        if definition is not None and definition.vertex_type_id != vertex.type_id:
            raise ValidationError({"definition": "Определение свойства должно принадлежать типу вершины"})


class RelationshipPropertySerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    relationship = PrimaryKeyRelatedField(queryset=Relationship.objects.all(), required=True)
    definition = PrimaryKeyRelatedField(
        queryset=RelationshipTypePropertyDefinition.objects.all(), required=True
    )
    value = fields.JSONField(required=True)

    class Meta:
        model = RelationshipPropertyAssignment
        fields = ("id", "relationship", "definition", "value")
        validators = []

    async def _validate(self, attrs, instance):
        relationship = attrs.get("relationship")
        if relationship is None and instance is not None:
            relationship = await Relationship.objects.aget(pk=instance.relationship_id)
        ontology = await _ontology_by_id(relationship.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))
        definition = attrs.get("definition")
        if definition is None and instance is not None:
            definition = await RelationshipTypePropertyDefinition.objects.aget(pk=instance.definition_id)
        if definition is not None and definition.relationship_type_id != relationship.type_id:
            raise ValidationError({"definition": "Определение свойства должно принадлежать типу связи"})


class VertexArtifactSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    vertex = PrimaryKeyRelatedField(queryset=Vertex.objects.all(), required=True)
    definition = PrimaryKeyRelatedField(queryset=VertexTypeArtifactDefinition.objects.all(), required=True)
    content = ArtifactBinaryField()

    class Meta:
        model = VertexArtifactAssignment
        fields = ("id", "vertex", "definition", "path", "content")
        validators = []

    async def _validate(self, attrs, instance):
        vertex = attrs.get("vertex")
        if vertex is None and instance is not None:
            vertex = await Vertex.objects.aget(pk=instance.vertex_id)
        ontology = await _ontology_by_id(vertex.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))
        definition = attrs.get("definition")
        if definition is None and instance is not None:
            definition = await VertexTypeArtifactDefinition.objects.aget(pk=instance.definition_id)
        if definition is not None and definition.vertex_type_id != vertex.type_id:
            raise ValidationError({"definition": "Определение артефакта должно принадлежать типу вершины"})


class RelationshipArtifactSerializer(ValidatedModelSerializer):
    id = AsyncUUIDField(read_only=True)
    relationship = PrimaryKeyRelatedField(queryset=Relationship.objects.all(), required=True)
    definition = PrimaryKeyRelatedField(
        queryset=RelationshipTypeArtifactDefinition.objects.all(), required=True
    )
    content = ArtifactBinaryField()

    class Meta:
        model = RelationshipArtifactAssignment
        fields = ("id", "relationship", "definition", "path", "content")
        validators = []

    async def _validate(self, attrs, instance):
        relationship = attrs.get("relationship")
        if relationship is None and instance is not None:
            relationship = await Relationship.objects.aget(pk=instance.relationship_id)
        ontology = await _ontology_by_id(relationship.ontology_id)
        await check_ontology_write(ontology, _request_user_id(self))
        definition = attrs.get("definition")
        if definition is None and instance is not None:
            definition = await RelationshipTypeArtifactDefinition.objects.aget(pk=instance.definition_id)
        if definition is not None and definition.relationship_type_id != relationship.type_id:
            raise ValidationError({"definition": "Определение артефакта должно принадлежать типу связи"})


class MeSerializer(serializers.Serializer):
    id = fields.IntegerField(allow_null=True)
    username = fields.CharField(allow_null=True)
    is_superuser = fields.BooleanField()


async def _validate_reparenting(instance, kind: str, new_model_id) -> None:
    if kind == "dataType":
        referenced = (
            await DataType.objects.filter(derived_from_id=instance.pk).aexists()
            or await VertexTypePropertyDefinition.objects.filter(type_id=instance.pk).aexists()
            or await RelationshipTypePropertyDefinition.objects.filter(type_id=instance.pk).aexists()
        )
        if referenced:
            raise ValidationError(
                {"ontology_model": "Нельзя перенести тип данных в другую модель: на него ссылаются"}
            )
        return
    if kind == "vertexType":
        referenced = (
            await Vertex.objects.filter(type_id=instance.pk).aexists()
            or await RelationshipType.objects.filter(
                Q(valid_source_types=instance) | Q(valid_target_types=instance)
            )
            .distinct()
            .aexists()
        )
        if referenced:
            raise ValidationError(
                {"ontology_model": "Нельзя перенести тип вершины в другую модель: на него ссылаются"}
            )
        family = await model_family_ids(new_model_id)
        async for prop in VertexTypePropertyDefinition.objects.filter(
            vertex_type_id=instance.pk
        ).select_related("type"):
            if prop.type_id and prop.type.ontology_model_id not in family:
                raise ValidationError(
                    {"ontology_model": "Тип данных свойства не входит в семейство новой модели"}
                )
        return
    if kind == "relationshipType":
        referenced = await Relationship.objects.filter(type_id=instance.pk).aexists()
        if referenced:
            raise ValidationError(
                {"ontology_model": "Нельзя перенести тип связи в другую модель: на него ссылаются"}
            )
        family = await model_family_ids(new_model_id)
        async for prop in RelationshipTypePropertyDefinition.objects.filter(
            relationship_type_id=instance.pk
        ).select_related("type"):
            if prop.type_id and prop.type.ontology_model_id not in family:
                raise ValidationError(
                    {"ontology_model": "Тип данных свойства не входит в семейство новой модели"}
                )
