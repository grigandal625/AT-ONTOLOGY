import uuid

from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import RelationshipTypePropertyDefinition
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_api.tests.helpers import auth_as
from at_ontology.apps.ontology_api.tests.helpers import load_base_model


class RelationshipBulkDeleteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.model = load_base_model()
        cls.node_type = VertexType.objects.get(
            ontology_model=cls.model, name="Base.vertex_types.Node"
        )
        cls.link_type = RelationshipType.objects.get(
            ontology_model=cls.model, name="Base.relationship_types.Link"
        )
        cls.other_type = RelationshipType.objects.create(
            ontology_model=cls.model,
            name="Base.relationship_types.OtherLink",
            label="Other link",
        )

    def setUp(self):
        self.client = APIClient()
        self.ontology = Ontology.objects.create(name="Bulk delete ontology")
        self.ontology.imports.add(self.model)
        self.v1 = Vertex.objects.create(
            ontology=self.ontology, name="v1", type=self.node_type
        )
        self.v2 = Vertex.objects.create(
            ontology=self.ontology, name="v2", type=self.node_type
        )
        self.rel1 = Relationship.objects.create(
            ontology=self.ontology,
            name="r1",
            type=self.link_type,
            source=self.v1,
            target=self.v2,
        )
        self.rel2 = Relationship.objects.create(
            ontology=self.ontology,
            name="r2",
            type=self.link_type,
            source=self.v2,
            target=self.v1,
        )
        self.other_rel = Relationship.objects.create(
            ontology=self.ontology,
            name="r_other",
            type=self.other_type,
            source=self.v1,
            target=self.v2,
        )
        self.prop_def = RelationshipTypePropertyDefinition.objects.create(
            name="weight", relationship_type=self.link_type
        )
        self.art_def = RelationshipTypeArtifactDefinition.objects.create(
            name="file", relationship_type=self.link_type
        )
        self.prop = RelationshipPropertyAssignment.objects.create(
            relationship=self.rel1, definition=self.prop_def, value=5
        )
        self.artifact = RelationshipArtifactAssignment.objects.create(
            relationship=self.rel1,
            definition=self.art_def,
            path="a.txt",
            content=b"data",
        )

    def _url(self, ontology_id, type_id):
        return f"/api/relationships/delete-by-type/?ontology={ontology_id}&type={type_id}"

    def test_delete_all_relationships_of_type_public_and_cascade(self):
        response = self.client.delete(
            self._url(self.ontology.id, self.link_type.id)
        )
        assert response.status_code == 200, response.content
        assert response.json()["deleted"] == 2
        assert response.json()["type"] == str(self.link_type.id)
        assert not Relationship.objects.filter(pk__in=[self.rel1.pk, self.rel2.pk]).exists()
        assert Relationship.objects.filter(pk=self.other_rel.pk).exists()
        assert not RelationshipPropertyAssignment.objects.filter(pk=self.prop.pk).exists()
        assert not RelationshipArtifactAssignment.objects.filter(
            pk=self.artifact.pk
        ).exists()

    def test_delete_by_type_validation_and_zero_matches(self):
        assert (
            self.client.delete("/api/relationships/delete-by-type/").status_code
            == 400
        )
        assert (
            self.client.delete(
                f"/api/relationships/delete-by-type/?ontology={self.ontology.id}"
            ).status_code
            == 400
        )
        assert (
            self.client.delete(
                "/api/relationships/delete-by-type/?ontology=bad&type=bad"
            ).status_code
            == 400
        )
        response = self.client.delete(
            self._url(self.ontology.id, uuid.uuid4())
        )
        assert response.status_code == 200
        assert response.json()["deleted"] == 0

    def test_personal_ontology_permissions(self):
        personal = Ontology.objects.create(
            name="Personal bulk delete ontology", user_id=42
        )
        personal.imports.add(self.model)
        p1 = Vertex.objects.create(ontology=personal, name="p1", type=self.node_type)
        p2 = Vertex.objects.create(ontology=personal, name="p2", type=self.node_type)
        Relationship.objects.create(
            ontology=personal,
            name="pr1",
            type=self.link_type,
            source=p1,
            target=p2,
        )
        url = self._url(personal.id, self.link_type.id)
        assert self.client.delete(url).status_code == 404
        with auth_as(7):
            response = self.client.delete(url, HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 404
        assert Relationship.objects.filter(ontology=personal).count() == 1
        with auth_as(42):
            response = self.client.delete(url, HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 200, response.content
        assert response.json()["deleted"] == 1
        assert Relationship.objects.filter(ontology=personal).count() == 0
