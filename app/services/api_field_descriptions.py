"""Editor-only field descriptions, deliberately separate from request values."""
from copy import deepcopy

from app.services.api_engine_host import HostError


def validate_field_descriptions(value):
    if not isinstance(value, dict) or set(value) - {'params', 'headers', 'body'}:
        raise HostError('invalid_field_descriptions', 'field_descriptions 必须是仅包含 params、headers、body 的对象', 422)
    for group, descriptions in value.items():
        if not isinstance(descriptions, dict) or any(
                not isinstance(name, str) or not isinstance(description, str)
                for name, description in descriptions.items()):
            raise HostError('invalid_field_descriptions', f'field_descriptions.{group} 必须是字段名到说明字符串的映射', 422)
    return deepcopy(value)
