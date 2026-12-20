from pathlib import Path

MODEL_DEFINITIONS_DIR = Path(__file__).resolve().parent

STANDARD_MODEL_FILES = (
    "normative-types.mdl.yaml",
    "applied-course-discipline-types-v20_12_2026.mdl.yaml",
)


def _read_model_name(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("name:"):
            return stripped.split(":", 1)[1].strip().strip('"').strip("'")
    raise ValueError(f"Model name not found in {path}")


def get_standard_model_files() -> list[Path]:
    return [MODEL_DEFINITIONS_DIR / filename for filename in STANDARD_MODEL_FILES]


def get_standard_models() -> list[tuple[str, Path]]:
    return [(_read_model_name(path), path) for path in get_standard_model_files()]


def load_standard_models_if_missing() -> list[str]:
    from django.core.management import call_command

    from at_ontology.apps.ontology_model.models import OntologyModel

    loaded = []
    for model_name, path in get_standard_models():
        if not OntologyModel.objects.filter(name=model_name).exists():
            call_command("load_ontology_model", file=str(path))
            loaded.append(model_name)
    return loaded
