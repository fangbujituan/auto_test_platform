"""Shared variable syntax, typed values and explicit non-recursive boundaries."""
from copy import deepcopy
import json

import pytest

from app.engine.api_engine.variables.resolver import VARIABLE_PATTERN, VariableResolver


@pytest.mark.parametrize('value', [0, 12.5, False, True, None, '', '00123', [1, False], {'items': [1, None]}])
@pytest.mark.parametrize('placeholder', ['{{value}}', '{{ value }}'])
def test_complete_reference_retains_the_original_json_type(value, placeholder):
    resolver = VariableResolver()
    result = resolver.render_value(placeholder, {'value': value})
    assert type(result) is type(value)
    assert result == value
    assert resolver.missing_keys == set()
    if isinstance(value, (dict, list)):
        assert result is not value


@pytest.mark.parametrize('value', [0, False, True, None, '00123', ['中文', 1], {'name': '中文'}])
def test_string_interpolation_uses_json_text_for_non_strings(value):
    resolver = VariableResolver()
    expected = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    assert resolver.render_string('prefix/{{ value }}/suffix', {'value': value}) == f'prefix/{expected}/suffix'
    # String fields such as URLs stay strings even for a complete placeholder.
    assert resolver.render_string('{{value}}', {'value': value}) == expected
    assert resolver.missing_keys == set()


@pytest.mark.parametrize('name', ['token', 'user_id', '123', '订单号', 'api-host', 'service.name'])
def test_names_with_spacing_unicode_dots_and_hyphens_are_exact_dictionary_keys(name):
    resolver = VariableResolver()
    token = '{{ ' + name + ' }}'
    assert VARIABLE_PATTERN.fullmatch(token).group(1) == name
    assert resolver.render_value(token, {name: 'value'}) == 'value'
    assert resolver.render_string('before ' + token + ' after', {name: 'value'}) == 'before value after'
    assert resolver.missing_keys == set()


def test_dot_names_do_not_resolve_object_paths():
    resolver = VariableResolver()
    variables = {'service': {'name': 'nested'}, 'service.name': 'flat'}
    assert resolver.render_value('{{service.name}}', variables) == 'flat'
    assert resolver.render_value('{{ service.host }}', variables) == '{{ service.host }}'
    assert resolver.missing_keys == {'service.host'}


def test_nested_values_render_without_changing_keys_or_mutating_inputs():
    resolver = VariableResolver()
    source = {
        '{{key}}': ['{{count}}', {'object': '{{object}}', 'text': 'ID={{ 订单号 }}'}],
        'tuple': ('{{flag}}', '{{missing}}'),
        'literal': None,
    }
    variables = {'key': 'unchanged', 'count': 0, 'object': {'rows': [1]}, '订单号': '001', 'flag': False}
    original_source, original_variables = deepcopy(source), deepcopy(variables)
    result = resolver.render_value(source, variables)
    assert result == {
        '{{key}}': [0, {'object': {'rows': [1]}, 'text': 'ID=001'}],
        'tuple': (False, '{{missing}}'),
        'literal': None,
    }
    assert resolver.missing_keys == {'missing'}
    result['{{key}}'][1]['object']['rows'].append(2)
    assert source == original_source
    assert variables == original_variables


def test_missing_names_preserve_exact_source_accumulate_and_reset():
    resolver = VariableResolver()
    text = '{{ absent }} / {{absent}} / {{missing-name}}'
    assert resolver.render_string(text, {}) == text
    assert resolver.missing_keys == {'absent', 'missing-name'}
    assert resolver.render_value('{{ another.name }}', {}) == '{{ another.name }}'
    assert resolver.missing_keys == {'absent', 'missing-name', 'another.name'}
    resolver.reset()
    assert resolver.missing_keys == set()
    assert resolver.render_value('{{ absent }}', {'absent': None}) is None
    assert resolver.missing_keys == set()


def test_variable_contents_are_data_and_are_not_expanded_recursively():
    resolver = VariableResolver()
    variables = {'alias': '{{target}}', 'target': 'expanded', 'object': {'next': '{{target}}'}}
    assert resolver.render_value('{{alias}}', variables) == '{{target}}'
    assert resolver.render_string('prefix={{alias}}', variables) == 'prefix={{target}}'
    assert resolver.render_value('{{object}}', variables) == {'next': '{{target}}'}
    assert resolver.render_value('{{self}}', {'self': '{{self}}'}) == '{{self}}'
    assert resolver.render_value('{{alias}}', {'alias': '{{unknown}}'}) == '{{unknown}}'
    assert resolver.missing_keys == set()


@pytest.mark.parametrize('literal', ['{{}}', '{{ }}', '{{two names}}', '{{items[0]}}', '{token}', '${token}'])
def test_unsupported_placeholder_forms_remain_literal(literal):
    resolver = VariableResolver()
    assert resolver.render_value(literal, {'token': 'value'}) == literal
    assert resolver.missing_keys == set()
