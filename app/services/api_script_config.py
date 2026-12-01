"""Validate editor execution configuration before persistence."""
from flask import current_app
from app.config.api_scripts import script_limits
from app.engine.api_engine.scripts import validate_script
from app.engine.api_engine.specs import AssertionRule
from app.engine.api_engine.checks import validate_assertion


def validate_execution_config(data):
    from app.services.api_engine_host import HostError
    try:
        if not isinstance(data, dict): raise ValueError('请求必须是 JSON 对象')
        for field in ('pre_script', 'post_script'):
            if field in data: validate_script(data[field], script_limits(current_app.config))
        if 'assertions' in data:
            if not isinstance(data['assertions'], list): raise ValueError('assertions 必须是数组')
            for item in data['assertions']:
                if not isinstance(item,dict): raise ValueError('断言必须是对象')
                rule = AssertionRule(**item)
                if type(rule.enabled) is not bool: raise ValueError('断言 enabled 必须是布尔值')
                if rule.enabled: validate_assertion(rule)
    except (ValueError, TypeError) as exc:
        raise HostError('invalid_execution_config', str(exc), 422) from exc
