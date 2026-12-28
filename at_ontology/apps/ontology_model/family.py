from uuid import UUID

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType


async def _load_imports_map(model_ids: set[UUID]) -> dict[UUID, list[UUID]]:
    result: dict[UUID, list[UUID]] = {model_id: [] for model_id in model_ids}
    if not model_ids:
        return result
    async for model in OntologyModel.objects.filter(pk__in=model_ids).prefetch_related(
        "imports"
    ):
        imports: list[UUID] = []
        async for imported in model.imports.all():
            if imported.id not in imports:
                imports.append(imported.id)
        result[model.id] = imports
    return result


async def model_family_ordered_ids(model_id: UUID) -> list[UUID]:
    ordered: list[UUID] = []
    visited: set[UUID] = set()
    frontier: list[UUID] = [model_id]
    while frontier:
        imports_map = await _load_imports_map(set(frontier))
        names = {}
        async for model in OntologyModel.objects.filter(pk__in=set(frontier)).only(
            "id", "name"
        ):
            names[model.id] = model.name
        current = sorted(
            (item for item in frontier if item in names),
            key=lambda item: (names[item], str(item)),
        )
        next_frontier: list[UUID] = []
        for current_id in current:
            if current_id in visited:
                continue
            visited.add(current_id)
            ordered.append(current_id)
            for imported_id in imports_map.get(current_id, []):
                if imported_id not in visited and imported_id not in next_frontier:
                    next_frontier.append(imported_id)
        frontier = next_frontier
    return ordered


async def model_family_ids(model_id: UUID) -> set[UUID]:
    return set(await model_family_ordered_ids(model_id))


async def ontology_model_ids(ontology_id: UUID) -> set[UUID]:
    model_ids: set[UUID] = set()
    async for imported_id in Ontology.objects.filter(pk=ontology_id).values_list(
        "imports__id", flat=True
    ):
        if imported_id is not None:
            model_ids |= await model_family_ids(imported_id)
    return model_ids


async def model_importer_family_ids(model_id: UUID) -> set[UUID]:
    visited: set[UUID] = {model_id}
    frontier: set[UUID] = {model_id}
    while frontier:
        next_frontier: set[UUID] = set()
        async for importer in OntologyModel.objects.filter(
            imports__id__in=frontier
        ).distinct():
            if importer.id not in visited:
                visited.add(importer.id)
                next_frontier.add(importer.id)
        frontier = next_frontier
    return visited


async def _find_in_family(model_id: UUID, name: str, model_cls):
    ordered_ids = await model_family_ordered_ids(model_id)
    if not ordered_ids or not name:
        return None
    found_by_model = {}
    async for item in model_cls.objects.filter(
        ontology_model_id__in=ordered_ids, name=name
    ):
        found_by_model.setdefault(item.ontology_model_id, item)
    for current_id in ordered_ids:
        if current_id in found_by_model:
            return found_by_model[current_id]
    return None


async def find_vertex_type_in_family(
    model_id: UUID, name: str
) -> VertexType | None:
    return await _find_in_family(model_id, name, VertexType)


async def find_relationship_type_in_family(
    model_id: UUID, name: str
) -> RelationshipType | None:
    return await _find_in_family(model_id, name, RelationshipType)


async def find_data_type_in_family(model_id: UUID, name: str) -> DataType | None:
    return await _find_in_family(model_id, name, DataType)


async def _family_type_names(model_id: UUID, model_cls) -> list[str]:
    ordered_ids = await model_family_ordered_ids(model_id)
    if not ordered_ids:
        return []
    names = {
        name
        async for name in model_cls.objects.filter(
            ontology_model_id__in=ordered_ids
        ).values_list("name", flat=True)
    }
    return sorted(names)


async def get_family_vertex_type_names(model_id: UUID) -> list[str]:
    return await _family_type_names(model_id, VertexType)


async def get_family_relationship_type_names(model_id: UUID) -> list[str]:
    return await _family_type_names(model_id, RelationshipType)
