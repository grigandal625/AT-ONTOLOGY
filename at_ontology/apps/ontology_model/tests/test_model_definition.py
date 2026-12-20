from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import VertexType

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
MODEL_PATH = Path(__file__).resolve().parents[3] / "model_definitions" / "applied-course-discipline-types-v20_12_2026.mdl.yaml"


class CourseDisciplineModelDefinitionTest(TestCase):
    def test_load_versioned_model(self):
        call_command("load_ontology_model", file=str(FIXTURES_DIR / "normative-types" / "types.mdl.yaml"))
        call_command("load_ontology_model", file=str(MODEL_PATH))
        model = OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")
        names = set(model.vertex_types.values_list("name", flat=True))
        assert {
            "CourceDiscipline.vertex_types.CourseElement",
            "CourceDiscipline.vertex_types.Competence",
            "CourceDiscipline.vertex_types.Section",
            "CourceDiscipline.vertex_types.Subsection",
            "CourceDiscipline.vertex_types.Topic",
            "CourceDiscipline.vertex_types.Subtopic",
        } <= names
        for name in ["Section", "Subsection", "Topic", "Subtopic"]:
            vt = VertexType.objects.get(
                ontology_model=model, name=f"CourceDiscipline.vertex_types.{name}"
            )
            assert vt.derived_from.name == "CourceDiscipline.vertex_types.CourseElement"
