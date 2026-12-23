import io
import os
import tarfile
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from asgiref.sync import sync_to_async
from at_ontology_parser.exceptions import ImportException
from at_ontology_parser.model.definitions import ImportDefinition
from at_ontology_parser.parsing.parser import ImportLoader
from at_ontology_parser.parsing.parser import Parser
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.db import transaction
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.service import OntologyService
from at_ontology.apps.ontology_model.import_loader import DBLoader
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.service import OntologyModelService

YAML_SUFFIXES = (".yaml", ".yml")


class ExistingModelImportLoader(ImportLoader):
    """Resolves imports from archive files only against models already stored in DB."""

    def __init__(self, root_dir: Path):
        self.root_dir = Path(root_dir).resolve()

    def resolve_import(self, source_module, import_def, context):
        raw_file = str(import_def.file)
        if raw_file.startswith("<") and raw_file.endswith(">"):
            return DBLoader().resolve_import(source_module, import_def, context)

        import_path = Path(raw_file)
        if import_path.is_absolute():
            raise ImportException(f"Абсолютные пути импорта запрещены: {raw_file}", context=context)

        lexical = Path(os.path.abspath(source_module.full_path.parent / import_path))
        try:
            lexical_relative = lexical.relative_to(self.root_dir)
        except ValueError as exc:
            raise ImportException(
                f"Путь импорта выходит за пределы загруженных файлов: {raw_file}", context=context
            ) from exc
        current = self.root_dir
        for part in lexical_relative.parts:
            current = current / part
            if current.is_symlink():
                raise ImportException(
                    f"Символические ссылки в импортах запрещены: {raw_file}", context=context
                )

        full_path = (source_module.full_path.parent / import_path).resolve()
        try:
            full_path.relative_to(self.root_dir)
        except ValueError as exc:
            raise ImportException(
                f"Путь импорта выходит за пределы загруженных файлов: {raw_file}", context=context
            ) from exc
        if not full_path.exists() or not full_path.is_file():
            raise ImportException(f"Файл импорта не найден: {raw_file}", context=context)
        try:
            data = yaml.safe_load(full_path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            raise ImportException(f"Не удалось прочитать файл импорта: {raw_file}", context=context) from exc
        model_name = data.get("name") if isinstance(data, dict) else None
        if not model_name:
            raise ImportException(f"В файле импорта не указано имя модели: {raw_file}", context=context)
        if not OntologyModel.objects.filter(name=model_name).exists():
            raise ImportException(
                f"Модель '{model_name}' не найдена в БД. Сначала импортируйте модель.",
                context=context,
            )
        db_import_def = ImportDefinition(file=f"<{model_name}>")
        return DBLoader().resolve_import(source_module, db_import_def, context)


def _describe_exception(exc: Exception) -> str:
    text = str(exc) or exc.__class__.__name__
    errors = getattr(exc, "errors", None)
    if isinstance(errors, (list, tuple)) and errors:
        text = f"{text}: {'; '.join(str(item) for item in errors)}"
    return text


def _convert_error(exc: Exception) -> ValidationError:
    if isinstance(exc, ValidationError):
        return exc
    if isinstance(exc, (ImportException, DjangoValidationError, IntegrityError, ValueError, KeyError, AttributeError)):
        return ValidationError({"file": _describe_exception(exc)})
    return ValidationError({"file": _describe_exception(exc)})


def _extract_archive(path: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            root = destination.resolve()
            for member in archive.infolist():
                target = (destination / member.filename).resolve()
                if root not in target.parents and target != root:
                    raise ValidationError({"file": "Архив содержит недопустимые пути"})
            archive.extractall(destination)
        return
    if tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as archive:
            archive.extractall(destination, filter="data")
        return
    raise ValidationError({"file": "Неподдерживаемый формат архива"})


def _prepare_input(path: Path, workdir: Path) -> tuple[Path, Path]:
    if zipfile.is_zipfile(path) or tarfile.is_tarfile(path):
        extracted = workdir / "extracted"
        _extract_archive(path, extracted)
        root_files = [item for item in extracted.iterdir() if item.is_file()]
        yaml_files = [item for item in root_files if item.suffix.lower() in YAML_SUFFIXES]
        if len(yaml_files) != 1:
            raise ValidationError(
                {"file": "Ожидается ровно один YAML-файл в корне архива"}
            )
        return yaml_files[0], extracted
    if path.suffix.lower() in YAML_SUFFIXES:
        return path, path.parent
    raise ValidationError({"file": "Неподдерживаемый формат файла. Ожидается .yaml/.yml или архив"})


def _new_parser(root_dir: Path) -> Parser:
    parser = Parser()
    parser.import_loaders = [ExistingModelImportLoader(root_dir), DBLoader()]
    return parser


def _populate_root_artifacts(module, root_dir: Path) -> None:
    artifacts = {}
    for file_path in root_dir.rglob("*"):
        if file_path.is_file() and file_path.suffix.lower() not in YAML_SUFFIXES:
            relative = file_path.relative_to(root_dir)
            artifacts[str(relative)] = io.BytesIO(file_path.read_bytes())
    module.artifacts = artifacts


def _import_model_from_path(path: Path) -> str:
    with TemporaryDirectory() as temp_dir:
        workdir = Path(temp_dir)
        try:
            root_yaml, root_dir = _prepare_input(path, workdir)
            parser = _new_parser(root_dir)
            model = parser.load_model_yaml_file(root_yaml)
            parser.finalize_references()
            module = parser.get_module_by_model(model)
            if module is not None:
                _populate_root_artifacts(module, root_dir)
            if OntologyModel.objects.filter(name=model.name).exists():
                raise ValidationError({"file": "Модель с таким именем уже существует"})
            with transaction.atomic():
                db_model = OntologyModelService.ontology_model_to_db(model)
            return str(db_model.pk)
        except Exception as exc:
            raise _convert_error(exc) from exc


def _import_ontology_from_path(path: Path, user_id: int | None, is_public: bool) -> str:
    with TemporaryDirectory() as temp_dir:
        workdir = Path(temp_dir)
        try:
            root_yaml, root_dir = _prepare_input(path, workdir)
            parser = _new_parser(root_dir)
            ontology = parser.load_ontology_yaml_file(root_yaml)
            parser.finalize_references()
            module = parser.get_module_by_ontology(ontology)
            if module is not None:
                _populate_root_artifacts(module, root_dir)
            if Ontology.objects.filter(name=ontology.name).exists():
                raise ValidationError({"file": "Онтология с таким именем уже существует"})
            owner_id = None if is_public else user_id
            with transaction.atomic():
                db_ontology = OntologyService.ontology_to_db(ontology, user_id=owner_id)
            return str(db_ontology.pk)
        except Exception as exc:
            raise _convert_error(exc) from exc


def _save_uploaded_file(uploaded_file, directory: Path) -> Path:
    filename = Path(uploaded_file.name or "upload.yaml").name
    target = directory / filename
    with open(target, "wb") as output:
        for chunk in uploaded_file.chunks():
            output.write(chunk)
    return target


def _import_model_upload_sync(uploaded_file) -> str:
    with TemporaryDirectory() as temp_dir:
        path = _save_uploaded_file(uploaded_file, Path(temp_dir))
        return _import_model_from_path(path)


def _import_ontology_upload_sync(uploaded_file, user_id: int | None, is_public: bool) -> str:
    with TemporaryDirectory() as temp_dir:
        path = _save_uploaded_file(uploaded_file, Path(temp_dir))
        return _import_ontology_from_path(path, user_id=user_id, is_public=is_public)


async def import_model_upload(uploaded_file) -> OntologyModel:
    pk = await sync_to_async(_import_model_upload_sync, thread_sensitive=True)(uploaded_file)
    return await OntologyModel.objects.prefetch_related("imports").aget(pk=pk)


async def import_ontology_upload(uploaded_file, *, user_id: int | None, is_public: bool) -> Ontology:
    pk = await sync_to_async(_import_ontology_upload_sync, thread_sensitive=True)(
        uploaded_file, user_id=user_id, is_public=is_public
    )
    return await Ontology.objects.prefetch_related("imports").aget(pk=pk)
