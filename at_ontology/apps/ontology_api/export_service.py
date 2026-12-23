import io
import re
from pathlib import Path

import yaml
from at_ontology_parser.parsing.parser import Parser
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.service import OntologyService
from at_ontology.apps.ontology_model.import_loader import DBLoader
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.service import OntologyModelService

INVALID_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def safe_filename(name: str, fallback: str = "ontology") -> str:
    cleaned = INVALID_FILENAME_CHARS.sub("_", name or "").strip().strip(".")
    return cleaned or fallback


def _strip_uuids(value):
    if isinstance(value, dict):
        return {key: _strip_uuids(item) for key, item in value.items() if key != "_uuid"}
    if isinstance(value, list):
        return [_strip_uuids(item) for item in value]
    return value


def _parse_from_source(source: dict, name: str, *, ontology: bool):
    parser = Parser()
    parser.import_loaders = [DBLoader()]
    if ontology:
        handler = parser.load_ontology_data(source, name, name)
        parser.finalize_references()
        module = parser.get_module_by_ontology(handler)
    else:
        handler = parser.load_ontology_model_data(source, name, name)
        parser.finalize_references()
        module = parser.get_module_by_model(handler)
    return parser, handler, module


def _dump_yaml(source: dict) -> bytes:
    text = yaml.dump(source, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return text.encode("utf-8")


def _check_artifact_pair(name: str, path, content) -> None:
    if path and content is None:
        raise ValidationError({"detail": f"Артефакт «{name}»: указан путь без содержимого"})
    if content is not None and not path:
        raise ValidationError({"detail": f"Артефакт «{name}»: указано содержимое без пути"})


def _validate_model_artifacts(db_model: OntologyModel) -> None:
    from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
    from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition

    for artifact in VertexTypeArtifactDefinition.objects.filter(vertex_type__ontology_model=db_model):
        _check_artifact_pair(artifact.name, artifact.default_path, artifact.default_content)
    for artifact in RelationshipTypeArtifactDefinition.objects.filter(
        relationship_type__ontology_model=db_model
    ):
        _check_artifact_pair(artifact.name, artifact.default_path, artifact.default_content)


def _validate_ontology_artifacts(db_ontology: Ontology) -> None:
    for assignment in VertexArtifactAssignment.objects.filter(
        vertex__ontology=db_ontology
    ).select_related("definition"):
        _check_artifact_pair(assignment.definition.name, assignment.path, assignment.content)
    for assignment in RelationshipArtifactAssignment.objects.filter(
        relationship__ontology=db_ontology
    ).select_related("definition"):
        _check_artifact_pair(assignment.definition.name, assignment.path, assignment.content)


def export_ontology_model_sync(model_id) -> tuple[str, bytes, str]:
    try:
        db_model = OntologyModel.objects.get(pk=model_id)
        _validate_model_artifacts(db_model)
        source = _strip_uuids(OntologyModelService.ontology_model_source_from_db(db_model, with_id=False))
        parser, handler, root_module = _parse_from_source(source, db_model.name, ontology=False)
        if root_module is not None:
            root_module.artifacts = OntologyModelService.default_artifacts_from_db(db_model)
        has_artifacts = bool(root_module is not None and root_module.artifacts) or any(
            module.artifacts for module in parser.modules.values()
        )
        base = safe_filename(db_model.name, "model")
        if not has_artifacts:
            return f"{base}.yaml", _dump_yaml(source), "application/x-yaml"
        archive_path = parser.build_archive(handler)
        return f"{base}.zip", Path(archive_path).read_bytes(), "application/zip"
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError({"detail": str(exc) or "Ошибка экспорта"}) from exc


def _ontology_artifacts(db_ontology: Ontology) -> dict:
    artifacts = {}
    for assignment in VertexArtifactAssignment.objects.filter(
        vertex__ontology=db_ontology
    ).select_related():
        if assignment.path and assignment.content is not None:
            artifacts[Path(assignment.path)] = io.BytesIO(bytes(assignment.content))
    for assignment in RelationshipArtifactAssignment.objects.filter(
        relationship__ontology=db_ontology
    ).select_related():
        if assignment.path and assignment.content is not None:
            artifacts[Path(assignment.path)] = io.BytesIO(bytes(assignment.content))
    return artifacts


def export_ontology_sync(ontology_id) -> tuple[str, bytes, str]:
    try:
        db_ontology = Ontology.objects.get(pk=ontology_id)
        _validate_ontology_artifacts(db_ontology)
        source = _strip_uuids(OntologyService.ontology_source_from_db(db_ontology, with_id=False))
        parser, handler, root_module = _parse_from_source(source, db_ontology.name, ontology=True)
        if root_module is not None:
            root_module.artifacts = _ontology_artifacts(db_ontology)
        has_artifacts = bool(root_module is not None and root_module.artifacts) or any(
            module.artifacts for module in parser.modules.values()
        )
        base = safe_filename(db_ontology.name, "ontology")
        if not has_artifacts:
            return f"{base}.yaml", _dump_yaml(source), "application/x-yaml"
        archive_path = parser.build_archive(handler)
        return f"{base}.zip", Path(archive_path).read_bytes(), "application/zip"
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError({"detail": str(exc) or "Ошибка экспорта"}) from exc
