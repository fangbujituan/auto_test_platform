"""Bounded Python syntax interpreter. Never exec/eval user code or expose Python objects.

Only JSON values, an explicit ctx API and allowlisted syntax are available. This
is intentionally a Python subset, not a general-purpose Python sandbox.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import hmac
import json
import math
import operator
import time
import uuid

from app.config.api_scripts import script_limits
from ._utils import json_equal
from .database import execute_database, validate_sql

_ALLOWED = (ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.If, ast.For, ast.Assert,
    ast.Pass, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Dict, ast.List, ast.Tuple,
    ast.Subscript, ast.Slice, ast.Attribute, ast.Call, ast.keyword, ast.BinOp,
    ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.JoinedStr, ast.FormattedValue,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.USub, ast.UAdd,
    ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.In, ast.NotIn, ast.Is, ast.IsNot)
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CMP = {ast.Eq: json_equal, ast.NotEq: lambda a,b: not json_equal(a,b), ast.Lt: operator.lt,
        ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.In: lambda a,b: a in b, ast.NotIn: lambda a,b: a not in b,
        ast.Is: operator.is_, ast.IsNot: operator.is_not}


def call_path(node):
    if isinstance(node, ast.Name): return node.id
    if isinstance(node, ast.Attribute):
        prefix = call_path(node.value)
        return prefix + '.' + node.attr if prefix else ''
    return ''


def validate_script(value, limits=None):
    limits = limits or script_limits()
    if not isinstance(value, dict) or set(value) - {'enabled', 'language', 'code'}:
        raise ValueError('脚本必须是 {enabled, language, code} 对象')
    if type(value.get('enabled', True)) is not bool or value.get('language', 'python') != 'python':
        raise ValueError('脚本仅支持 python，enabled 必须是布尔值')
    code = value.get('code', '')
    if not isinstance(code, str) or len(code.encode()) > limits['max_source_bytes']:
        raise ValueError('脚本内容必须是字符串且不能超过长度上限')
    if not value.get('enabled', True): return None
    try:
        tree = ast.parse(code)
    except (RecursionError, MemoryError):
        raise ValueError('脚本表达式过于复杂') from None
    except SyntaxError as exc:
        raise ValueError(f'第 {exc.lineno} 行：{exc.msg}') from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError(f'第 {getattr(node, "lineno", 1)} 行：不支持 {type(node).__name__}；不支持导包、函数/类定义或任意系统调用')
        if isinstance(node, ast.Name) and node.id.startswith('_') or isinstance(node, ast.Attribute) and node.attr.startswith('_'):
            raise ValueError('不允许访问私有名称或属性')
        if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
            raise ValueError('f-string 暂不支持格式说明符')
        if isinstance(node, ast.Call) and call_path(node.func) == 'ctx.variables.set':
            if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                raise ValueError('ctx.variables.set 的变量名必须为字符串字面量')
    return tree


def script_outputs(value, limits=None):
    tree = validate_script(value, limits)
    return {node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)
            and call_path(node.func) == 'ctx.variables.set'} if tree else set()


def active_script(value):
    return bool(value.get('enabled', True) and value.get('code', '').strip())


class PythonScript:
    def __init__(self, request, response, variables, limits, database_connections=None):
        self.request, self.response = deepcopy(request), deepcopy(response)
        self.variables = deepcopy(variables)
        self.writes, self.locals, self.logs, self.assertions = {}, {}, [], []
        self.limits, self.steps, self.line, self.log_bytes = limits, 0, 1, 0
        # Host policy is private runtime state, never part of ctx or script values.
        self.database_connections = database_connections if isinstance(database_connections, dict) else {}

    def wait(self, milliseconds):
        if isinstance(milliseconds, bool) or not isinstance(milliseconds, (int, float)) or not math.isfinite(milliseconds) or milliseconds < 0:
            raise ValueError('等待时间必须为有限的非负毫秒数')
        if milliseconds >= self.limits['timeout'] * 1000:
            raise ValueError('单次等待必须小于脚本总超时，执行代码和数据库查询也计入该超时')
        # The interpreter runs inside the existing killable script process, so
        # cumulative waits still obey its deadline, cancellation and ownership.
        time.sleep(milliseconds / 1000)

    def query_database(self, connection_id, sql, params=None):
        if not isinstance(connection_id, str) or not connection_id:
            raise ValueError('请选择当前项目的数据库连接')
        connection = self.database_connections.get(connection_id)
        if not isinstance(connection, dict) or not isinstance(connection.get('url'), str) or not connection['url'].strip():
            raise ValueError('当前项目没有可用的该数据库连接')
        if validate_sql(sql) != 'SELECT':
            raise ValueError('脚本数据库查询仅支持 SELECT')
        if params is None:
            params = {}
        if not isinstance(params, dict) or any(not isinstance(key, str) for key in params):
            raise ValueError('SQL 参数必须是具名参数对象')
        # A script cannot opt into writes, even on a writable workflow connection.
        return execute_database({**connection, 'read_only': True}, sql, params, self.limits['max_value_bytes'])

    def bounded(self, value):
        # Walk incrementally instead of serializing first: repeated references in
        # list multiplication must not allocate an enormous JSON string.
        remaining = self.limits['max_value_bytes']
        def visit(item, depth=0):
            nonlocal remaining
            if depth > 64: raise ValueError('脚本数据嵌套过深')
            if isinstance(item, dict):
                remaining -= 2
                for key, child in item.items():
                    if not isinstance(key, (str, int, float, bool)) and key is not None:
                        raise ValueError('字典键必须是 JSON 标量')
                    visit(str(key), depth + 1)
                    visit(child, depth + 1)
                    remaining -= 2
            elif isinstance(item, (list, tuple)):
                remaining -= 2
                for child in item:
                    visit(child, depth + 1)
                    remaining -= 1
            else:
                remaining -= len(json.dumps(item, ensure_ascii=False, allow_nan=False).encode())
            if remaining < 0: raise ValueError('脚本数据超过大小上限')
        visit(value)
        return value

    def tick(self, node):
        self.steps += 1
        self.line = getattr(node, 'lineno', self.line)
        if self.steps > self.limits['max_steps']: raise ValueError('脚本执行步数超限')

    def log(self, *args):
        message = ' '.join(str(v) for v in args)
        self.log_bytes += len(message.encode())
        if self.log_bytes > self.limits['max_log_bytes']: raise ValueError('脚本日志超过大小上限')
        self.logs.append({'line': self.line, 'message': message})

    def check(self, condition, name='脚本断言', expected=None, actual=None):
        self.assertions.append(dict(type='python', name=str(name), passed=bool(condition),
            message='通过' if condition else '断言失败', expected=expected, actual=actual, error=None))

    def set_variable(self, name, value):
        if not name.isidentifier() or name.startswith('_'): raise ValueError('变量名必须是有效标识符')
        self.writes[name] = self.bounded(deepcopy(value))
        self.variables[name] = deepcopy(value)

    def assign(self, target, value):
        self.bounded(value)
        if isinstance(target, ast.Name):
            if target.id == 'ctx': raise ValueError('不能覆盖 ctx')
            self.locals[target.id] = deepcopy(value)
        elif isinstance(target, ast.Subscript):
            # Only local values and the pre-request request tree are mutable.
            root = target.value
            while isinstance(root, (ast.Subscript, ast.Attribute)): root = root.value
            if isinstance(root, ast.Name) and root.id == 'ctx':
                branch = target.value
                while isinstance(branch, ast.Subscript): branch = branch.value
                if self.response is not None or not (call_path(branch) == 'ctx.request' or call_path(branch).startswith('ctx.request.')):
                    raise ValueError('仅前置脚本可以修改 ctx.request')
            container = self.expr(target.value)
            if not isinstance(container, (dict, list)): raise ValueError('只能修改字典或列表')
            container[self.expr(target.slice)] = deepcopy(value)
        else: raise ValueError('赋值仅支持变量和字典/列表下标')

    def block(self, nodes):
        for node in nodes:
            self.tick(node)
            if isinstance(node, ast.Expr): self.expr(node.value)
            elif isinstance(node, ast.Assign):
                value = self.expr(node.value)
                for target in node.targets: self.assign(target, value)
            elif isinstance(node, ast.AugAssign):
                self.assign(node.target, self.binary(node.op, self.expr(node.target), self.expr(node.value)))
            elif isinstance(node, ast.If): self.block(node.body if self.expr(node.test) else node.orelse)
            elif isinstance(node, ast.For):
                iterable = self.expr(node.iter)
                if not isinstance(iterable, (list, dict, str, tuple)): raise ValueError('for 仅支持 JSON 集合或 range')
                for value in iterable:
                    self.tick(node)
                    self.assign(node.target, value)
                    self.block(node.body)
                self.block(node.orelse)
            elif isinstance(node, ast.Assert):
                self.check(self.expr(node.test), self.expr(node.msg) if node.msg else f'第 {node.lineno} 行断言')
            elif not isinstance(node, ast.Pass): raise ValueError('不支持的语句')
            self.bounded({'locals': self.locals, 'writes': self.writes, 'request': self.request, 'assertions': self.assertions})

    def binary(self, op, left, right):
        if isinstance(op, ast.Mult):
            for seq, count in ((left,right), (right,left)):
                if isinstance(seq, (str,list,tuple)) and isinstance(count,int) and len(seq)*max(0,count) > self.limits['max_value_bytes']:
                    raise ValueError('乘法结果超过大小上限')
        if isinstance(op, ast.Mod) and isinstance(left, str): raise ValueError('请使用 f-string 格式化字符串')
        return self.bounded(_BIN[type(op)](left,right))

    def expr(self, node):
        self.tick(node)
        if isinstance(node, ast.Constant): return self.bounded(node.value)
        if isinstance(node, ast.Name):
            if node.id not in self.locals: raise ValueError('未知变量：' + node.id)
            return self.locals[node.id]
        if isinstance(node, (ast.List, ast.Tuple)): return self.bounded([self.expr(v) for v in node.elts])
        if isinstance(node, ast.Dict): return self.bounded({self.expr(k): self.expr(v) for k,v in zip(node.keys,node.values)})
        if isinstance(node, ast.Attribute):
            path = call_path(node)
            if path == 'ctx.request': return self.request
            if path == 'ctx.response':
                if self.response is None: raise ValueError('前置脚本没有响应')
                return deepcopy(self.response)
            value = self.expr(node.value)
            if isinstance(value, dict) and node.attr in value: return value[node.attr]
            raise ValueError('不允许读取此属性')
        if isinstance(node, ast.Subscript): return self.expr(node.value)[self.expr(node.slice)]
        if isinstance(node, ast.Slice): return slice(*(self.expr(v) if v else None for v in (node.lower,node.upper,node.step)))
        if isinstance(node, ast.BinOp): return self.binary(node.op,self.expr(node.left),self.expr(node.right))
        if isinstance(node, ast.UnaryOp):
            return {ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos}[type(node.op)](self.expr(node.operand))
        if isinstance(node, ast.BoolOp):
            value = self.expr(node.values[0])
            for part in node.values[1:]:
                if isinstance(node.op,ast.And) and not value or isinstance(node.op,ast.Or) and value: break
                value = self.expr(part)
            return value
        if isinstance(node, ast.Compare):
            left = self.expr(node.left)
            for op, part in zip(node.ops,node.comparators):
                right = self.expr(part)
                if not _CMP[type(op)](left,right): return False
                left = right
            return True
        if isinstance(node, ast.IfExp): return self.expr(node.body if self.expr(node.test) else node.orelse)
        if isinstance(node, ast.JoinedStr): return self.bounded(''.join(str(self.expr(v)) for v in node.values))
        if isinstance(node, ast.FormattedValue): return str(self.expr(node.value))
        if isinstance(node, ast.Call): return self.call(node)
        raise ValueError('不支持的表达式：' + type(node).__name__)

    def call(self, node):
        path = call_path(node.func)
        args = [self.expr(a) for a in node.args]
        kwargs = {k.arg: self.expr(k.value) for k in node.keywords}
        functions = {'len': len, 'str': str, 'int': int, 'float': float, 'bool': bool,
            'min': min, 'max': max, 'sum': sum, 'sorted': sorted, 'abs': abs, 'round': round,
            'ctx.variables.get': lambda name, default=None: deepcopy(self.variables.get(name,default)),
            'ctx.variables.set': self.set_variable, 'ctx.log': self.log, 'print': self.log,
            'ctx.wait': self.wait, 'ctx.db.query': self.query_database,
            'ctx.check': self.check,
            'ctx.assert_equal': lambda actual,expected,name='脚本断言': self.check(json_equal(actual,expected),name,expected,actual),
            'ctx.response.json': lambda: deepcopy(self.response['body']) if self.response is not None else None,
            'ctx.utils.timestamp': lambda: int(time.time()), 'ctx.utils.uuid': lambda: str(uuid.uuid4()),
            'ctx.utils.json_dumps': lambda value: json.dumps(value,ensure_ascii=False,sort_keys=True),
            'ctx.utils.json_loads': json.loads,
            'ctx.utils.sha256': lambda value: hashlib.sha256(str(value).encode()).hexdigest(),
            'ctx.utils.hmac_sha256': lambda key,value: hmac.new(str(key).encode(),str(value).encode(),hashlib.sha256).hexdigest()}
        if path == 'range':
            result = range(*args)
            if len(result) > self.limits['max_steps']: raise ValueError('range 超过步数上限')
            return list(result)
        if path in functions: return self.bounded(functions[path](*args,**kwargs))
        if isinstance(node.func, ast.Attribute):
            value = self.expr(node.func.value)
            name = node.func.attr
            allowed = {dict: {'get','keys','values'}, str: {'lower','upper','strip','startswith','endswith','split','replace','join'}}
            if name in allowed.get(type(value), set()):
                if type(value) is str and name in ('replace', 'join'):
                    if name == 'join':
                        parts = args[0]
                        estimate = sum(len(v) for v in parts) + len(value) * len(parts)
                    else:
                        old, new = args[:2]
                        count = value.count(old)
                        if len(args) > 2 and args[2] >= 0: count = min(count, args[2])
                        estimate = len(value) + count * max(0, len(new) - len(old))
                    if estimate > self.limits['max_value_bytes']: raise ValueError('字符串结果超过大小上限')
                result = getattr(value,name)(*args,**kwargs)
                if name in ('keys','values'): result = list(result)
                return self.bounded(result)
        raise ValueError('不支持的调用：' + path)


def run_script(script, request, response, variables, limits, database_connections=None):
    runtime = PythonScript(request,response,variables,limits,database_connections)
    started = time.monotonic()
    error = None
    try:
        tree = validate_script(script,limits)
        if tree: runtime.block(tree.body)
    except Exception as exc:
        error = f'第 {runtime.line} 行：{type(exc).__name__}: {exc}'
    return {'request': runtime.request, 'variables': runtime.writes, 'logs': runtime.logs,
            'assertions': runtime.assertions, 'error': error,
            'duration_ms': round((time.monotonic()-started)*1000,3)}
