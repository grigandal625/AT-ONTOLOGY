from uuid import UUID

from at_ontology_parser.model.definitions.constraint_definition import ONTOLOGY_CONSTRAINTS
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition


async def _load_imports_map(model_ids: set[UUID], override: dict[UUID, set[UUID]] | None = None) -> dict:
    override = override or {}
    result: dict[UUID, set[UUID]] = {}
    async for model in OntologyModel.objects.filter(pk__in=model_ids).prefetch_related("imports"):
        if model.id in override:
            result[model.id] = set(override[model.id])
        else:
            imports = set()
            async for imported in model.imports.all():
                imports.add(imported.id)
            result[model.id] = imports
    return result


async def _family_ids(model_id: UUID, override: dict[UUID, set[UUID]] | None = None) -> set[UUID]:
    visited: set[UUID] = set()
    frontier: set[UUID] = {model_id}
    known: dict[UUID, set[UUID]] = {}
    while frontier:
        unknown = frontier - set(known)
        if unknown:
            known.update(await _load_imports_map(unknown, override))
        next_frontier: set[UUID] = set()
        for current in frontier:
            if current in visited:
                continue
            visited.add(current)
            for imported_id in known.get(current, set()):
                if imported_id not in visited:
                    next_frontier.add(imported_id)
        frontier = next_frontier
    return visited


async def model_family_ids(model_id: UUID) -> set[UUID]:
    return await _family_ids(model_id)


async def ontology_model_ids(ontology_id: UUID) -> set[UUID]:
    model_ids: set[UUID] = set()
    async for imported_id in Ontology.objects.filter(pk=ontology_id).values_list("imports__id", flat=True):
        if imported_id is not None:
            model_ids |= await model_family_ids(imported_id)
    return model_ids


async def ensure_unique_name(model_cls, name: str, *, exclude_pk=None, **filters) -> None:
    qs = model_cls.objects.filter(name=name, **filters)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if await qs.aexists():
        raise ValidationError({"name": "Запись с таким именем уже существует"})


def validate_constraint_data_value(data) -> None:
    try:
        if not isinstance(data, dict):
            raise DjangoValidationError("invalid_data")
        if len(data.keys()) != 1:
            raise DjangoValidationError("single_key_required")
        key = next(iter(data.keys()))
        if key not in ONTOLOGY_CONSTRAINTS.mapping():
            raise DjangoValidationError("invalid_key")
    except DjangoValidationError as exc:
        raise ValidationError({"data": f"Некорректное ограничение: {exc}"})


async def _validate_model_against_family(model_id: UUID, family: set[UUID]) -> None:
    async for vertex_type in VertexType.objects.filter(ontology_model_id=model_id).select_related("derived_from"):
        if vertex_type.derived_from_id and vertex_type.derived_from.ontology_model_id not in family:
            raise ValidationError(
                {
                    "imports": (
                        f"Тип вершины «{vertex_type.name}» наследуется от типа из модели, "
                        "которая перестанет быть импортируемой"
                    )
                }
            )
    async for relationship_type in RelationshipType.objects.filter(ontology_model_id=model_id).select_related(
        "derived_from"
    ):
        if relationship_type.derived_from_id and relationship_type.derived_from.ontology_model_id not in family:
            raise ValidationError(
                {
                    "imports": (
                        f"Тип связи «{relationship_type.name}» наследуется от типа из модели, "
                        "которая перестанет быть импортируемой"
                    )
                }
            )
        async for vt in relationship_type.valid_source_types.all():
            if vt.ontology_model_id not in family:
                raise ValidationError(
                    {"imports": f"Тип связи «{relationship_type.name}» ссылается на тип вершины из внешней модели"}
                )
        async for vt in relationship_type.valid_target_types.all():
            if vt.ontology_model_id not in family:
                raise ValidationError(
                    {"imports": f"Тип связи «{relationship_type.name}» ссылается на тип вершины из внешней модели"}
                )
    async for data_type in DataType.objects.filter(ontology_model_id=model_id).select_related("derived_from"):
        if data_type.derived_from_id and data_type.derived_from.ontology_model_id not in family:
            raise ValidationError(
                {
                    "imports": (
                        f"Тип данных «{data_type.name}» наследуется от типа из модели, "
                        "которая перестанет быть импортируемой"
                    )
                }
            )
    async for prop in VertexTypePropertyDefinition.objects.filter(
        vertex_type__ontology_model_id=model_id
    ).select_related("type"):
        if prop.type_id and prop.type.ontology_model_id not in family:
            raise ValidationError({"imports": f"Свойство «{prop.name}» использует тип данных из внешней модели"})
    async for prop in RelationshipTypePropertyDefinition.objects.filter(
        relationship_type__ontology_model_id=model_id
    ).select_related("type"):
        if prop.type_id and prop.type.ontology_model_id not in family:
            raise ValidationError({"imports": f"Свойство «{prop.name}» использует тип данных из внешней модели"})


async def validate_model_imports_change(model: OntologyModel, import_ids: set[UUID]) -> None:
    import_ids = set(import_ids)
    old_family = await model_family_ids(model.id)
    all_ids = set(old_family) | import_ids
    old_map = await _load_imports_map(all_ids)

    override = {model.id: set(import_ids)}
    for other_id, imports in old_map.items():
        if other_id == model.id:
            continue
        new_imports = set(imports)
        new_imports.discard(model.id)
        if other_id in import_ids:
            new_imports.add(model.id)
        override[other_id] = new_imports

    for model_id in all_ids:
        family = await _family_ids(model_id, override)
        await _validate_model_against_family(model_id, family)

    from at_ontology.apps.ontology.models import Ontology

    async for ontology in Ontology.objects.filter(imports__id__in=all_ids).distinct():
        family: set[UUID] = set()
        async for imported_id in Ontology.objects.filter(pk=ontology.pk).values_list("imports__id", flat=True):
            if imported_id is not None:
                family |= await _family_ids(imported_id, override)
        await _validate_ontology_against_family(ontology, family)


async def _validate_ontology_against_family(ontology: Ontology, family: set[UUID]) -> None:
    from at_ontology.apps.ontology.models import Relationship
    from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
    from at_ontology.apps.ontology.models import Vertex
    from at_ontology.apps.ontology.models import VertexPropertyAssignment

    async for vertex in Vertex.objects.filter(ontology=ontology).select_related("type"):
        if vertex.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Вершина «{vertex.name}» имеет тип из модели, которая не будет импортирована"}
            )
    async for relationship in Relationship.objects.filter(ontology=ontology).select_related("type"):
        if relationship.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Связь «{relationship.name}» имеет тип из модели, которая не будет импортирована"}
            )
    async for prop in VertexPropertyAssignment.objects.filter(vertex__ontology=ontology).select_related(
        "definition__type"
    ):
        if prop.definition.type_id and prop.definition.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.definition.name}» использует тип данных из внешней модели"}
            )
    async for prop in RelationshipPropertyAssignment.objects.filter(
        relationship__ontology=ontology
    ).select_related("definition__type"):
        if prop.definition.type_id and prop.definition.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.definition.name}» использует тип данных из внешней модели"}
            )


async def validate_ontology_imports_change(ontology: Ontology, import_ids: set[UUID]) -> None:
    family: set[UUID] = set()
    for model_id in import_ids:
        family |= await model_family_ids(model_id)
    await _validate_ontology_against_family(ontology, family)
