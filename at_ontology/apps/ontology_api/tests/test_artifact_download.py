from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_base_model


class ArtifactDownloadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.model = load_base_model()
        cls.node_type = VertexType.objects.get(
            ontology_model=cls.model, name="Base.vertex_types.Node"
        )
        cls.link_type = RelationshipType.objects.get(
            ontology_model=cls.model, name="Base.relationship_types.Link"
        )

    def setUp(self):
        self.client = APIClient()

    def test_vertex_type_artifact_download_returns_bytes_and_headers(self):
        artifact = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.node_type,
            name="files-def",
            default_path="files/a.txt",
            default_content=b"hello",
            mime_type="text/plain",
        )
        response = self.client.get(f"/api/vertex-type-artifacts/{artifact.id}/download/")
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"hello"
        assert response["Content-Type"].startswith("text/plain")
        assert "a.txt" in response["Content-Disposition"]

    def test_vertex_type_artifact_download_404_when_content_missing(self):
        artifact = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.node_type, name="empty-def", default_content=None
        )
        response = self.client.get(f"/api/vertex-type-artifacts/{artifact.id}/download/")
        assert response.status_code == 404

    def test_relationship_type_artifact_download(self):
        artifact = RelationshipTypeArtifactDefinition.objects.create(
            relationship_type=self.link_type,
            name="rel-def",
            default_path="files/rel.bin",
            default_content=b"\x01\x02",
            mime_type="application/octet-stream",
        )
        response = self.client.get(
            f"/api/relationship-type-artifacts/{artifact.id}/download/"
        )
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"\x01\x02"
        assert "rel.bin" in response["Content-Disposition"]

    def test_vertex_artifact_download_assignment(self):
        ontology = Ontology.objects.create(name="artifact-download-vertex")
        ontology.imports.add(self.model)
        vertex = Vertex.objects.create(ontology=ontology, name="v", type=self.node_type)
        artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.node_type, name="vd"
        )
        assignment = VertexArtifactAssignment.objects.create(
            vertex=vertex,
            definition=artifact_def,
            path="x.bin",
            content=b"\x05\x06",
        )
        response = self.client.get(f"/api/vertex-artifacts/{assignment.id}/download/")
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"\x05\x06"
        assert "x.bin" in response["Content-Disposition"]

    def test_relationship_artifact_download_assignment_and_empty_404(self):
        ontology = Ontology.objects.create(name="artifact-download-rel")
        ontology.imports.add(self.model)
        vertex = Vertex.objects.create(ontology=ontology, name="v", type=self.node_type)
        relationship = Relationship.objects.create(
            ontology=ontology,
            name="r",
            type=self.link_type,
            source=vertex,
            target=vertex,
        )
        artifact_def = RelationshipTypeArtifactDefinition.objects.create(
            relationship_type=self.link_type, name="rd"
        )
        assignment = RelationshipArtifactAssignment.objects.create(
            relationship=relationship,
            definition=artifact_def,
            path="rel.txt",
            content=b"rel-data",
        )
        response = self.client.get(
            f"/api/relationship-artifacts/{assignment.id}/download/"
        )
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"rel-data"

        empty = RelationshipArtifactAssignment.objects.create(
            relationship=relationship,
            definition=artifact_def,
            path="empty.txt",
            content=None,
        )
        response = self.client.get(f"/api/relationship-artifacts/{empty.id}/download/")
        assert response.status_code == 404

    def test_private_ontology_artifact_download_forbidden_for_other_user(self):
        ontology = Ontology.objects.create(
            name="artifact-download-private", user_id=42
        )
        ontology.imports.add(self.model)
        vertex = Vertex.objects.create(ontology=ontology, name="v", type=self.node_type)
        artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.node_type, name="pd"
        )
        assignment = VertexArtifactAssignment.objects.create(
            vertex=vertex,
            definition=artifact_def,
            path="private.txt",
            content=b"secret",
        )
        response = self.client.get(f"/api/vertex-artifacts/{assignment.id}/download/")
        assert response.status_code == 404

        with auth_as(42):
            response = self.client.get(
                f"/api/vertex-artifacts/{assignment.id}/download/",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == b"secret"


class ArtifactMultipartUploadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.model = load_base_model()
        cls.node_type = VertexType.objects.get(
            ontology_model=cls.model, name="Base.vertex_types.Node"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def test_create_vertex_type_artifact_with_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/vertex-type-artifacts/",
                {
                    "vertex_type": str(self.node_type.id),
                    "name": "multipart-def",
                    "default_path": "files/u.txt",
                    "mime_type": "text/plain",
                    "default_content": SimpleUploadedFile("u.txt", b"hello multipart", content_type="text/plain"),
                },
                format="multipart",
                **self._headers(),
            )
        assert response.status_code == 201, response.content
        artifact_id = response.json()["id"]
        download = self.client.get(f"/api/vertex-type-artifacts/{artifact_id}/download/")
        assert download.status_code == 200
        assert b"".join(download.streaming_content) == b"hello multipart"

    def test_update_vertex_artifact_with_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        ontology = Ontology.objects.create(name="multipart-ontology")
        ontology.imports.add(self.model)
        vertex = Vertex.objects.create(ontology=ontology, name="v", type=self.node_type)
        artifact_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=self.node_type, name="upload-assignment"
        )
        assignment = VertexArtifactAssignment.objects.create(
            vertex=vertex, definition=artifact_def, path="old.txt", content=b"old"
        )
        with auth_as(7, is_superuser=True):
            response = self.client.patch(
                f"/api/vertex-artifacts/{assignment.id}/",
                {
                    "path": "new.txt",
                    "content": SimpleUploadedFile("new.txt", b"new-data", content_type="text/plain"),
                },
                format="multipart",
                **self._headers(),
            )
        assert response.status_code == 200, response.content
        assignment.refresh_from_db()
        assert assignment.path == "new.txt"
        assert bytes(assignment.content) == b"new-data"
