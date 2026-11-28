"""
Assertion 框架核心：

- ``BaseAssertion``：所有断言的抽象基类，子类实现 ``check()``。
- ``AssertionRegistry``：进程级断言注册中心（按 ``type_name`` 索引）。
- ``register_assertion``：装饰器，在 import 时自动把子类注册进去。

扩展指南：
    @register_assertion
    class MyAssertion(BaseAssertion):
        type_name = "my_assertion"
        def check(self, response, config, ctx):
            ...

导入 ``app.engine.api_engine.assertions`` 子包会注册内置断言；加载 ApiEngine
门面也会触发该初始化。自定义断言模块需由调用方显式 import 后注册。

作者: yandc
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from threading import RLock
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar

from app.engine.api_engine.exceptions import AssertionTypeNotFoundError
from app.engine.api_engine.results import AssertionOutcome

if TYPE_CHECKING:
    from app.engine.api_engine.context import ExecutionContext
    from app.engine.api_engine.results import ResponseRecord


class BaseAssertion(ABC):
    """断言抽象基类。

    子类必须设置 ``type_name``（与 ``AssertionRule.type`` 字符串对应），
    并实现 ``check()``。
    """

    #: 子类必须覆盖；与 AssertionRule.type 字段对应
    type_name: ClassVar[str] = ""
    version: ClassVar[str] = "1.0"
    parameter_schema: ClassVar[dict[str, Any]] = {"type": "object"}
    required_capabilities: ClassVar[tuple[str, ...]] = ()

    def validate_config(self, config: dict[str, Any], *, runtime: bool = False) -> None:
        """Optional semantic validation after parameter_schema validation."""

    @abstractmethod
    def check(
        self,
        response: ResponseRecord,
        config: dict[str, Any],
        ctx: ExecutionContext,
    ) -> AssertionOutcome:
        """执行断言。

        Args:
            response: 当前 step 的响应快照（StepExecutor 在 send 失败时不会调用本方法）
            config:   AssertionRule.config（断言专属参数）
            ctx:      ExecutionContext（如需读取 ctx.variables 渲染 expected 值）

        Returns:
            AssertionOutcome；断言失败 SHALL **不**抛异常，由 StepExecutor 汇总。
        """


class AssertionRegistry:
    """断言注册中心。"""

    _registry: ClassVar[dict[str, BaseAssertion]] = {}
    _lock: ClassVar[RLock] = RLock()

    @classmethod
    def register(cls, assertion: BaseAssertion) -> None:
        if not assertion.type_name:
            raise ValueError(
                f"断言 {assertion.__class__.__name__} 未设置 type_name"
            )
        if not isinstance(assertion.version, str) or not assertion.version:
            raise ValueError("断言必须声明非空 version")
        if not isinstance(assertion.parameter_schema, dict):
            raise ValueError("断言必须声明 parameter_schema 对象")
        if not isinstance(assertion.required_capabilities, (tuple, list)) or any(
            not isinstance(name, str) or not name for name in assertion.required_capabilities
        ):
            raise ValueError("required_capabilities 必须为能力名称列表")
        with cls._lock:
            if assertion.type_name in cls._registry:
                raise ValueError(f"重复的断言类型: {assertion.type_name}")
            cls._registry[assertion.type_name] = assertion

    @classmethod
    def get(cls, type_name: str) -> BaseAssertion:
        try:
            return cls._registry[type_name]
        except KeyError as exc:
            raise AssertionTypeNotFoundError(
                f"未注册的断言类型: '{type_name}'",
                details={"available": sorted(cls._registry.keys())},
            ) from exc

    @classmethod
    def known_types(cls) -> list[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def snapshot(cls):
        """An isolated registration view; later registrations cannot change a run."""
        with cls._lock:
            snapshot = {}
            for name, plugin in cls._registry.items():
                instance = deepcopy(plugin)
                # Class attributes otherwise remain shared after deepcopy.
                instance.version = plugin.version
                instance.parameter_schema = deepcopy(plugin.parameter_schema)
                instance.required_capabilities = tuple(plugin.required_capabilities)
                snapshot[name] = instance
            return MappingProxyType(snapshot)

    @classmethod
    def describe(cls) -> list[dict[str, Any]]:
        with cls._lock:
            return [{"name": key, "version": item.version,
                     "parameter_schema": deepcopy(item.parameter_schema),
                     "required_capabilities": list(item.required_capabilities)}
                    for key, item in sorted(cls._registry.items())]

    @classmethod
    def clear(cls) -> None:
        """仅供测试使用。"""
        with cls._lock:
            cls._registry.clear()


def register_assertion(target: type[BaseAssertion]) -> type[BaseAssertion]:
    """装饰器：实例化并注册断言子类。

    用法：
        @register_assertion
        class StatusCodeAssertion(BaseAssertion):
            type_name = "status_code"
            ...
    """
    AssertionRegistry.register(target())
    return target
