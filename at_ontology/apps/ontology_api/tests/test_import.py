import io
import zipfile
from pathlib import Path
from unittest.mock import patch

from at_ontology_parser.parsing.parser import Parser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.service import OntologyService
from at_ontology.apps.ontology_api.tests.helpers import FIXTURES
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.import_loader import DBLoader
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buffer.getvalue()


class ImportAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()
        cls.base_node = VertexType.objects.get(
            ontology_model=cls.base_model, name="Base.vertex_types.Node"
        )
        cls.attachment_def = VertexTypeArtifactDefinition.objects.create(
            vertex_type=cls.base_node, name="attachment"
        )

    def setUp(self):
        self.client = APIClient()

    def _headers(self):
        return {"HTTP_AUTHORIZATION": "Token tok"}

    def _upload(self, url, filename, content, *, extra=None, user_id=None, is_superuser=False):
        upload = SimpleUploadedFile(filename, content)
        data = {"file": upload}
        if extra:
            data.update(extra)
        if user_id is None:
            return self.client.post(url, data, format="multipart")
        with auth_as(user_id, is_superuser=is_superuser):
            return self.client.post(url, data, format="multipart", **self._headers())

    def test_import_model_yaml_success_superuser(self):
        content = (FIXTURES / "base-model.mdl.yaml").read_bytes().replace(
            b"name: base-test-model", b"name: imported-model"
        )
        response = self._upload("/api/ontology-models/import/", "model.mdl.yaml", content)
        assert response.status_code == 401
        with auth_as(42, is_superuser=False):
            response = self._upload(
                "/api/ontology-models/import/", "model.mdl.yaml", content, user_id=42
            )
        assert response.status_code == 403
        assert not OntologyModel.objects.filter(name="imported-model").exists()

        response = self._upload(
            "/api/ontology-models/import/",
            "model.mdl.yaml",
            content,
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["name"] == "imported-model"
        assert OntologyModel.objects.filter(name="imported-model").exists()

    def test_import_model_archive_with_artifact_and_dependency(self):
        model_yaml = b"""name: archive-model
description: Archive model
imports:
  - <base-test-model>
vertex_types:
  Archive.vertex_types.Node:
    label: Archive node
    artifacts:
      doc:
        label: Document
        default_path: files/note.txt
"""
        archive = _zip_bytes({"types.mdl.yaml": model_yaml, "files/note.txt": b"hello"})
        response = self._upload(
            "/api/ontology-models/import/",
            "archive-model.zip",
            archive,
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 201, response.content
        model = OntologyModel.objects.get(name="archive-model")
        assert list(model.imports.values_list("name", flat=True)) == [
            "base-test-model",
            "base-test-model",
        ] or "base-test-model" in model.imports.values_list("name", flat=True)
        artifact = VertexTypeArtifactDefinition.objects.get(
            vertex_type__ontology_model=model, name="doc"
        )
        assert artifact.default_path == "files/note.txt"
        assert artifact.default_content == b"hello"

        # archive with bundled existing model file
        root_yaml = b"""name: bundled-root-model
imports:
  - bundled/base.mdl.yaml
vertex_types:
  Bundled.vertex_types.Node:
    label: Bundled node
"""
        base_copy = (FIXTURES / "base-model.mdl.yaml").read_bytes()
        archive2 = _zip_bytes(
            {"root.mdl.yaml": root_yaml, "bundled/base.mdl.yaml": base_copy}
        )
        response = self._upload(
            "/api/ontology-models/import/",
            "bundled.zip",
            archive2,
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 201, response.content
        assert OntologyModel.objects.filter(name="bundled-root-model").exists()

        # archive with missing bundled model -> 400 and no creation
        missing_yaml = b"""name: missing-dep-root
imports:
  - missing/base.mdl.yaml
"""
        missing_copy = b"""name: missing-dependency
data_types:
  Missing.data_types.Text:
    label: Text
"""
        archive3 = _zip_bytes(
            {"root.mdl.yaml": missing_yaml, "missing/base.mdl.yaml": missing_copy}
        )
        response = self._upload(
            "/api/ontology-models/import/",
            "missing.zip",
            archive3,
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 400
        assert not OntologyModel.objects.filter(name="missing-dep-root").exists()
        assert not OntologyModel.objects.filter(name="missing-dependency").exists()

    def test_import_model_duplicate_and_invalid_no_changes(self):
        before = OntologyModel.objects.count()
        content = (FIXTURES / "base-model.mdl.yaml").read_bytes()
        response = self._upload(
            "/api/ontology-models/import/",
            "base.yaml",
            content,
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 400
        assert OntologyModel.objects.count() == before

        response = self._upload(
            "/api/ontology-models/import/",
            "bad.yaml",
            b"name: [invalid",
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 400
        response = self._upload(
            "/api/ontology-models/import/",
            "bad.txt",
            b"hello",
            user_id=7,
            is_superuser=True,
        )
        assert response.status_code == 400
        with auth_as(7, is_superuser=True):
            response = self.client.post(
                "/api/ontology-models/import/", {}, format="multipart", **self._headers()
            )
        assert response.status_code == 400, response.content
        assert OntologyModel.objects.count() == before

    def test_import_ontology_yaml_and_visibility(self):
        content = (FIXTURES / "ontology.yaml").read_bytes()
        response = self._upload("/api/ontologies/import/", "ontology.yaml", content)
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["name"] == "test-ontology"
        assert body["user_id"] is None and body["is_public"] is True
        ontology = Ontology.objects.get(pk=body["id"])
        assert Vertex.objects.filter(ontology=ontology).count() == 2

        content2 = content.replace(b"name: test-ontology", b"name: personal-import")
        response = self._upload(
            "/api/ontologies/import/", "ontology.yaml", content2, user_id=42
        )
        assert response.status_code == 201, response.content
        assert response.json()["user_id"] == 42 and response.json()["is_public"] is False

        content3 = content.replace(b"name: test-ontology", b"name: explicit-public-import")
        response = self._upload(
            "/api/ontologies/import/",
            "ontology.yaml",
            content3,
            extra={"is_public": "true"},
            user_id=42,
        )
        assert response.status_code == 201, response.content
        assert response.json()["user_id"] is None

        content4 = content.replace(b"name: test-ontology", b"name: anon-personal")
        response = self._upload(
            "/api/ontologies/import/",
            "ontology.yaml",
            content4,
            extra={"is_public": "false"},
        )
        assert response.status_code == 401
        assert not Ontology.objects.filter(name="anon-personal").exists()

        response = self._upload("/api/ontologies/import/", "ontology.yaml", content)
        assert response.status_code == 400

        missing = content.replace(
            b"  - <base-test-model>", b"  - <unknown-model>"
        ).replace(b"name: test-ontology", b"name: missing-model-ontology")
        response = self._upload("/api/ontologies/import/", "missing.yaml", missing)
        assert response.status_code == 400
        assert not Ontology.objects.filter(name="missing-model-ontology").exists()

    def test_import_ontology_archive_with_artifacts(self):
        ontology_yaml = b"""name: archive-ontology
imports:
  - <base-test-model>
vertices:
  v1:
    label: V1
    type: Base.vertex_types.Node
    artifacts:
      attachment: files/a.txt
"""
        archive = _zip_bytes({"ontology.yaml": ontology_yaml, "files/a.txt": b"abc"})
        response = self._upload(
            "/api/ontologies/import/", "ontology.zip", archive
        )
        assert response.status_code == 201, response.content
        ontology = Ontology.objects.get(name="archive-ontology")
        vertex = Vertex.objects.get(ontology=ontology, name="v1")
        artifact = VertexArtifactAssignment.objects.get(vertex=vertex)
        assert artifact.path == "files/a.txt"
        assert artifact.content == b"abc"

    def test_ontology_to_db_atomic_user_id(self):
        def parse_ontology(name: str):
            content = (FIXTURES / "ontology.yaml").read_bytes().replace(
                b"name: test-ontology", f"name: {name}".encode()
            )
            path = Path("/tmp/opencode") / f"{name}.yaml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            parser = Parser()
            parser.import_loaders.append(DBLoader())
            ontology = parser.load_ontology(path)
            parser.finalize_references()
            return ontology

        ontology = parse_ontology("service-ontology")
        db_ontology = OntologyService.ontology_to_db(ontology, user_id=7)
        assert db_ontology.user_id == 7

        before = Ontology.objects.count()
        ontology2 = parse_ontology("rollback-ontology")
        with patch.object(
            OntologyService, "vertices_to_db_bulk", side_effect=RuntimeError("boom")
        ):
            try:
                OntologyService.ontology_to_db(ontology2, user_id=7)
                raise AssertionError("expected RuntimeError")
            except RuntimeError:
                pass
        assert Ontology.objects.count() == before
        assert not Ontology.objects.filter(name="rollback-ontology").exists()

import os
import tarfile


def _tar_bytes(files: dict[str, bytes], symlinks: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        for name, target in (symlinks or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return buffer.getvalue()


class ImportSecurityTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_model = load_base_model()

    def setUp(self):
        self.client = APIClient()

    def _upload(self, filename, content):
        return self.client.post(
            "/api/ontologies/import/",
            {"file": SimpleUploadedFile(filename, content)},
            format="multipart",
        )

    def test_import_rejects_unsafe_import_paths(self):
        content = (FIXTURES / "ontology.yaml").read_text(encoding="utf-8")
        absolute_fixture = str((FIXTURES / "base-model.mdl.yaml").resolve())
        bad_imports = [absolute_fixture, "../../outside.yaml", "missing.mdl.yaml"]
        for index, bad in enumerate(bad_imports):
            name = f"bad-import-{index}"
            bad_yaml = content.replace("  - <base-test-model>", f"  - {bad}").replace(
                "name: test-ontology", f"name: {name}"
            )
            response = self._upload("bad.yaml", bad_yaml.encode("utf-8"))
            assert response.status_code == 400, (bad, response.content)
            assert not Ontology.objects.filter(name=name).exists()

    def test_import_rejects_symlink_import(self):
        root_yaml = b"""name: symlink-ontology
imports:
  - link.mdl.yaml
"""
        base_yaml = (FIXTURES / "base-model.mdl.yaml").read_bytes()
        archive = _tar_bytes(
            files={"ontology.yaml": root_yaml, "real.mdl.yaml": base_yaml},
            symlinks={"link.mdl.yaml": "real.mdl.yaml"},
        )
        response = self._upload("symlink.tar.gz", archive)
        assert response.status_code == 400, response.content
        assert not Ontology.objects.filter(name="symlink-ontology").exists()

    def test_import_valid_tar_gz_ontology(self):
        content = (FIXTURES / "ontology.yaml").read_bytes().replace(
            b"name: test-ontology", b"name: tar-ontology"
        )
        archive = _tar_bytes(files={"ontology.yaml": content})
        response = self._upload("ontology.tar.gz", archive)
        assert response.status_code == 201, response.content
        assert Ontology.objects.filter(name="tar-ontology").exists()
