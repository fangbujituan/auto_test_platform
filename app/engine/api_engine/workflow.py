"""Side-effect-free workflow contracts and safe, explicit condition operators."""
from __future__ import annotations

import math
import re
from copy import deepcopy

from ._utils import json_equal
from .scripts import active_script, script_outputs, validate_script
from .variables.resolver import VARIABLE_PATTERN

NODE_TYPES = {'request', 'group', 'if', 'for', 'foreach', 'script', 'database', 'wait', 'scenario'}
CONTAINERS = {'group', 'if', 'for', 'foreach', 'scenario'}
CONDITIONS = {'eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'exists', 'truthy'}
CONFIG_KEYS = {
    'request': {'request_id'}, 'group': set(), 'scenario': {'task_id'},
    'if': {'left', 'operator', 'right'}, 'for': {'count', 'index_variable'},
    'foreach': {'items', 'item_variable', 'index_variable'}, 'script': {'script'},
    'database': {'connection_id', 'sql', 'params', 'output_variable'}, 'wait': {'seconds'},
}
MAX_DEPTH = 16
MAX_NODES = 1000


def variable_name(value, path):
    from .contracts import fail
    if not isinstance(value, str) or not value.isidentifier() or value.startswith('_'):
        fail('Expected a variable identifier without a leading underscore', path)
    return value


def template(value):
    return isinstance(value, str) and VARIABLE_PATTERN.fullmatch(value) is not None


def number(value, path, *, integer=False, maximum=1000):
    from .contracts import fail
    if template(value):
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        fail('Expected a nonnegative finite number or a variable reference', path)
    if integer and not isinstance(value, int):
        fail('Expected an integer or a variable reference', path)
    if value > maximum:
        fail('Value exceeds the workflow limit', path)


def validate_sql(sql):
    """Only a single parameterized DML/query statement. Never interpolate values."""
    if not isinstance(sql, str) or not sql.strip() or len(sql.encode()) > 100_000:
        raise ValueError('SQL must be a nonempty string within 100000 bytes')
    # Reject comments and multiple statements; quoted semicolons are fine.
    # Deliberately exclude DDL, PRAGMA, CALL, COPY and SELECT INTO / OUTFILE.
    tokens, quote, index = [], None, 0
    sanitized = []
    while index < len(sql):
        char = sql[index]
        if quote:
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            elif char == '\\':
                raise ValueError('Use named parameters for SQL strings containing backslashes')
            index += 1
            continue
        if char in "'\"`":
            quote = char
            sanitized.append(' ')
        elif sql[index:index + 2] in ('--', '/*') or char == '#':
            raise ValueError('SQL comments are not supported')
        else:
            sanitized.append(char)
        index += 1
    if quote:
        raise ValueError('Unterminated SQL string')
    text = ''.join(sanitized).strip()
    if text.endswith(';'):
        text = text[:-1].rstrip()
    if ';' in text:
        raise ValueError('Only one SQL statement is allowed')
    words = re.findall(r'[A-Za-z_]+', text.upper())
    operation = words[0] if words else ''
    if operation not in {'SELECT', 'INSERT', 'UPDATE', 'DELETE'}:
        raise ValueError('Only SELECT, INSERT, UPDATE and DELETE are supported')
    if operation == 'SELECT' and any(word in {'INTO', 'OUTFILE', 'DUMPFILE', 'FOR', 'LOCK'} for word in words):
        raise ValueError('SELECT must not write data or acquire an explicit lock')
    if '{{' in sql or '}}' in sql:
        raise ValueError('Use named SQL parameters (:name) and params instead of SQL interpolation')
    return operation


def validate_workflow(spec, known, policy):
    """Validate tree shape, lexical variables and static budgets without executing IO."""
    from .contracts import fail, unknown, variables_in
    if not isinstance(spec.workflow, list):
        fail('workflow must be an array', 'workflow')
    requests = {request.step_id: request for request in spec.requests}
    seen, used, request_variables = set(), set(), {}
    dynamic, script_checks = set(), False

    def missing(value, available, path):
        absent = variables_in(value) - available
        if absent and not (spec.mode == 'debug' and spec.allow_missing_variables):
            fail('Missing variables: ' + ', '.join(sorted(absent)), path)

    def walk(nodes, available, depth=1, path='workflow'):
        nonlocal script_checks
        if not isinstance(nodes, list): fail('Expected node array', path)
        if not nodes: return set(available), 0
        if depth > MAX_DEPTH: fail('Workflow nesting exceeds 16 levels', path)
        available = set(available)
        expanded = 0
        for i, node in enumerate(nodes):
            here = f'{path}[{i}]'
            unknown(node, {'id', 'type', 'name', 'config', 'children', 'else_children'}, here)
            identity, kind = node.get('id'), node.get('type')
            if not isinstance(identity, str) or not identity or identity in seen:
                fail('Workflow node ID must be nonempty and unique', here + '.id')
            seen.add(identity)
            if len(seen) > MAX_NODES: fail('Workflow exceeds 1000 nodes', here)
            if kind not in NODE_TYPES: fail('Unsupported workflow node type', here + '.type')
            if not isinstance(node.get('name', ''), str): fail('Expected name string', here + '.name')
            config = node.get('config', {})
            unknown(config, CONFIG_KEYS[kind], here + '.config')
            children, otherwise = node.get('children', []), node.get('else_children', [])
            if not isinstance(children, list) or not isinstance(otherwise, list): fail('Expected child arrays', here)
            if children and kind not in CONTAINERS: fail('This step cannot have children', here + '.children')
            if otherwise and kind != 'if': fail('Only if supports an else branch', here + '.else_children')
            expanded += 1
            if kind == 'request':
                request_id = config.get('request_id')
                if request_id not in requests or request_id in used:
                    fail('Request reference must exist and occur once in the tree', here + '.config.request_id')
                used.add(request_id)
                request = requests[request_id]
                if request.role == 'cleanup': fail('Workflow cleanup must be expressed as explicit steps', here)
                request_variables[request_id] = set(available)
                outputs = {rule.name for rule in request.extracts} | script_outputs(request.pre_script, policy.get('script_limits')) | script_outputs(request.post_script, policy.get('script_limits'))
                available |= outputs
                dynamic.update(outputs)
            elif kind == 'script':
                script = config.get('script', {})
                try: validate_script(script, policy.get('script_limits'))
                except ValueError as exc: fail(str(exc), here + '.config.script')
                if not active_script(script): fail('Standalone script must contain enabled Python code', here + '.config.script')
                outputs = script_outputs(script, policy.get('script_limits'))
                available |= outputs
                dynamic.update(outputs)
                script_checks = True
            elif kind == 'database':
                connection = config.get('connection_id')
                if not isinstance(connection, str) or not connection:
                    fail('Select a database connection', here + '.config.connection_id')
                connection_config = policy.get('database_connections', {}).get(connection)
                if not isinstance(connection_config, dict) or not isinstance(connection_config.get('url'), str):
                    fail('Database connection is not available for this project', here + '.config.connection_id')
                if type(connection_config.get('read_only', True)) is not bool:
                    fail('Database connection read_only must be boolean', here + '.config.connection_id')
                try: operation = validate_sql(config.get('sql'))
                except ValueError as exc: fail(str(exc), here + '.config.sql')
                if connection_config.get('read_only', True) and operation != 'SELECT':
                    fail('This database connection is read-only', here + '.config.sql')
                params = config.get('params', {})
                if not isinstance(params, dict): fail('Expected named SQL parameters', here + '.config.params')
                missing(params, available, here + '.config.params')
                output = config.get('output_variable', 'db_result')
                variable_name(output, here + '.config.output_variable')
                available.add(output)
                dynamic.add(output)
            elif kind == 'wait':
                value = config.get('seconds', 0)
                number(value, here + '.config.seconds', maximum=300)
                missing(value, available, here + '.config.seconds')
            elif kind == 'if':
                operation = config.get('operator', 'truthy')
                if operation not in CONDITIONS: fail('Unsupported condition operator', here + '.config.operator')
                if 'left' not in config: fail('Condition requires a left operand', here + '.config.left')
                if operation != 'exists': missing(config.get('left'), available, here + '.config.left')
                if operation not in ('exists', 'truthy'):
                    if 'right' not in config: fail('Condition requires a right operand', here + '.config.right')
                    missing(config.get('right'), available, here + '.config.right')
                left_vars, left_count = walk(children, available, depth + 1, here + '.children')
                right_vars, right_count = walk(otherwise, available, depth + 1, here + '.else_children')
                available |= left_vars & right_vars
                expanded += left_count + right_count
            elif kind in ('for', 'foreach'):
                index_var = config.get('index_variable', 'index')
                variable_name(index_var, here + '.config.index_variable')
                loop_vars = {index_var}
                if kind == 'for':
                    value = config.get('count', 1)
                    number(value, here + '.config.count', integer=True)
                    missing(value, available, here + '.config.count')
                    count = value if isinstance(value, int) else 1
                else:
                    value = config.get('items', [])
                    if not isinstance(value, list) and not template(value): fail('Expected an array or {{variable}}', here + '.config.items')
                    if isinstance(value, list) and len(value) > 1000: fail('Too many ForEach items', here + '.config.items')
                    missing(value, available, here + '.config.items')
                    item_var = config.get('item_variable', 'item')
                    variable_name(item_var, here + '.config.item_variable')
                    if item_var == index_var: fail('Item and index variables must differ', here + '.config')
                    loop_vars.add(item_var)
                    count = len(value) if isinstance(value, list) else 1
                dynamic.update(loop_vars)
                body_variables, body_count = walk(children, available | loop_vars, depth + 1, here + '.children')
                available |= body_variables - loop_vars
                expanded += count * body_count
            else:
                available, body_count = walk(children, available, depth + 1, here + '.children')
                expanded += body_count
            if expanded > spec.limits['max_instances']:
                fail('Expanded workflow instance limit exceeded', 'limits.max_instances')
        return available, expanded

    _, expanded = walk(spec.workflow, known)
    if used != set(requests): fail('Every request must be referenced by the workflow', 'workflow')
    return {'request_variables': request_variables, 'dynamic_variables': dynamic,
            'expanded_count': expanded, 'script_checks': script_checks}


def condition(config, ctx):
    operation = config.get('operator', 'truthy')
    if operation == 'exists':
        from .contracts import variables_in
        if variables_in(config.get('left')) - set(ctx.variables):
            return False
    left = ctx.render(config.get('left'))
    if operation == 'exists': return left is not None
    if operation == 'truthy': return bool(left)
    right = ctx.render(config.get('right'))
    if operation == 'eq': return json_equal(left, right)
    if operation == 'ne': return not json_equal(left, right)
    if operation == 'contains': return right in left
    if isinstance(left, bool) or isinstance(right, bool):
        raise ValueError('Ordered condition operands must not be booleans')
    if operation == 'gt': return left > right
    if operation == 'gte': return left >= right
    if operation == 'lt': return left < right
    if operation == 'lte': return left <= right
    raise ValueError('Unsupported condition operator')
