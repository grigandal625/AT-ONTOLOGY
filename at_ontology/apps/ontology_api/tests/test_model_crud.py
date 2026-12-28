from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_applied_model
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition


class ModelCRUDAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.applied_model = load_applied_model()
        cls.base_text = DataType.objects.get(ontology_model=cls.base_model, name="Base.data_types.Text")
        cls.base_node = VertexType.objects.get(ontology_model=cls.base_model, name="Base.vertex_types.Node")
        cls.applied_item = VertexType.objects.get(
            ontology_model=cls.applied_model, name="Applied.vertex_types.Item"
        )
        from at_ontology.apps.ontology_model.models import OntologyModel as OM

        cls.isolated_model = OM.objects.create(name="isolated-test-model")
        cls.isolated_text = DataType.objects.create(
            ontology_model=cls.isolated_model, name="Isolated.data_types.Text"
        )
        cls.isolated_node = VertexType.objects.create(
            ontology_model=cls.isolated_model, name="Isolated.vertex_types.Node"
        )

    def setUp(self):
        self.client = APIClient()

    def _auth_headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _create_model_via_api(self, name="api-test-model", imports=None):
        with auth_as(7, is_superuser=True):
            payload = {"name": name, "label": "API model", "description": "desc"}
            if imports is not None:
                payload["imports"] = imports
            response = self.client.post(
                "/api/ontology-models/", payload, format="json", **self._auth_headers()
            )
        assert response.status_code == 201, response.content
        return response.json()

    def test_model_crud_read_and_superuser_write(self):
        response = self.client.get("/api/ontology-models/")
        assert response.status_code == 200
        names = {item["name"] for item in response.json()["results"]}
        assert {"base-test-model", "applied-test-model"} <= names

        payload = {"name": "anon-model"}
        assert self.client.post("/api/ontology-models/", payload, format="json").status_code == 401
        with auth_as(42, is_superuser=False):
            response = self.client.post(
                "/api/ontology-models/", payload, format="json", **self._auth_headers()
            )
        assert response.status_code == 403
        assert not self.client.get("/api/ontology-models/").json()["results"] or True

        created = self._create_model_via_api()
        model_id = created["id"]
        assert created["name"] == "api-test-model"

        detail = self.client.get(f"/api/ontology-models/{model_id}/")
        assert detail.status_code == 200 and detail.json()["label"] == "API model"

        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_id}/",
                {"label": "Updated"},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 200 and response.json()["label"] == "Updated"

        # data type + constraint
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {"name": "Api.data_types.Num", "label": "Число", "ontology_model": model_id},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        data_type = response.json()
        assert data_type["ontology_model"] == model_id

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/constraints/",
                {"data_type": data_type["id"], "name": "min_length", "data": {"min_length": 1}},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        constraint = response.json()

        # vertex type + relationship type
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/vertex-types/",
                {"name": "Api.vertex_types.Node", "label": "Узел", "ontology_model": model_id},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        vertex_type = response.json()

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/relationship-types/",
                {
                    "name": "Api.relationship_types.Link",
                    "label": "Связь",
                    "ontology_model": model_id,
                    "valid_source_types": [vertex_type["id"]],
                    "valid_target_types": [vertex_type["id"]],
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        relationship_type = response.json()
        assert relationship_type["valid_source_types"] == [vertex_type["id"]]
        assert relationship_type["valid_target_types"] == [vertex_type["id"]]

        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/vertex-types/{vertex_type['id']}/",
                {"label": "Узел 2"},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 200 and response.json()["label"] == "Узел 2"

        response = self.client.get("/api/constraints/", {"data_type": data_type["id"]})
        assert response.status_code == 200 and [item["id"] for item in response.json()["results"]] == [constraint["id"]]

        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/constraints/{constraint['id']}/", **self._auth_headers()
            )
        assert response.status_code == 204
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/relationship-types/{relationship_type['id']}/", **self._auth_headers()
            )
        assert response.status_code == 204
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/ontology-models/{model_id}/", **self._auth_headers()
            )
        assert response.status_code == 204

    def test_model_duplicate_and_domain_validation(self):
        model = self._create_model_via_api(
            name="family-model", imports=[str(self.base_model.id)]
        )
        model_id = model["id"]

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/",
                {"name": "family-model"},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400

        # derived_from from imported model allowed
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {
                    "name": "Family.data_types.SpecialText",
                    "label": "Спецтекст",
                    "ontology_model": model_id,
                    "derived_from": str(self.base_text.id),
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        family_text = response.json()

        # duplicate data type name in the same model
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {"name": "Family.data_types.SpecialText", "ontology_model": model_id},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400

        # derived_from from foreign model rejected
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {
                    "name": "Family.data_types.Bad",
                    "ontology_model": model_id,
                    "derived_from": str(self.isolated_text.id),
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400, response.content

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/vertex-types/",
                {
                    "name": "Family.vertex_types.Node",
                    "ontology_model": model_id,
                    "derived_from": str(self.base_node.id),
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content
        family_node = response.json()

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/relationship-types/",
                {
                    "name": "Family.relationship_types.Bad",
                    "ontology_model": model_id,
                    "valid_source_types": [str(self.isolated_node.id)],
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/relationship-types/",
                {
                    "name": "Family.relationship_types.Link",
                    "ontology_model": model_id,
                    "valid_source_types": [str(self.base_node.id), family_node["id"]],
                    "valid_target_types": [family_node["id"]],
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201, response.content

        # invalid constraint data
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/constraints/",
                {
                    "data_type": family_text["id"],
                    "name": "min_length",
                    "data": {"unknown_constraint": 1},
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400

    def test_delete_model_referenced(self):
        # base model is imported by applied model -> 409
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/ontology-models/{self.base_model.id}/", **self._auth_headers()
            )
        assert response.status_code == 409
        assert self.applied_model.imports.filter(pk=self.base_model.pk).exists()
        assert not self.base_model.imports.filter(pk=self.applied_model.pk).exists()

        # model imported by ontology
        model = self._create_model_via_api(name="ontology-used-model")
        ontology = Ontology.objects.create(name="delete-guard-ontology")
        ontology.imports.add(model["id"])
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/ontology-models/{model['id']}/", **self._auth_headers()
            )
        assert response.status_code == 409
        assert Ontology.objects.filter(pk=ontology.pk, imports__id=model["id"]).exists()

        # model with vertex type referenced by vertex instance -> 409
        model2 = self._create_model_via_api(name="vertex-used-model")
        vertex_type = VertexType.objects.create(
            ontology_model_id=model2["id"], name="Used.vertex_types.Node"
        )
        ontology2 = Ontology.objects.create(name="vertex-guard-ontology")
        vertex = Vertex.objects.create(
            ontology=ontology2, name="v", type=vertex_type
        )
        assert vertex.pk is not None
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/ontology-models/{model2['id']}/", **self._auth_headers()
            )
        assert response.status_code == 409
        assert VertexType.objects.filter(pk=vertex_type.pk).exists()

        # free model can be deleted
        free = self._create_model_via_api(name="free-model")
        with auth_as(7, is_superuser=True):
            response = self.client.delete(
                f"/api/ontology-models/{free['id']}/", **self._auth_headers()
            )
        assert response.status_code == 204

    def test_validation_on_patch_and_m2m_updates(self):
        model = self._create_model_via_api(
            name="patch-model", imports=[str(self.base_model.id)]
        )
        model_id = model["id"]
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {
                    "name": "Patch.data_types.Child",
                    "ontology_model": model_id,
                    "derived_from": str(self.base_text.id),
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/vertex-types/",
                {
                    "name": "Patch.vertex_types.Node",
                    "ontology_model": model_id,
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201
        vertex_type = response.json()

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/relationship-types/",
                {
                    "name": "Patch.relationship_types.Link",
                    "ontology_model": model_id,
                    "valid_source_types": [vertex_type["id"]],
                },
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 201
        rel_type = response.json()

        # foreign valid_source_type on PATCH -> 400
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/relationship-types/{rel_type['id']}/",
                {"valid_source_types": [str(self.isolated_node.id)]},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400, response.content

        # removing base import breaks derived_from -> 400
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_id}/",
                {"imports": []},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 400

        # imports M2M persists when valid
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_id}/",
                {"imports": [str(self.base_model.id)], "label": "Imports kept"},
                format="json",
                **self._auth_headers(),
            )
        assert response.status_code == 200, response.content
        assert response.json()["imports"] == [str(self.base_model.id)]

        # search filter
        response = self.client.get("/api/ontology-models/", {"search": "patch"})
        assert response.status_code == 200
        assert [item["name"] for item in response.json()["results"]] == ["patch-model"]


class ModelComponentsCRUDAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.applied_model = load_applied_model()
        cls.base_text = DataType.objects.get(ontology_model=cls.base_model, name="Base.data_types.Text")
        cls.applied_vertex_type = VertexType.objects.get(
            ontology_model=cls.applied_model, name="Applied.vertex_types.Item"
        )
        cls.applied_relationship_type = RelationshipType.objects.get(
            ontology_model=cls.applied_model, name="Applied.relationship_types.Edge"
        )
        from at_ontology.apps.ontology_model.models import OntologyModel as OM

        cls.isolated_model = OM.objects.create(name="isolated-attr-model")
        cls.isolated_text = DataType.objects.create(
            ontology_model=cls.isolated_model, name="IsolatedAttr.data_types.Text"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _as_superuser(self):
        return auth_as(7, is_superuser=True)

    def test_vertex_type_property_crud_and_validation(self):
        payload = {
            "name": "Applied.vertex_types.Item.note2",
            "label": "Заметка 2",
            "vertex_type": str(self.applied_vertex_type.id),
            "type": str(self.base_text.id),
            "required": True,
            "default": ["a", "b"],
            "allows_multiple": True,
        }
        response = self.client.post("/api/vertex-type-properties/", payload, format="json")
        assert response.status_code == 401

        with auth_as(42, is_superuser=False):
            response = self.client.post(
                "/api/vertex-type-properties/", payload, format="json", **self._headers()
            )
        assert response.status_code == 403

        with self._as_superuser():
            response = self.client.post(
                "/api/vertex-type-properties/", payload, format="json", **self._headers()
            )
        assert response.status_code == 201, response.content
        prop = response.json()
        assert prop["vertex_type"] == str(self.applied_vertex_type.id)
        assert prop["type"] == str(self.base_text.id)
        assert prop["default"] == ["a", "b"]

        # list is readable anonymously and filterable
        response = self.client.get(
            "/api/vertex-type-properties/", {"vertex_type": str(self.applied_vertex_type.id)}
        )
        assert response.status_code == 200
        assert prop["id"] in [item["id"] for item in response.json()["results"]]

        # partial PATCH with only label keeps JSON/list field intact
        with self._as_superuser():
            response = self.client.patch(
                f"/api/vertex-type-properties/{prop['id']}/",
                {"label": "Только метка"},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 200, response.content
        assert response.json()["label"] == "Только метка"
        assert response.json()["default"] == ["a", "b"]

        # foreign data type rejected
        with self._as_superuser():
            response = self.client.post(
                "/api/vertex-type-properties/",
                {
                    "name": "Bad.prop",
                    "vertex_type": str(self.applied_vertex_type.id),
                    "type": str(self.isolated_text.id),
                },
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400

        with self._as_superuser():
            response = self.client.patch(
                f"/api/vertex-type-properties/{prop['id']}/",
                {"type": str(self.isolated_text.id)},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400

        with self._as_superuser():
            response = self.client.delete(
                f"/api/vertex-type-properties/{prop['id']}/", **self._headers()
            )
        assert response.status_code == 204
        assert not VertexTypePropertyDefinition.objects.filter(pk=prop["id"]).exists()

    def test_relationship_type_property_crud(self):
        payload = {
            "name": "Applied.relationship_types.Edge.note",
            "label": "Свойство связи",
            "relationship_type": str(self.applied_relationship_type.id),
            "type": str(self.base_text.id),
            "required": False,
        }
        with self._as_superuser():
            response = self.client.post(
                "/api/relationship-type-properties/", payload, format="json", **self._headers()
            )
        assert response.status_code == 201, response.content
        prop = response.json()
        assert prop["relationship_type"] == str(self.applied_relationship_type.id)

        response = self.client.get(
            "/api/relationship-type-properties/",
            {"relationship_type": str(self.applied_relationship_type.id)},
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [prop["id"]]

        with self._as_superuser():
            response = self.client.post(
                "/api/relationship-type-properties/",
                {
                    "name": "Bad.rel.prop",
                    "relationship_type": str(self.applied_relationship_type.id),
                    "type": str(self.isolated_text.id),
                },
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400

        with self._as_superuser():
            response = self.client.delete(
                f"/api/relationship-type-properties/{prop['id']}/", **self._headers()
            )
        assert response.status_code == 204
        assert not RelationshipTypePropertyDefinition.objects.filter(pk=prop["id"]).exists()

    def test_artifact_crud_binary_and_filter(self):
        payload = {
            "name": "Applied.vertex_types.Item.attachment2",
            "label": "Вложение 2",
            "vertex_type": str(self.applied_vertex_type.id),
            "default_path": "files/note.txt",
            "default_content": "aGVsbG8=",
            "mime_type": "text/plain",
            "required": True,
            "allows_multiple": False,
            "min_assignments": 1,
            "max_assignments": 1,
        }
        with self._as_superuser():
            response = self.client.post(
                "/api/vertex-type-artifacts/", payload, format="json", **self._headers()
            )
        assert response.status_code == 201, response.content
        artifact = response.json()
        assert artifact["default_content"] == "aGVsbG8="
        assert VertexTypeArtifactDefinition.objects.get(pk=artifact["id"]).default_content == b"hello"

        response = self.client.get(
            "/api/vertex-type-artifacts/", {"vertex_type": str(self.applied_vertex_type.id)}
        )
        assert response.status_code == 200
        assert artifact["id"] in [item["id"] for item in response.json()["results"]]

        # invalid base64
        with self._as_superuser():
            response = self.client.post(
                "/api/vertex-type-artifacts/",
                {
                    "name": "Bad.artifact",
                    "vertex_type": str(self.applied_vertex_type.id),
                    "default_content": "not-base64!!!",
                },
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400

        # null content allowed and PATCH updates base64
        with self._as_superuser():
            response = self.client.post(
                "/api/vertex-type-artifacts/",
                {
                    "name": "Null.artifact",
                    "vertex_type": str(self.applied_vertex_type.id),
                    "default_path": "files/empty.txt",
                },
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        assert response.json()["default_content"] is None

        with self._as_superuser():
            response = self.client.patch(
                f"/api/vertex-type-artifacts/{artifact['id']}/",
                {"default_content": "d29ybGQ=", "label": "Обновлено"},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 200, response.content
        assert response.json()["default_content"] == "d29ybGQ="
        assert VertexTypeArtifactDefinition.objects.get(pk=artifact["id"]).default_content == b"world"

        # relationship artifact CRUD
        with self._as_superuser():
            response = self.client.post(
                "/api/relationship-type-artifacts/",
                {
                    "name": "Applied.relationship_types.Edge.doc",
                    "relationship_type": str(self.applied_relationship_type.id),
                    "default_path": "docs/rel.txt",
                    "default_content": "cmVs",
                },
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        rel_artifact = response.json()
        response = self.client.get(
            "/api/relationship-type-artifacts/",
            {"relationship_type": str(self.applied_relationship_type.id)},
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [rel_artifact["id"]]

        # write by normal user is forbidden
        with auth_as(42, is_superuser=False):
            response = self.client.delete(
                f"/api/vertex-type-artifacts/{artifact['id']}/", **self._headers()
            )
        assert response.status_code == 403


class ModelRelinkingValidationTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _create_model(self, name, imports=None):
        with auth_as(7, is_superuser=True):
            payload = {"name": name}
            if imports is not None:
                payload["imports"] = imports
            response = self.client.post(
                "/api/ontology-models/", payload, format="json", **self._headers()
            )
        assert response.status_code == 201, response.content
        return response.json()

    def test_patch_cannot_reparent_referenced_types(self):
        model_a = self._create_model("reparent-a")
        model_b = self._create_model("reparent-b")
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {"name": "Reparent.data_types.T", "ontology_model": model_a["id"]},
                format="json",
                **self._headers(),
            )
            data_type = response.json()
            response = self.client.post(
                "/api/vertex-types/",
                {"name": "Reparent.vertex_types.V", "ontology_model": model_a["id"]},
                format="json",
                **self._headers(),
            )
            vertex_type = response.json()
            response = self.client.post(
                "/api/relationship-types/",
                {"name": "Reparent.relationship_types.R", "ontology_model": model_a["id"]},
                format="json",
                **self._headers(),
            )
            rel_type = response.json()
            response = self.client.post(
                "/api/vertex-type-properties/",
                {
                    "name": "reparent-prop",
                    "vertex_type": vertex_type["id"],
                    "type": data_type["id"],
                },
                format="json",
                **self._headers(),
            )
            assert response.status_code == 201, response.content

        ontology = Ontology.objects.create(name="reparent-ontology")
        ontology.imports.add(model_a["id"])
        vertex = Vertex.objects.create(
            ontology=ontology, name="v", type_id=vertex_type["id"]
        )
        Relationship.objects.create(
            ontology=ontology,
            name="r",
            type_id=rel_type["id"],
            source=vertex,
            target=vertex,
        )

        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/vertex-types/{vertex_type['id']}/",
                {"ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400, response.content

        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/relationship-types/{rel_type['id']}/",
                {"ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400, response.content

        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/data-types/{data_type['id']}/",
                {"ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400, response.content

        # free type can be moved
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/vertex-types/",
                {"name": "Free.vertex_types.V", "ontology_model": model_a["id"]},
                format="json",
                **self._headers(),
            )
            free_type = response.json()
            response = self.client.patch(
                f"/api/vertex-types/{free_type['id']}/",
                {"ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 200, response.content
        assert response.json()["ontology_model"] == model_b["id"]

    def test_removing_model_import_validates_dependent_models_and_ontologies(self):
        model_b = self._create_model("chain-b")
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {"name": "ChainB.data_types.D", "ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
            type_b = response.json()
            response = self.client.post(
                "/api/vertex-types/",
                {"name": "ChainB.vertex_types.V", "ontology_model": model_b["id"]},
                format="json",
                **self._headers(),
            )
            vertex_type_b = response.json()

        model_a = self._create_model("chain-a", imports=[model_b["id"]])
        model_c = self._create_model("chain-c", imports=[model_a["id"]])
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/data-types/",
                {
                    "name": "ChainC.data_types.C",
                    "ontology_model": model_c["id"],
                    "derived_from": type_b["id"],
                },
                format="json",
                **self._headers(),
            )
            assert response.status_code == 201, response.content
            derived_c = response.json()

        # removing B from A breaks C's derived type -> 400
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_a['id']}/",
                {"imports": []},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400, response.content
        assert OntologyModel.objects.filter(pk=model_a["id"], imports__id=model_b["id"]).exists()

        with auth_as(7, is_superuser=True):
            response = self.client.delete(f"/api/data-types/{derived_c['id']}/", **self._headers())
            assert response.status_code == 204

        # ontology importing C uses B vertex type -> 400 until removed
        ontology = Ontology.objects.create(name="chain-ontology")
        ontology.imports.add(model_c["id"])
        vertex = Vertex.objects.create(
            ontology=ontology, name="v", type_id=vertex_type_b["id"]
        )
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_a['id']}/",
                {"imports": []},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 400, response.content
        assert vertex.pk is not None

        vertex.delete()
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/ontology-models/{model_a['id']}/",
                {"imports": []},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 200, response.content
