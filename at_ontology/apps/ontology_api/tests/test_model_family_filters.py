from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_applied_model
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType


class ModelFamilyFilterAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.applied_model = load_applied_model()
        cls.applied_vertex_type = VertexType.objects.get(
            ontology_model=cls.applied_model, name="Applied.vertex_types.Item"
        )
        cls.base_vertex_type = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )
        cls.applied_relationship_type = RelationshipType.objects.get(
            ontology_model=cls.applied_model, name="Applied.relationship_types.Edge"
        )
        cls.base_relationship_type = RelationshipType.objects.get(
            ontology_model=cls.base_model, name="Base.relationship_types.Link"
        )
        cls.applied_data_type = DataType.objects.get(
            ontology_model=cls.applied_model, name="Applied.data_types.Word"
        )
        cls.base_data_type = DataType.objects.get(
            ontology_model=cls.base_model, name="Base.data_types.Text"
        )

        cls.isolated_model = OntologyModel.objects.create(name="filter-isolated-model")
        cls.isolated_vertex_type = VertexType.objects.create(
            ontology_model=cls.isolated_model, name="Isolated.vertex_types.Node"
        )
        cls.isolated_relationship_type = RelationshipType.objects.create(
            ontology_model=cls.isolated_model, name="Isolated.relationship_types.Link"
        )
        cls.isolated_data_type = DataType.objects.create(
            ontology_model=cls.isolated_model, name="Isolated.data_types.Text"
        )

        cls.applied_ontology = Ontology.objects.create(name="filter-applied-ontology")
        cls.applied_ontology.imports.add(cls.applied_model)
        cls.empty_ontology = Ontology.objects.create(name="filter-empty-ontology")
        cls.private_ontology = Ontology.objects.create(
            name="filter-private-ontology", user_id=42
        )
        cls.private_ontology.imports.add(cls.applied_model)

    def setUp(self):
        self.client = APIClient()

    def _ids(self, url, params):
        response = self.client.get(url, params)
        assert response.status_code == 200, response.content
        return {item["id"] for item in response.json()["results"]}

    def test_ontology_filter_includes_transitive_family_and_excludes_foreign(self):
        params = {"ontology": str(self.applied_ontology.id)}
        assert self._ids("/api/vertex-types/", params) == {
            str(self.applied_vertex_type.id),
            str(self.base_vertex_type.id),
        }
        assert self._ids("/api/relationship-types/", params) == {
            str(self.applied_relationship_type.id),
            str(self.base_relationship_type.id),
        }
        assert self._ids("/api/data-types/", params) == {
            str(self.applied_data_type.id),
            str(self.base_data_type.id),
        }

    def test_ontology_filter_empty_family(self):
        assert self._ids("/api/vertex-types/", {"ontology": str(self.empty_ontology.id)}) == set()
        assert self._ids("/api/relationship-types/", {"ontology": str(self.empty_ontology.id)}) == set()
        assert self._ids("/api/data-types/", {"ontology": str(self.empty_ontology.id)}) == set()

    def test_include_imports_for_model(self):
        params = {
            "ontology_model": str(self.applied_model.id),
            "include_imports": "true",
        }
        assert self._ids("/api/vertex-types/", params) == {
            str(self.applied_vertex_type.id),
            str(self.base_vertex_type.id),
        }
        assert self._ids("/api/relationship-types/", params) == {
            str(self.applied_relationship_type.id),
            str(self.base_relationship_type.id),
        }
        assert self._ids("/api/data-types/", params) == {
            str(self.applied_data_type.id),
            str(self.base_data_type.id),
        }

        exact = self._ids(
            "/api/vertex-types/", {"ontology_model": str(self.applied_model.id)}
        )
        assert exact == {str(self.applied_vertex_type.id)}

    def test_filters_combine_with_search(self):
        ids = self._ids(
            "/api/vertex-types/",
            {"ontology": str(self.applied_ontology.id), "search": "Applied"},
        )
        assert ids == {str(self.applied_vertex_type.id)}

    def test_invalid_parameters_and_access(self):
        assert (
            self.client.get("/api/vertex-types/", {"ontology": "bad"}).status_code
            == 400
        )
        assert (
            self.client.get(
                "/api/vertex-types/", {"ontology_model": "bad"}
            ).status_code
            == 400
        )
        assert (
            self.client.get(
                "/api/vertex-types/",
                {
                    "ontology_model": str(self.applied_model.id),
                    "include_imports": "maybe",
                },
            ).status_code
            == 400
        )
        assert (
            self.client.get(
                "/api/vertex-types/", {"include_imports": "true"}
            ).status_code
            == 400
        )
        assert (
            self.client.get(
                "/api/vertex-types/", {"ontology": "00000000-0000-0000-0000-000000000000"}
            ).status_code
            == 404
        )
        assert (
            self.client.get(
                "/api/vertex-types/", {"ontology": str(self.private_ontology.id)}
            ).status_code
            == 404
        )
        with auth_as(7):
            assert (
                self.client.get(
                    "/api/vertex-types/",
                    {"ontology": str(self.private_ontology.id)},
                    HTTP_AUTHORIZATION="Token tok",
                ).status_code
                == 404
            )
        with auth_as(42):
            response = self.client.get(
                "/api/vertex-types/",
                {"ontology": str(self.private_ontology.id)},
                HTTP_AUTHORIZATION="Token tok",
            )
            assert response.status_code == 200
            assert {item["id"] for item in response.json()["results"]} == {
                str(self.applied_vertex_type.id),
                str(self.base_vertex_type.id),
            }
