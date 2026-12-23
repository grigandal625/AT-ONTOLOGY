from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from unittest.mock import patch

from django.core.management import call_command

from at_ontology.apps.ontology_model.models import OntologyModel

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@contextmanager
def auth_as(user_id: int, *, is_superuser: bool = False, username: str = "test"):
    from at_ontology.utils import authentication

    fake_component = object()
    user_data = {"id": user_id, "username": username, "is_superuser": is_superuser}
    with patch.object(authentication, "get_component_from_request", return_value=fake_component), patch.object(
        authentication, "verify_token_with_component", new=AsyncMock(return_value=user_id)
    ), patch.object(authentication, "get_user_data_with_component", new=AsyncMock(return_value=user_data)):
        yield


def load_base_model():
    call_command("load_ontology_model", file=str(FIXTURES / "base-model.mdl.yaml"))
    return OntologyModel.objects.get(name="base-test-model")


def load_applied_model():
    call_command("load_ontology_model", file=str(FIXTURES / "applied-model.mdl.yaml"))
    return OntologyModel.objects.get(name="applied-test-model")
