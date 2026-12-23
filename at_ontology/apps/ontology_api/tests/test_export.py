import io
import zipfile
from urllib.parse import unquote

import yaml
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition


class ExportAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.base_node = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )
        cls.base_link = RelationshipType.objects.get(
            ontology_model=cls.base_model, name="Base.relationship_types.Link"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _make_ontology(self, name="export-ontology", user_id=None):
        ontology = Ontology.objects.create(name=name, user_id=user_id)
        ontology.imports.add(self.base_model)
        v1 = Vertex.objects.create(ontology=ontology, name="v1", label="V1", type=self.base_node)
        v2 = Vertex.objects.create(ontology=ontology, name="v2", label="V2", type=self.base_node)
        Relationship.objects.create(
            ontology=ontology, name="r1", type=self.base_link, source=v1, target=v2
        )
        return ontology

    def _content(self, response):
        if hasattr(response, "content"):
            return response.content
        return b"".join(response.streaming_content)

    def _export_filename(self, response):
        header = response.get("Content-Disposition", "")
        if "filename*=utf-8''" in header:
            return unquote(header.split("filename*=utf-8''", 1)[1].split(";")[0].strip('"'))
        if "filename=" in header:
            return header.split("filename=", 1)[1].strip('"; ')
        return ""

    def test_export_model_yaml_without_artifacts(self):
        response = self.client.get(f"/api/ontology-models/{self.base_model.id}/export/")
        assert response.status_code == 200
        assert "yaml" in response["Content-Type"]
        assert self._export_filename(response).endswith("base-test-model.yaml")
        text = self._content(response).decode("utf-8")
        assert "_uuid" not in text
        data = yaml.safe_load(text)
        assert data["name"] == "base-test-model"
        assert "vertex_types" in data

    def test_export_model_zip_with_artifacts(self):
        VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node,
            name="doc",
            label="Document",
            default_path="files/note.txt",
            default_content=b"hello",
        )
        response = self.client.get(f"/api/ontology-models/{self.base_model.id}/export/")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/zip"
        assert self._export_filename(response).endswith("base-test-model.zip")
        with zipfile.ZipFile(io.BytesIO(self._content(response))) as archive:
            names = archive.namelist()
            assert any(name.endswith(".yml") or name.endswith(".yaml") for name in names)
            assert "files/note.txt" in names
            assert archive.read("files/note.txt") == b"hello"

    def test_export_ontology_yaml_and_zip(self):
        ontology = self._make_ontology(name="plain-export-ontology")
        response = self.client.get(f"/api/ontologies/{ontology.id}/export/")
        assert response.status_code == 200
        assert "yaml" in response["Content-Type"]
        assert self._export_filename(response).endswith("plain-export-ontology.yaml")
        text = self._content(response).decode("utf-8")
        assert "_uuid" not in text
        data = yaml.safe_load(text)
        assert data["name"] == "plain-export-ontology"
        assert data["imports"] == ["<base-test-model>"]
        assert set(data["vertices"].keys()) == {"v1", "v2"}

        artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node, name="attachment"
        )
        v1 = Vertex.objects.get(ontology=ontology, name="v1")
        VertexArtifactAssignment.objects.create(
            vertex=v1, definition=artifact_def, path="docs/a.txt", content=b"abc"
        )
        response = self.client.get(f"/api/ontologies/{ontology.id}/export/")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/zip"
        assert self._export_filename(response).endswith("plain-export-ontology.zip")
        with zipfile.ZipFile(io.BytesIO(self._content(response))) as archive:
            names = archive.namelist()
            assert "docs/a.txt" in names
            assert archive.read("docs/a.txt") == b"abc"
            yaml_names = [n for n in names if n.endswith((".yml", ".yaml"))]
            assert yaml_names

    def test_export_rights_and_filename(self):
        public = self._make_ontology(name='Тест/имя:1')
        response = self.client.get(f"/api/ontologies/{public.id}/export/")
        assert response.status_code == 200
        filename = self._export_filename(response)
        assert filename.endswith(".yaml")
        assert "/" not in filename and ":" not in filename

        personal = self._make_ontology(name="personal-export", user_id=42)
        assert self.client.get(f"/api/ontologies/{personal.id}/export/").status_code == 404
        with auth_as(7):
            assert (
                self.client.get(
                    f"/api/ontologies/{personal.id}/export/", **self._headers()
                ).status_code
                == 404
            )
        with auth_as(42):
            response = self.client.get(
                f"/api/ontologies/{personal.id}/export/", **self._headers()
            )
        assert response.status_code == 200

    def test_export_roundtrip(self):
        # model yaml roundtrip
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/",
                {"name": "roundtrip-model"},
                format="json",
                **self._headers(),
            )
            model_id = response.json()["id"]
        response = self.client.get(f"/api/ontology-models/{model_id}/export/")
        yaml_content = self._content(response)
        with auth_as(7, is_superuser=True):
            assert (
                self.client.delete(
                    f"/api/ontology-models/{model_id}/", **self._headers()
                ).status_code
                == 204
            )
        upload = SimpleUploadedFile("roundtrip-model.yaml", yaml_content)
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/import/",
                {"file": upload},
                format="multipart",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        assert OntologyModel.objects.filter(name="roundtrip-model").exists()

        # model archive with artifact roundtrip
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/",
                {"name": "roundtrip-artifact-model"},
                format="json",
                **self._headers(),
            )
            model2 = response.json()
            response = self.client.post(
                "/api/vertex-types/",
                {"name": "Rt.vertex_types.Node", "ontology_model": model2["id"]},
                format="json",
                **self._headers(),
            )
            vt = response.json()
            response = self.client.post(
                "/api/vertex-type-artifacts/",
                {
                    "name": "doc",
                    "vertex_type": vt["id"],
                    "default_path": "files/note.txt",
                    "default_content": "aGVsbG8=",
                },
                format="json",
                **self._headers(),
            )
            assert response.status_code == 201, response.content
        response = self.client.get(f"/api/ontology-models/{model2['id']}/export/")
        archive_content = self._content(response)
        with auth_as(7, is_superuser=True):
            assert (
                self.client.delete(
                    f"/api/ontology-models/{model2['id']}/", **self._headers()
                ).status_code
                == 204
            )
        upload = SimpleUploadedFile("roundtrip-artifact-model.zip", archive_content)
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/import/",
                {"file": upload},
                format="multipart",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        imported_model = OntologyModel.objects.get(name="roundtrip-artifact-model")
        artifact = VertexTypeArtifactDefinition.objects.get(
            vertex_type__ontology_model=imported_model, name="doc"
        )
        assert artifact.default_content == b"hello"

        # ontology yaml roundtrip
        ontology = self._make_ontology(name="roundtrip-ontology")
        response = self.client.get(f"/api/ontologies/{ontology.id}/export/")
        yaml_content = self._content(response)
        ontology.delete()
        upload = SimpleUploadedFile("roundtrip-ontology.yaml", yaml_content)
        response = self.client.post(
            "/api/ontologies/import/", {"file": upload}, format="multipart"
        )
        assert response.status_code == 201, response.content
        restored = Ontology.objects.get(name="roundtrip-ontology")
        assert Vertex.objects.filter(ontology=restored).count() == 2
        assert Relationship.objects.filter(ontology=restored).count() == 1

        # ontology archive with artifact roundtrip
        ontology2 = self._make_ontology(name="roundtrip-artifact-ontology")
        artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node, name="attachment-rt"
        )
        vertex = Vertex.objects.get(ontology=ontology2, name="v1")
        VertexArtifactAssignment.objects.create(
            vertex=vertex, definition=artifact_def, path="docs/rt.txt", content=b"roundtrip"
        )
        response = self.client.get(f"/api/ontologies/{ontology2.id}/export/")
        archive_content = self._content(response)
        ontology2.delete()
        upload = SimpleUploadedFile("roundtrip-artifact-ontology.zip", archive_content)
        response = self.client.post(
            "/api/ontologies/import/", {"file": upload}, format="multipart"
        )
        assert response.status_code == 201, response.content
        restored2 = Ontology.objects.get(name="roundtrip-artifact-ontology")
        restored_vertex = Vertex.objects.get(ontology=restored2, name="v1")
        restored_artifact = VertexArtifactAssignment.objects.get(vertex=restored_vertex)
        assert restored_artifact.path == "docs/rt.txt"
        assert restored_artifact.content == b"roundtrip"


class ExportArtifactConsistencyTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.base_node = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )

    def setUp(self):
        self.client = APIClient()

    def _content(self, response):
        if hasattr(response, "content"):
            return response.content
        return b"".join(response.streaming_content)

    def test_export_rejects_artifact_path_content_mismatch(self):
        artifact = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node, name="path-only", default_path="files/a.txt"
        )
        response = self.client.get(f"/api/ontology-models/{self.base_model.id}/export/")
        assert response.status_code == 400, self._content(response)

        artifact.default_path = None
        artifact.default_content = b"hello"
        artifact.save()
        response = self.client.get(f"/api/ontology-models/{self.base_model.id}/export/")
        assert response.status_code == 400, self._content(response)
        artifact.delete()

        ontology = Ontology.objects.create(name="mismatch-ontology")
        ontology.imports.add(self.base_model)
        definition = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node, name="attachment"
        )
        vertex = Vertex.objects.create(
            ontology=ontology, name="v1", type=self.base_node
        )
        assignment = VertexArtifactAssignment.objects.create(
            vertex=vertex, definition=definition, path="docs/a.txt"
        )
        response = self.client.get(f"/api/ontologies/{ontology.id}/export/")
        assert response.status_code == 400, self._content(response)

        assignment.path = None
        assignment.content = b"hello"
        assignment.save()
        response = self.client.get(f"/api/ontologies/{ontology.id}/export/")
        assert response.status_code == 400, self._content(response)

    def test_export_roundtrip_empty_artifact_content(self):
        artifact = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.base_node,
            name="empty-doc",
            default_path="files/empty.txt",
            default_content=b"",
        )
        response = self.client.get(f"/api/ontology-models/{self.base_model.id}/export/")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(self._content(response))) as archive:
            assert "files/empty.txt" in archive.namelist()
            assert archive.read("files/empty.txt") == b""
        artifact.delete()

        ontology = Ontology.objects.create(name="empty-artifact-ontology")
        ontology.delete()
