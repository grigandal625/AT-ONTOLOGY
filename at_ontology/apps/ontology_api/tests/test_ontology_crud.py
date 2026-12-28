from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import VertexType


class OntologyCRUDAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.base_node = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _create_public(self, name="Public ontology", imports=None):
        payload = {"name": name}
        if imports is not None:
            payload["imports"] = imports
        response = self.client.post("/api/ontologies/", payload, format="json")
        assert response.status_code == 201, response.content
        return response.json()

    def _create_personal(self, user_id=42, name="Personal ontology", imports=None):
        payload = {"name": name, "is_public": False}
        if imports is not None:
            payload["imports"] = imports
        with auth_as(user_id):
            response = self.client.post("/api/ontologies/", payload, format="json", **self._headers())
        assert response.status_code == 201, response.content
        return response.json()

    def test_ontology_list_visibility_and_scope(self):
        public = self._create_public(name="Public ontology")
        personal = self._create_personal(user_id=42, name="Personal ontology")

        response = self.client.get("/api/ontologies/")
        assert response.status_code == 200
        public_ids = [item["id"] for item in response.json()["results"]]
        assert public["id"] in public_ids
        assert personal["id"] not in public_ids

        response = self.client.get("/api/ontologies/", {"scope": "public"})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [public["id"]]

        response = self.client.get("/api/ontologies/", {"scope": "personal"})
        assert response.status_code == 200 and response.json()["results"] == []

        with auth_as(42):
            response = self.client.get("/api/ontologies/", **self._headers())
            assert response.status_code == 200
            ids = [item["id"] for item in response.json()["results"]]
            assert public["id"] in ids and personal["id"] in ids

            response = self.client.get(
                "/api/ontologies/", {"scope": "personal"}, **self._headers()
            )
            assert response.status_code == 200
            assert [item["id"] for item in response.json()["results"]] == [personal["id"]]

        with auth_as(7):
            response = self.client.get("/api/ontologies/", **self._headers())
            assert personal["id"] not in [item["id"] for item in response.json()["results"]]

        # detail access
        assert self.client.get(f"/api/ontologies/{personal['id']}/").status_code == 404
        with auth_as(7):
            assert (
                self.client.get(
                    f"/api/ontologies/{personal['id']}/", **self._headers()
                ).status_code
                == 404
            )
        with auth_as(42):
            response = self.client.get(f"/api/ontologies/{personal['id']}/", **self._headers())
            assert response.status_code == 200
            assert response.json()["is_public"] is False
            assert response.json()["user_id"] == 42

        assert self.client.get(f"/api/ontologies/{public['id']}/").status_code == 200

    def test_ontology_create_defaults_and_permissions(self):
        response = self.client.post(
            "/api/ontologies/",
            {"name": "Anon public", "imports": [str(self.base_model.id)]},
            format="json",
        )
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["user_id"] is None and body["is_public"] is True
        assert body["imports"] == [str(self.base_model.id)]

        response = self.client.post(
            "/api/ontologies/", {"name": "Anon personal", "is_public": False}, format="json"
        )
        assert response.status_code == 401
        assert not Ontology.objects.filter(name="Anon personal").exists()

        with auth_as(42):
            response = self.client.post(
                "/api/ontologies/", {"name": "Default personal"}, format="json", **self._headers()
            )
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["user_id"] == 42 and body["is_public"] is False

        with auth_as(42):
            response = self.client.post(
                "/api/ontologies/",
                {"name": "Explicit public", "is_public": True},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        assert response.json()["user_id"] is None
        assert response.json()["is_public"] is True

        count = Ontology.objects.count()
        response = self.client.post(
            "/api/ontologies/", {"name": "Anon public"}, format="json"
        )
        assert response.status_code == 400
        assert Ontology.objects.count() == count

    def test_ontology_update_delete_rights_and_readonly_fields(self):
        public = self._create_public(name="Public editable")
        personal = self._create_personal(name="Personal editable")
        self._create_public(name="Taken name")

        # public editable by anonymous
        response = self.client.patch(
            f"/api/ontologies/{public['id']}/", {"label": "Public label"}, format="json"
        )
        assert response.status_code == 200 and response.json()["label"] == "Public label"
        assert self.client.delete(f"/api/ontologies/{public['id']}/").status_code == 204

        # personal only by owner
        assert (
            self.client.patch(
                f"/api/ontologies/{personal['id']}/", {"label": "hack"}, format="json"
            ).status_code
            == 404
        )
        assert self.client.delete(f"/api/ontologies/{personal['id']}/").status_code == 404
        with auth_as(7):
            assert (
                self.client.patch(
                    f"/api/ontologies/{personal['id']}/",
                    {"label": "hack"},
                    format="json",
                    **self._headers(),
                ).status_code
                == 404
            )
            assert (
                self.client.delete(
                    f"/api/ontologies/{personal['id']}/", **self._headers()
                ).status_code
                == 404
            )

        with auth_as(42):
            response = self.client.patch(
                f"/api/ontologies/{personal['id']}/",
                {"label": "Owner label", "is_public": False, "user_id": 999},
                format="json",
                **self._headers(),
            )
            assert response.status_code == 200, response.content
            body = response.json()
            assert body["label"] == "Owner label"
            assert body["user_id"] == 42 and body["is_public"] is False

            response = self.client.patch(
                f"/api/ontologies/{personal['id']}/",
                {"is_public": True},
                format="json",
                **self._headers(),
            )
            assert response.status_code == 200
            assert response.json()["user_id"] == 42 and response.json()["is_public"] is False

            response = self.client.patch(
                f"/api/ontologies/{personal['id']}/",
                {"name": "Taken name"},
                format="json",
                **self._headers(),
            )
            assert response.status_code == 400

            response = self.client.delete(
                f"/api/ontologies/{personal['id']}/", **self._headers()
            )
            assert response.status_code == 204

    def test_ontology_imports_consistency(self):
        ontology = self._create_public(
            name="Imports ontology", imports=[str(self.base_model.id)]
        )
        vertex = Vertex.objects.create(
            ontology_id=ontology["id"], name="v1", type=self.base_node
        )

        response = self.client.patch(
            f"/api/ontologies/{ontology['id']}/", {"imports": []}, format="json"
        )
        assert response.status_code == 400
        assert Ontology.objects.filter(pk=ontology["id"], imports__id=self.base_model.id).exists()
        assert Vertex.objects.filter(pk=vertex.pk).exists()

        vertex.delete()
        response = self.client.patch(
            f"/api/ontologies/{ontology['id']}/", {"imports": []}, format="json"
        )
        assert response.status_code == 200, response.content
        assert response.json()["imports"] == []

        response = self.client.patch(
            f"/api/ontologies/{ontology['id']}/",
            {"imports": ["00000000-0000-0000-0000-000000000000"]},
            format="json",
        )
        assert response.status_code == 400


from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology_model.models import DataType
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition


class OntologyChildrenCRUDAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.base_node = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )
        cls.base_second_node = VertexType.objects.create(
            ontology_model=cls.base_model, name="Base.vertex_types.SecondNode"
        )
        cls.base_link = RelationshipType.objects.get(
            ontology_model=cls.base_model, name="Base.relationship_types.Link"
        )
        cls.base_text = DataType.objects.create(
            ontology_model=cls.base_model, name="Base.data_types.ExtraText"
        )
        cls.vertex_prop_def = VertexTypePropertyDefinition.objects.create(
            vertex_type=cls.base_node, name="vertex-prop", type=cls.base_text
        )
        cls.vertex_artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=cls.base_node, name="vertex-artifact", default_path="files/v.txt"
        )
        cls.rel_prop_def = RelationshipTypePropertyDefinition.objects.create(
            relationship_type=cls.base_link, name="rel-prop", type=cls.base_text
        )
        cls.rel_artifact_def = RelationshipTypeArtifactDefinition.objects.create(
            relationship_type=cls.base_link, name="rel-artifact", default_path="files/r.txt"
        )
        cls.isolated_model = OntologyModel.objects.create(name="isolated-child-model")
        cls.isolated_node = VertexType.objects.create(
            ontology_model=cls.isolated_model, name="IsolatedChild.vertex_types.Node"
        )
        cls.isolated_link = RelationshipType.objects.create(
            ontology_model=cls.isolated_model, name="IsolatedChild.relationship_types.Link"
        )
        cls.isolated_vertex_prop = VertexTypePropertyDefinition.objects.create(
            vertex_type=cls.isolated_node, name="isolated-vertex-prop"
        )
        cls.isolated_rel_prop = RelationshipTypePropertyDefinition.objects.create(
            relationship_type=cls.isolated_link, name="isolated-rel-prop"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _create_ontology(self, name="Child ontology", imports=None, user_id=None):
        if user_id is None:
            response = self.client.post(
                "/api/ontologies/",
                {"name": name, "imports": [str(self.base_model.id)] if imports is None else imports},
                format="json",
            )
        else:
            with auth_as(user_id):
                response = self.client.post(
                    "/api/ontologies/",
                    {
                        "name": name,
                        "is_public": False,
                        "imports": [str(self.base_model.id)] if imports is None else imports,
                    },
                    format="json",
                    **self._headers(),
                )
        assert response.status_code == 201, response.content
        return response.json()

    def _create_vertex(self, ontology_id, name="v1", type_id=None, user_id=None):
        payload = {
            "ontology": ontology_id,
            "name": name,
            "type": str(type_id or self.base_node.id),
        }
        if user_id is None:
            response = self.client.post("/api/vertices/", payload, format="json")
        else:
            with auth_as(user_id):
                response = self.client.post(
                    "/api/vertices/", payload, format="json", **self._headers()
                )
        return response

    def test_vertices_crud_and_permissions(self):
        ontology = self._create_ontology(name="Vertices ontology")
        response = self._create_vertex(ontology["id"], name="v1")
        assert response.status_code == 201, response.content
        vertex = response.json()
        assert vertex["ontology"] == ontology["id"]
        assert vertex["type"] == str(self.base_node.id)

        # duplicate name in ontology
        response = self._create_vertex(ontology["id"], name="v1")
        assert response.status_code == 400
        # foreign vertex type
        response = self._create_vertex(ontology["id"], name="bad", type_id=self.isolated_node.id)
        assert response.status_code == 400

        # personal ontology is protected
        personal = self._create_ontology(name="Personal children", user_id=42)
        response = self._create_vertex(personal["id"], name="secret")
        assert response.status_code == 404
        with auth_as(7):
            response = self.client.post(
                "/api/vertices/",
                {"ontology": personal["id"], "name": "hack", "type": str(self.base_node.id)},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 404
        with auth_as(42):
            response = self.client.post(
                "/api/vertices/",
                {"ontology": personal["id"], "name": "own", "type": str(self.base_node.id)},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        own_id = response.json()["id"]

        response = self.client.get("/api/vertices/", {"ontology": personal["id"]})
        assert response.status_code == 200 and response.json()["results"] == []
        with auth_as(42):
            response = self.client.get(
                "/api/vertices/", {"ontology": personal["id"]}, **self._headers()
            )
            assert response.status_code == 200
            assert [item["id"] for item in response.json()["results"]] == [own_id]

        # public vertex patch/delete by anonymous
        response = self.client.patch(
            f"/api/vertices/{vertex['id']}/", {"label": "V label"}, format="json"
        )
        assert response.status_code == 200 and response.json()["label"] == "V label"
        response = self.client.patch(
            f"/api/vertices/{vertex['id']}/",
            {"type": str(self.isolated_node.id)},
            format="json",
        )
        assert response.status_code == 400
        assert self.client.delete(f"/api/vertices/{vertex['id']}/").status_code == 204

    def test_relationships_crud_and_validation(self):
        ontology = self._create_ontology(name="Relations ontology")
        v1 = self._create_vertex(ontology["id"], name="v1").json()
        v2 = self._create_vertex(ontology["id"], name="v2").json()
        other_ontology = self._create_ontology(name="Other relations ontology")
        foreign_vertex = self._create_vertex(other_ontology["id"], name="fv").json()

        payload = {
            "ontology": ontology["id"],
            "name": "r1",
            "type": str(self.base_link.id),
            "source": v1["id"],
            "target": v2["id"],
        }
        response = self.client.post("/api/relationships/", payload, format="json")
        assert response.status_code == 201, response.content
        relationship = response.json()
        assert relationship["source"] == v1["id"]
        assert relationship["target"] == v2["id"]

        response = self.client.get(
            "/api/relationships/",
            {"ontology": ontology["id"], "type": str(self.base_link.id), "source": v1["id"]},
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [relationship["id"]]

        # duplicate name
        response = self.client.post("/api/relationships/", payload, format="json")
        assert response.status_code == 400
        # foreign source vertex
        bad = dict(payload, name="r2", source=foreign_vertex["id"])
        response = self.client.post("/api/relationships/", bad, format="json")
        assert response.status_code == 400
        # foreign relationship type
        bad = dict(payload, name="r3", type=str(self.isolated_link.id))
        response = self.client.post("/api/relationships/", bad, format="json")
        assert response.status_code == 400

        assert self.client.delete(f"/api/relationships/{relationship['id']}/").status_code == 204
        assert not Relationship.objects.filter(pk=relationship["id"]).exists()

    def test_vertex_assignments_and_type_change(self):
        ontology = self._create_ontology(name="Vertex assignments ontology")
        vertex = self._create_vertex(ontology["id"], name="v1").json()
        v_id = vertex["id"]

        response = self.client.post(
            "/api/vertex-properties/",
            {
                "vertex": v_id,
                "definition": str(self.vertex_prop_def.id),
                "value": {"any": ["json"]},
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        prop = response.json()
        assert prop["value"] == {"any": ["json"]}

        response = self.client.post(
            "/api/vertex-properties/",
            {
                "vertex": v_id,
                "definition": str(self.isolated_vertex_prop.id),
                "value": "bad",
            },
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            "/api/vertex-artifacts/",
            {
                "vertex": v_id,
                "definition": str(self.vertex_artifact_def.id),
                "path": "files/v.txt",
                "content": "aGVsbG8=",
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        artifact = response.json()
        assert artifact["content"] == "aGVsbG8="

        response = self.client.get("/api/vertex-properties/", {"vertex": v_id})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [prop["id"]]
        response = self.client.get("/api/vertex-artifacts/", {"vertex": v_id})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [artifact["id"]]

        # cannot change vertex type while assignments exist
        response = self.client.patch(
            f"/api/vertices/{v_id}/",
            {"type": str(self.base_second_node.id)},
            format="json",
        )
        assert response.status_code == 400

        # deleting assignments allows type change
        assert self.client.delete(f"/api/vertex-properties/{prop['id']}/").status_code == 204
        assert self.client.delete(f"/api/vertex-artifacts/{artifact['id']}/").status_code == 204
        response = self.client.patch(
            f"/api/vertices/{v_id}/",
            {"type": str(self.base_second_node.id)},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["type"] == str(self.base_second_node.id)

        # personal ontology write protection on assignments
        personal = self._create_ontology(name="Personal assignments", user_id=42)
        with auth_as(42):
            response = self.client.post(
                "/api/vertices/",
                {"ontology": personal["id"], "name": "pv", "type": str(self.base_node.id)},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        pv_id = response.json()["id"]
        response = self.client.post(
            "/api/vertex-properties/",
            {"vertex": pv_id, "definition": str(self.vertex_prop_def.id), "value": "x"},
            format="json",
        )
        assert response.status_code == 404
        assert self.client.get(f"/api/vertices/{pv_id}/").status_code == 404
        with auth_as(7):
            response = self.client.post(
                "/api/vertex-properties/",
                {"vertex": pv_id, "definition": str(self.vertex_prop_def.id), "value": "x"},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 404
        with auth_as(42):
            response = self.client.post(
                "/api/vertex-properties/",
                {"vertex": pv_id, "definition": str(self.vertex_prop_def.id), "value": "x"},
                format="json",
                **self._headers(),
            )
        assert response.status_code == 201, response.content

    def test_relationship_assignments(self):
        ontology = self._create_ontology(name="Relationship assignments ontology")
        v1 = self._create_vertex(ontology["id"], name="v1").json()
        v2 = self._create_vertex(ontology["id"], name="v2").json()
        response = self.client.post(
            "/api/relationships/",
            {
                "ontology": ontology["id"],
                "name": "r1",
                "type": str(self.base_link.id),
                "source": v1["id"],
                "target": v2["id"],
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        rel_id = response.json()["id"]

        response = self.client.post(
            "/api/relationship-properties/",
            {"relationship": rel_id, "definition": str(self.rel_prop_def.id), "value": 5},
            format="json",
        )
        assert response.status_code == 201, response.content
        rel_prop = response.json()
        response = self.client.post(
            "/api/relationship-properties/",
            {"relationship": rel_id, "definition": str(self.isolated_rel_prop.id), "value": 1},
            format="json",
        )
        assert response.status_code == 400

        response = self.client.post(
            "/api/relationship-artifacts/",
            {
                "relationship": rel_id,
                "definition": str(self.rel_artifact_def.id),
                "path": "files/r.txt",
                "content": "cmVs",
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        rel_artifact = response.json()
        assert rel_artifact["content"] == "cmVs"

        response = self.client.get("/api/relationship-properties/", {"relationship": rel_id})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [rel_prop["id"]]
        response = self.client.get("/api/relationship-artifacts/", {"relationship": rel_id})
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [rel_artifact["id"]]

        assert (
            self.client.delete(f"/api/relationship-properties/{rel_prop['id']}/").status_code
            == 204
        )
        assert (
            self.client.delete(f"/api/relationship-artifacts/{rel_artifact['id']}/").status_code
            == 204
        )


class OntologyMinorFixesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()

    def setUp(self):
        self.client = APIClient()

    def test_invalid_uuid_filters_return_400_for_ontology_resources(self):
        urls = [
            "/api/vertices/?ontology=not-a-uuid",
            "/api/vertices/?type=not-a-uuid",
            "/api/relationships/?source=not-a-uuid",
            "/api/relationships/?target=not-a-uuid",
            "/api/vertex-properties/?vertex=not-a-uuid",
            "/api/vertex-artifacts/?definition=not-a-uuid",
            "/api/relationship-properties/?relationship=not-a-uuid",
            "/api/relationship-artifacts/?definition=not-a-uuid",
        ]
        for url in urls:
            response = self.client.get(url)
            assert response.status_code == 400, (url, response.status_code, response.content[:200])

    def test_invalid_uuid_filters_return_400_for_model_resources(self):
        urls = [
            "/api/ontology-models/?imports=not-a-uuid",
            "/api/data-types/?ontology_model=not-a-uuid",
            "/api/vertex-types/?ontology_model=not-a-uuid",
            "/api/vertex-types/?derived_from=not-a-uuid",
            "/api/relationship-types/?ontology_model=not-a-uuid",
            "/api/relationship-types/?derived_from=not-a-uuid",
            "/api/constraints/?data_type=not-a-uuid",
            "/api/vertex-type-properties/?vertex_type=not-a-uuid",
            "/api/relationship-type-properties/?type=not-a-uuid",
            "/api/vertex-type-artifacts/?vertex_type=not-a-uuid",
            "/api/relationship-type-artifacts/?relationship_type=not-a-uuid",
        ]
        for url in urls:
            response = self.client.get(url)
            assert response.status_code == 400, (url, response.status_code, response.content[:200])

    def test_ontology_atomic_create_rolls_back_on_m2m_failure(self):
        from unittest.mock import patch

        from at_ontology.apps.ontology_api import serializers

        with patch.object(
            serializers, "_set_ontology_imports_sync", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                serializers._create_ontology_atomic(
                    name="atomic-create-fail",
                    label=None,
                    description=None,
                    owner_id=None,
                    import_ids=[self.base_model.id],
                )
        assert not Ontology.objects.filter(name="atomic-create-fail").exists()

    def test_ontology_atomic_update_rolls_back_on_m2m_failure(self):
        from unittest.mock import patch

        from at_ontology.apps.ontology_api import serializers

        ontology = Ontology.objects.create(name="atomic-update-base")
        with patch.object(
            serializers, "_set_ontology_imports_sync", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                serializers._update_ontology_atomic(
                    ontology.id,
                    {"name": "atomic-update-new"},
                    [self.base_model.id],
                )
        ontology.refresh_from_db()
        assert ontology.name == "atomic-update-base"
        assert not ontology.imports.exists()
