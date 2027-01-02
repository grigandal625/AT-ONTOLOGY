from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_applied_model
from at_ontology.apps.ontology_api.tests.helpers import load_base_model


class ModelImportsFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base = OntologyModel.objects.create(name="filter-base", label="Base")
        cls.mid = OntologyModel.objects.create(name="filter-mid", label="Mid")
        cls.mid.imports.add(cls.base)
        cls.app = OntologyModel.objects.create(name="filter-app", label="App")
        cls.app.imports.add(cls.mid)

    def setUp(self):
        self.client = APIClient()

    def test_repeated_imports_filter_returns_union(self):
        response = self.client.get(
            f"/api/ontology-models/?imports={self.base.id}&imports={self.mid.id}"
        )
        assert response.status_code == 200, response.content
        ids = [item["id"] for item in response.json()["results"]]
        assert str(self.mid.id) in ids
        assert str(self.app.id) in ids
        assert str(self.base.id) not in ids
        assert len(ids) == len(set(ids))

    def test_comma_imports_filter_returns_union(self):
        response = self.client.get(
            f"/api/ontology-models/?imports={self.base.id},{self.mid.id}"
        )
        assert response.status_code == 200, response.content
        ids = [item["id"] for item in response.json()["results"]]
        assert str(self.mid.id) in ids
        assert str(self.app.id) in ids
        assert str(self.base.id) not in ids

    def test_invalid_imports_uuid_returns_400(self):
        response = self.client.get("/api/ontology-models/?imports=not-a-uuid")
        assert response.status_code == 400
        assert "imports" in response.json()

    def test_imports_filter_combines_with_search_and_pagination(self):
        response = self.client.get(
            f"/api/ontology-models/?search=filter-mid&imports={self.base.id}&page_size=1"
        )
        assert response.status_code == 200, response.content
        data = response.json()
        assert data["count"] == 1
        assert [item["name"] for item in data["results"]] == ["filter-mid"]


class ImportsCascadeTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.base = load_base_model()
        self.applied = load_applied_model()
        self.base_node = VertexType.objects.get(ontology_model=self.base, name="Base.vertex_types.Node")
        self.base_dt = DataType.objects.get(ontology_model=self.base, name="Base.data_types.Text")
        self.base_link = RelationshipType.objects.get(
            ontology_model=self.base, name="Base.relationship_types.Link"
        )

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _patch_model_imports(self, model_id, import_ids):
        with auth_as(7, is_superuser=True):
            return self.client.patch(
                f"/api/ontology-models/{model_id}/",
                {"imports": import_ids},
                format="json",
                **self._headers(),
            )

    def test_remove_model_import_deletes_derived_types(self):
        response = self._patch_model_imports(self.applied.id, [])
        assert response.status_code == 200, response.content
        assert not self.applied.imports.exists()
        assert not DataType.objects.filter(ontology_model=self.applied).exists()
        assert not VertexType.objects.filter(ontology_model=self.applied).exists()
        assert not RelationshipType.objects.filter(ontology_model=self.applied).exists()
        assert DataType.objects.filter(pk=self.base_dt.pk).exists()
        assert VertexType.objects.filter(pk=self.base_node.pk).exists()

    def test_remove_model_import_cascades_to_dependent_models(self):
        mid = OntologyModel.objects.create(name="cascade-mid")
        mid.imports.add(self.base)
        app = OntologyModel.objects.create(name="cascade-app")
        app.imports.add(mid)
        mid_dt = DataType.objects.create(
            ontology_model=mid, name="Mid.data_types.Text", derived_from=self.base_dt
        )
        app_dt = DataType.objects.create(
            ontology_model=app, name="App.data_types.Text", derived_from=self.base_dt
        )
        response = self._patch_model_imports(mid.id, [])
        assert response.status_code == 200, response.content
        assert not DataType.objects.filter(pk=mid_dt.pk).exists()
        assert not DataType.objects.filter(pk=app_dt.pk).exists()

    def test_remove_ontology_import_deletes_vertices_relationships_assignments(self):
        other_model = OntologyModel.objects.create(name="cascade-other")
        other_type = VertexType.objects.create(
            ontology_model=other_model, name="Other.vertex_types.Node"
        )
        ontology = Ontology.objects.create(name="cascade-ontology")
        ontology.imports.add(self.base, other_model)
        base_vertex = Vertex.objects.create(ontology=ontology, name="base-v", type=self.base_node)
        other_vertex = Vertex.objects.create(ontology=ontology, name="other-v", type=other_type)
        rel = Relationship.objects.create(
            ontology=ontology,
            name="base-rel",
            type=self.base_link,
            source=base_vertex,
            target=base_vertex,
        )
        prop_def = VertexTypePropertyDefinition.objects.create(
            vertex_type=self.base_node, name="note", type=self.base_dt
        )
        art_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node, name="file", default_content=b"data"
        )
        default_artifact = VertexArtifactAssignment.objects.create(
            vertex=base_vertex, definition=art_def, path="a.txt", content=b"x"
        )
        prop = VertexPropertyAssignment.objects.create(
            vertex=base_vertex, definition=prop_def, value="x"
        )
        response = self.client.patch(
            f"/api/ontologies/{ontology.id}/",
            {"imports": [str(other_model.id)]},
            format="json",
        )
        assert response.status_code == 200, response.content
        assert not Vertex.objects.filter(pk=base_vertex.pk).exists()
        assert not Relationship.objects.filter(pk=rel.pk).exists()
        assert not VertexPropertyAssignment.objects.filter(pk=prop.pk).exists()
        assert not VertexArtifactAssignment.objects.filter(pk=default_artifact.pk).exists()
        assert Vertex.objects.filter(pk=other_vertex.pk).exists()
        assert ontology.imports.filter(pk=other_model.pk).exists()
        assert not ontology.imports.filter(pk=self.base.pk).exists()

    def test_imports_cascade_is_atomic_on_remaining_invalid_reference(self):
        own_type = VertexType.objects.create(
            ontology_model=self.applied, name="Applied.vertex_types.Own"
        )
        VertexTypePropertyDefinition.objects.create(
            vertex_type=own_type, name="external_type_prop", type=self.base_dt
        )
        response = self._patch_model_imports(self.applied.id, [])
        assert response.status_code == 400, response.content
        self.applied.refresh_from_db()
        assert self.applied.imports.filter(pk=self.base.pk).exists()
        assert VertexType.objects.filter(ontology_model=self.applied).exists()
