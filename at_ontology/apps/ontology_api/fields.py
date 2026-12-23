import base64
import binascii

from adrf import fields
from rest_framework import serializers


class AsyncUUIDField(fields.UUIDField):
    async def ato_internal_value(self, data):
        return self.to_internal_value(data)

    async def ato_representation(self, value):
        return self.to_representation(value)


class Base64BinaryField(fields.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault("required", False)
        kwargs["trim_whitespace"] = False
        kwargs["allow_blank"] = False
        super().__init__(**kwargs)

    async def ato_representation(self, value):
        if value is None:
            return None
        return base64.b64encode(bytes(value)).decode("ascii")

    async def ato_internal_value(self, data):
        if data is None:
            return None
        if not isinstance(data, str):
            raise serializers.ValidationError("Ожидается base64-строка")
        if not data:
            raise serializers.ValidationError("Пустая строка недопустима")
        try:
            return base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise serializers.ValidationError("Некорректная base64-строка") from exc
