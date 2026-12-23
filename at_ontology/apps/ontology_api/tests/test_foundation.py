from unittest.mock import AsyncMock
from unittest.mock import patch

from django.test import TestCase
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient

from at_ontology.apps.ontology_api.exceptions import ServiceUnavailable
from at_ontology.apps.ontology_api.tests.helpers import auth_as


class FoundationAPITestCase(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_me_anonymous(self):
        response = self.client.get("/api/me/")
        assert response.status_code == 200
        assert response.json() == {"id": None, "username": None, "is_superuser": False}

    def test_me_authenticated_and_superuser(self):
        with auth_as(42, is_superuser=False):
            response = self.client.get("/api/me/", HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 200
        assert response.json() == {"id": 42, "username": "test", "is_superuser": False}

        with auth_as(7, is_superuser=True, username="admin"):
            response = self.client.get("/api/me/", HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 200
        assert response.json() == {"id": 7, "username": "admin", "is_superuser": True}

    def test_me_invalid_token_returns_401(self):
        with patch(
            "at_ontology.utils.authentication.get_component_from_request",
            return_value=object(),
        ), patch(
            "at_ontology.utils.authentication.verify_token_with_component",
            new=AsyncMock(side_effect=AuthenticationFailed("bad")),
        ):
            response = self.client.get("/api/me/", HTTP_AUTHORIZATION="Token bad")
        assert response.status_code == 401

    def test_me_auth_worker_unavailable_returns_503(self):
        with patch(
            "at_ontology.utils.authentication.get_component_from_request",
            return_value=object(),
        ), patch(
            "at_ontology.utils.authentication.verify_token_with_component",
            new=AsyncMock(side_effect=ServiceUnavailable()),
        ):
            response = self.client.get("/api/me/", HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 503

    def test_scope_components_are_used(self):
        from at_ontology.utils.authentication import get_component_from_request

        component = object()

        class FakeRequest:
            scope = {"components": {"ATOntology": component}}

        assert get_component_from_request(FakeRequest()) is component

    def test_schema_endpoint_available(self):
        response = self.client.get("/api/schema/")
        assert response.status_code == 200
