from rest_framework.exceptions import APIException


class Conflict(APIException):
    status_code = 409
    default_detail = "Конфликт"
    default_code = "conflict"


class ServiceUnavailable(APIException):
    status_code = 503
    default_detail = "Сервис недоступен"
    default_code = "service_unavailable"
