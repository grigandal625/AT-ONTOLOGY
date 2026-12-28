from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_api.tests.helpers import load_base_model
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType


class PaginationAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.model = load_base_model()
        cls.node_type = VertexType.objects.get(ontology_model=cls.model, name="Base.vertex_types.Node")
        cls.link_type = RelationshipType.objects.get(
            ontology_model=cls.model, name="Base.relationship_types.Link"
        )
        cls.ontology = Ontology.objects.create(name="pagination-ontology")
        cls.ontology.imports.add(cls.model)
        cls.vertices = [
            Vertex.objects.create(ontology=cls.ontology, type=cls.node_type, name=f"v{i}")
            for i in range(1, 6)
        ]

    def setUp(self):
        self.client = APIClient()

    def test_list_returns_envelope_and_page_size(self):
        response = self.client.get("/api/vertices/", {"ontology": str(self.ontology.id), "page_size": 2})
        assert response.status_code == 200
        data = response.json()
        assert set(data) == {"count", "next", "previous", "results"}
        assert data["count"] == 5 and len(data["results"]) == 2
        assert data["next"] is not None and data["previous"] is None

        response = self.client.get(
            "/api/vertices/", {"ontology": str(self.ontology.id), "page_size": 2, "page": 3}
        )
        data = response.json()
        assert len(data["results"]) == 1 and data["next"] is None and data["previous"] is not None

    def test_invalid_page_returns_404(self):
        for page in ("0", "999", "abc"):
            response = self.client.get("/api/vertices/", {"ontology": str(self.ontology.id), "page": page})
            assert response.status_code == 404, page

    def test_page_size_bounds(self):
        from at_ontology.apps.ontology_api.pagination import StandardPageNumberPagination

        response = self.client.get("/api/vertices/", {"ontology": str(self.ontology.id), "page_size": "abc"})
        assert response.status_code == 200 and response.json()["count"] == 5
        response = self.client.get("/api/vertices/", {"ontology": str(self.ontology.id), "page_size": "5000"})
        assert response.status_code == 200 and len(response.json()["results"]) == 5
        assert StandardPageNumberPagination.max_page_size == 1000

    def test_deterministic_order_with_same_names_across_ontologies(self):
        other = Ontology.objects.create(name="pagination-ontology-2")
        other.imports.add(self.model)
        Vertex.objects.create(ontology=other, type=self.node_type, name="v1")
        seen = []
        for page in (1, 2):
            response = self.client.get("/api/vertices/", {"search": "v1", "page_size": 1, "page": page})
            assert response.status_code == 200
            seen.extend(item["id"] for item in response.json()["results"])
        assert len(seen) == 2 and len(set(seen)) == 2


class RelationshipFiltersAPITestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.model = load_base_model()
        cls.node_type = VertexType.objects.get(ontology_model=cls.model, name="Base.vertex_types.Node")
        cls.link_type = RelationshipType.objects.get(
            ontology_model=cls.model, name="Base.relationship_types.Link"
        )
        cls.other_type = RelationshipType.objects.create(
            ontology_model=cls.model, name="Base.relationship_types.Other"
        )
        cls.ontology = Ontology.objects.create(name="filters-ontology")
        cls.ontology.imports.add(cls.model)
        cls.alpha = Vertex.objects.create(
            ontology=cls.ontology, type=cls.node_type, name="alpha", label="Alpha Label"
        )
        cls.beta = Vertex.objects.create(
            ontology=cls.ontology, type=cls.node_type, name="beta", label="Beta Label"
        )
        cls.gamma = Vertex.objects.create(
            ontology=cls.ontology, type=cls.node_type, name="gamma", label="Gamma Label"
        )
        cls.rel_link = Relationship.objects.create(
            ontology=cls.ontology,
            type=cls.link_type,
            source=cls.alpha,
            target=cls.beta,
            name="rel-1",
        )
        cls.rel_other = Relationship.objects.create(
            ontology=cls.ontology,
            type=cls.other_type,
            source=cls.beta,
            target=cls.gamma,
            name="rel-2",
        )
        cls.private_ontology = Ontology.objects.create(
            name="private-filters-ontology", user_id=42
        )
        cls.private_ontology.imports.add(cls.model)

    def setUp(self):
        self.client = APIClient()

    def test_relationship_search_matches_source_and_target_vertices(self):
        response = self.client.get(
            "/api/relationships/", {"ontology": str(self.ontology.id), "search": "alpha"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 1
        assert [item["id"] for item in data["results"]] == [str(self.rel_link.id)]

        response = self.client.get(
            "/api/relationships/", {"ontology": str(self.ontology.id), "search": "Gamma Label"}
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [str(self.rel_other.id)]

        response = self.client.get(
            "/api/relationships/", {"ontology": str(self.ontology.id), "search": "no-such-text"}
        )
        assert response.status_code == 200
        assert response.json()["results"] == [] and response.json()["count"] == 0

    def test_relationship_search_combines_with_type_filter(self):
        response = self.client.get(
            "/api/relationships/",
            {"ontology": str(self.ontology.id), "search": "alpha", "type": str(self.link_type.id)},
        )
        assert response.status_code == 200
        assert [item["id"] for item in response.json()["results"]] == [str(self.rel_link.id)]

        response = self.client.get(
            "/api/relationships/",
            {"ontology": str(self.ontology.id), "search": "alpha", "type": str(self.other_type.id)},
        )
        assert response.status_code == 200
        assert response.json()["results"] == []

    def test_relationship_results_include_source_and_target_names(self):
        response = self.client.get(
            "/api/relationships/", {"ontology": str(self.ontology.id), "search": "rel-1"}
        )
        assert response.status_code == 200
        item = response.json()["results"][0]
        assert item["source"] == str(self.alpha.id)
        assert item["target"] == str(self.beta.id)
        assert item["source_name"] == "alpha"
        assert item["source_label"] == "Alpha Label"
        assert item["target_name"] == "beta"
        assert item["target_label"] == "Beta Label"

    def test_relationship_type_counts(self):
        response = self.client.get("/api/relationships/type-counts/", {"ontology": str(self.ontology.id)})
        assert response.status_code == 200
        counts = {row["type"]: row["count"] for row in response.json()}
        assert counts == {str(self.link_type.id): 1, str(self.other_type.id): 1}

        empty = Ontology.objects.create(name="empty-counts-ontology")
        response = self.client.get("/api/relationships/type-counts/", {"ontology": str(empty.id)})
        assert response.status_code == 200 and response.json() == []

    def test_relationship_list_query_count_is_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        for i in range(8):
            Relationship.objects.create(
                ontology=self.ontology,
                type=self.link_type,
                source=self.alpha,
                target=self.beta,
                name=f"extra-{i}",
            )
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(
                "/api/relationships/",
                {"ontology": str(self.ontology.id), "page_size": 10},
            )
        assert response.status_code == 200
        results = response.json()["results"]
        assert len(results) == 10
        assert all("source_name" in item for item in results)
        assert len(ctx.captured_queries) <= 4, [q["sql"] for q in ctx.captured_queries]

    def test_relationship_type_counts_errors_and_permissions(self):
        assert self.client.get("/api/relationships/type-counts/").status_code == 400
        assert (
            self.client.get("/api/relationships/type-counts/", {"ontology": "bad"}).status_code == 400
        )
        assert (
            self.client.get(
                "/api/relationships/type-counts/", {"ontology": str(self.private_ontology.id)}
            ).status_code
            == 404
        )
