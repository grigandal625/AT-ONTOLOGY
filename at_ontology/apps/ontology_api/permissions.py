from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import PermissionDenied

from at_ontology.apps.ontology.models import Ontology


def require_authenticated(user):
    if user is None or not getattr(user, "is_authenticated", False):
        raise NotAuthenticated("Требуется авторизация")


def require_superuser(user):
    require_authenticated(user)
    if not getattr(user, "is_superuser", False):
        raise PermissionDenied("Требуются права суперпользователя")


def ontologies_queryset_for_user(user_id: int | None) -> Q:
    if user_id is None:
        return Q(user_id__isnull=True)
    return Q(user_id__isnull=True) | Q(user_id=user_id)


async def get_accessible_ontology(ontology_id, user_id: int | None) -> Ontology:
    try:
        ontology = await Ontology.objects.aget(pk=ontology_id)
    except (Ontology.DoesNotExist, DjangoValidationError, ValueError):
        raise NotFound("Онтология не найдена")
    if ontology.user_id is not None and ontology.user_id != user_id:
        raise NotFound("Онтология не найдена")
    return ontology


async def check_ontology_write(ontology: Ontology, user_id: int | None) -> None:
    if ontology.user_id is None:
        return
    if user_id is None or ontology.user_id != user_id:
        raise NotFound("Онтология не найдена")
