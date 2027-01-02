from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition


def _import_ids(model_id, overrides=None):
    overrides = overrides or {}
    if model_id in overrides:
        return set(overrides[model_id])
    return set(
        OntologyModel.objects.filter(pk=model_id)
        .values_list("imports__id", flat=True)
    ) - {None}


def _family_ids_for_model(model_id, overrides=None):
    overrides = overrides or {}
    visited = set()
    frontier = {model_id}
    while frontier:
        next_frontier = set()
        for current in frontier:
            if current in visited:
                continue
            visited.add(current)
            for imported_id in _import_ids(current, overrides):
                if imported_id not in visited:
                    next_frontier.add(imported_id)
        frontier = next_frontier
    return visited


def _family_ids_for_imports(import_ids, overrides=None):
    family = set()
    for model_id in import_ids:
        family |= _family_ids_for_model(model_id, overrides)
    return family


def _importer_family_ids(model_id):
    visited = {model_id}
    frontier = {model_id}
    while frontier:
        importers = set(
            OntologyModel.objects.filter(imports__id__in=frontier)
            .values_list("pk", flat=True)
            .distinct()
        )
        next_frontier = importers - visited
        visited |= next_frontier
        frontier = next_frontier
    return visited


def _load_type_nodes(model_cls, own_types):
    """own_types: iterable of (id, derived_from_id). Returns cache id -> (model_id, derived_from_id)."""
    nodes = {}
    pending = set()
    for type_id, derived_from_id in own_types:
        pending.add(type_id)
        if derived_from_id:
            pending.add(derived_from_id)
    while pending:
        pending = {type_id for type_id in pending if type_id and type_id not in nodes}
        if not pending:
            break
        rows = model_cls.objects.filter(pk__in=pending).values_list(
            "pk", "ontology_model_id", "derived_from_id"
        )
        found = set()
        for pk, model_id, derived_from_id in rows:
            nodes[pk] = (model_id, derived_from_id)
            found.add(pk)
            if derived_from_id and derived_from_id not in nodes:
                pending.add(derived_from_id)
        pending -= found
    return nodes


def _invalid_type_ids_for_model(model_id, family):
    invalid = set()
    for model_cls in (DataType, VertexType, RelationshipType):
        own_types = list(
            model_cls.objects.filter(ontology_model_id=model_id).values_list(
                "pk", "derived_from_id"
            )
        )
        nodes = _load_type_nodes(model_cls, own_types)
        for type_id, _derived_from_id in own_types:
            cursor = type_id
            seen = set()
            while cursor and cursor not in seen:
                seen.add(cursor)
                node = nodes.get(cursor)
                if node is None:
                    break
                node_model_id, derived_from_id = node
                if node_model_id not in family:
                    invalid.add(type_id)
                    break
                cursor = derived_from_id
    return invalid


def _delete_invalid_instances(ontology_id, family, invalid_type_ids):
    vertex_qs = Vertex.objects.filter(ontology_id=ontology_id)
    relationship_qs = Relationship.objects.filter(ontology_id=ontology_id)
    vertex_qs.exclude(type__ontology_model_id__in=family).delete()
    if invalid_type_ids:
        vertex_qs.filter(type_id__in=invalid_type_ids).delete()
    relationship_qs.exclude(type__ontology_model_id__in=family).delete()
    if invalid_type_ids:
        relationship_qs.filter(type_id__in=invalid_type_ids).delete()


def _validate_ontology_family(ontology, family):
    for vertex in Vertex.objects.filter(ontology=ontology).select_related("type"):
        if vertex.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Вершина «{vertex.name}» имеет тип из модели, которая не будет импортирована"}
            )
    for relationship in Relationship.objects.filter(ontology=ontology).select_related("type"):
        if relationship.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Связь «{relationship.name}» имеет тип из модели, которая не будет импортирована"}
            )
    for prop in VertexPropertyAssignment.objects.filter(
        vertex__ontology=ontology
    ).select_related("definition__type"):
        if prop.definition.type_id and prop.definition.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.definition.name}» использует тип данных из внешней модели"}
            )
    for prop in RelationshipPropertyAssignment.objects.filter(
        relationship__ontology=ontology
    ).select_related("definition__type"):
        if prop.definition.type_id and prop.definition.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.definition.name}» использует тип данных из внешней модели"}
            )


