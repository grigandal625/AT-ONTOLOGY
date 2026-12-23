from asgiref.sync import async_to_sync
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed

from at_ontology.apps.ontology_api.exceptions import ServiceUnavailable


class ATUser:
    def __init__(
        self,
        id: int,
        *,
        username: str | None = None,
        is_superuser: bool = False,
        user_data: dict | None = None,
    ):
        self.id = id
        self.is_authenticated = True
        self.is_anonymous = False
        self.username = username
        self.is_superuser = is_superuser
        self.user_data = user_data or {}

    @property
    def pk(self):
        return self.id


def get_component_from_request(request):
    scope = getattr(request, "scope", None)
    if scope is None:
        underlying = getattr(request, "_request", None)
        scope = getattr(underlying, "scope", None)
    components = scope.get("components", {}) if scope else {}
    component = components.get("ATOntology")
    if component is None:
        for candidate in components.values():
            if candidate.__class__.__name__ == "ATOntology" or getattr(candidate, "name", None) == "ATOntology":
                component = candidate
                break
    if component is None:
        raise ServiceUnavailable("Компонент ATOntology недоступен")
    return component


async def verify_token_with_component(component, token: str) -> int:
    try:
        registered = await component.check_external_registered("AuthWorker")
    except Exception as exc:
        raise ServiceUnavailable("Сервис авторизации недоступен") from exc
    if not registered:
        raise ServiceUnavailable("Сервис авторизации недоступен")
    try:
        user_id = await component.exec_external_method(
            reciever="AuthWorker",
            methode_name="verify_token",
            method_args={"token": token},
        )
    except Exception as exc:
        raise AuthenticationFailed("Недействительный токен") from exc
    try:
        return int(user_id)
    except (TypeError, ValueError) as exc:
        raise AuthenticationFailed("Недействительный токен") from exc


async def get_user_data_with_component(component, token: str) -> dict:
    try:
        data = await component.exec_external_method(
            reciever="AuthWorker",
            methode_name="me",
            method_args={},
            auth_token=token,
        )
    except Exception as exc:
        raise ServiceUnavailable("Сервис авторизации недоступен") from exc
    if isinstance(data, dict):
        return data
    if hasattr(data, "model_dump"):
        return data.model_dump()
    if hasattr(data, "dict"):
        return data.dict()
    return {}


class ATTokenAuthentication(TokenAuthentication):
    keyword = "Token"

    def authenticate(self, request):
        self.request = request
        return super().authenticate(request)

    def authenticate_credentials(self, key):
        return async_to_sync(self.aauthenticate_credentials)(key)

    async def aauthenticate_credentials(self, key):
        component = get_component_from_request(self.request)
        user_id = await verify_token_with_component(component, key)
        user_data = await get_user_data_with_component(component, key)
        return (
            ATUser(
                id=user_id,
                username=user_data.get("username", user_data.get("login")),
                is_superuser=bool(user_data.get("is_superuser", False)),
                user_data=user_data,
            ),
            key,
        )


def get_user_id(request) -> int | None:
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return int(user.pk)
    return None


def get_is_superuser(request) -> bool:
    user = getattr(request, "user", None)
    return bool(
        user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_superuser", False)
    )