def _validate_model_family(model_id, family):
    for vertex_type in VertexType.objects.filter(ontology_model_id=model_id).select_related(
        "derived_from"
    ):
        if vertex_type.derived_from_id and vertex_type.derived_from.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Тип вершины «{vertex_type.name}» наследуется от типа из внешней модели"}
            )
    for relationship_type in RelationshipType.objects.filter(
        ontology_model_id=model_id
    ).select_related("derived_from"):
        if (
            relationship_type.derived_from_id
            and relationship_type.derived_from.ontology_model_id not in family
        ):
            raise ValidationError(
                {"imports": f"Тип связи «{relationship_type.name}» наследуется от типа из внешней модели"}
            )
        for vt in relationship_type.valid_source_types.all():
            if vt.ontology_model_id not in family:
                raise ValidationError(
                    {"imports": f"Тип связи «{relationship_type.name}» ссылается на тип вершины из внешней модели"}
                )
        for vt in relationship_type.valid_target_types.all():
            if vt.ontology_model_id not in family:
                raise ValidationError(
                    {"imports": f"Тип связи «{relationship_type.name}» ссылается на тип вершины из внешней модели"}
                )
    for data_type in DataType.objects.filter(ontology_model_id=model_id).select_related("derived_from"):
        if data_type.derived_from_id and data_type.derived_from.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Тип данных «{data_type.name}» наследуется от типа из внешней модели"}
            )
    for prop in VertexTypePropertyDefinition.objects.filter(
        vertex_type__ontology_model_id=model_id
    ).select_related("type"):
        if prop.type_id and prop.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.name}» использует тип данных из внешней модели"}
            )
    for prop in RelationshipTypePropertyDefinition.objects.filter(
        relationship_type__ontology_model_id=model_id
    ).select_related("type"):
        if prop.type_id and prop.type.ontology_model_id not in family:
            raise ValidationError(
                {"imports": f"Свойство «{prop.name}» использует тип данных из внешней модели"}
            )


def _delete_invalid_types(invalid_type_ids):
    if not invalid_type_ids:
        return
    RelationshipType.objects.filter(pk__in=invalid_type_ids).delete()
    VertexType.objects.filter(pk__in=invalid_type_ids).delete()
    DataType.objects.filter(pk__in=invalid_type_ids).delete()


def apply_ontology_imports_cascade(ontology, import_ids):
    family = _family_ids_for_imports(set(import_ids))
    _delete_invalid_instances(ontology.pk, family, set())
    _validate_ontology_family(ontology, family)


def apply_model_imports_cascade(model, import_ids):
    import_ids = set(import_ids)
    affected_model_ids = _importer_family_ids(model.pk)
    overrides = {model.pk: import_ids}
    new_families = {
        model_id: _family_ids_for_model(model_id, overrides)
        for model_id in affected_model_ids
    }
    invalid_by_model = {
        model_id: _invalid_type_ids_for_model(model_id, family)
        for model_id, family in new_families.items()
    }
    invalid_type_ids = set().union(*invalid_by_model.values()) if invalid_by_model else set()

    ontologies = list(
        Ontology.objects.filter(imports__id__in=affected_model_ids).distinct()
    )
    for ontology in ontologies:
        ontology_import_ids = set(
            Ontology.objects.filter(pk=ontology.pk).values_list("imports__id", flat=True)
        ) - {None}
        family = _family_ids_for_imports(ontology_import_ids, overrides)
        _delete_invalid_instances(ontology.pk, family, invalid_type_ids)
        _validate_ontology_family(ontology, family)

    _delete_invalid_types(invalid_type_ids)
    for model_id, family in new_families.items():
        _validate_model_family(model_id, family)
