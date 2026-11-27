"""
Extractor 框架核心。

抽取器在 step 执行后从响应中取字段，写入 ``ExecutionContext``，供后续 step
通过 ``{{var}}`` 引用。这是实现链式调用（登录拿 token → 后续接口用 token）的关键能力。

抽取器只报告是否取到值，合法 null 也算成功。required / has_default 与
变量提交由 Runner 按规则决定；非法配置抛 ValueError，不能伪装成普通缺失。

作者: yandc
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from threading import RLock
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar

from app.engine.api_engine.exceptions import ExtractorTypeNotFoundError
from app.engine.api_engine.results import ExtractOutcome

if TYPE_CHECKING:
    from app.engine.api_engine.results import ResponseRecord


class BaseExtractor(ABC):
    """抽取器抽象基类。"""

    #: 子类必须覆盖；与 ExtractRule.type 字段对应
    type_name: ClassVar[str] = ""
    version: ClassVar[str] = "1.0"
    parameter_schema: ClassVar[dict[str, Any]] = {
        "type": "object", "required": ["expression"],
        "properties": {"expression": {"type": "string", "minLength": 1}},
        "additionalProperties": False,
    }
    required_capabilities: ClassVar[tuple[str, ...]] = ()

    def validate_config(self, config: dict[str, Any], *, runtime: bool = False) -> None:
        """Optional semantic validation after parameter_schema validation."""

    @abstractmethod
    def extract(
        self,
        response: ResponseRecord,
        name: str,
        expression: str,
        default: Any,
    ) -> ExtractOutcome:
        """执行抽取。

        子类需自己处理"未抽到 → 是否用 default"的逻辑，并填充 ExtractOutcome。
        """


class ExtractorRegistry:
    """抽取器注册中心。"""

    _registry: ClassVar[dict[str, BaseExtractor]] = {}
    _lock: ClassVar[RLock] = RLock()

    @classmethod
    def register(cls, extractor: BaseExtractor) -> None:
        if not extractor.type_name:
            raise ValueError(
                f"抽取器 {extractor.__class__.__name__} 未设置 type_name"
            )
        if not isinstance(extractor.version, str) or not extractor.version:
            raise ValueError("抽取器必须声明非空 version")
        if not isinstance(extractor.parameter_schema, dict):
            raise ValueError("抽取器必须声明 parameter_schema 对象")
        if not isinstance(extractor.required_capabilities, (tuple, list)) or any(
            not isinstance(name, str) or not name for name in extractor.required_capabilities
        ):
            raise ValueError("required_capabilities 必须为能力名称列表")
        with cls._lock:
            if extractor.type_name in cls._registry:
                raise ValueError(f"重复的抽取器类型: {extractor.type_name}")
            cls._registry[extractor.type_name] = extractor

    @classmethod
    def get(cls, type_name: str) -> BaseExtractor:
        try:
            return cls._registry[type_name]
        except KeyError as exc:
            raise ExtractorTypeNotFoundError(
                f"未注册的抽取器类型: '{type_name}'",
                details={"available": sorted(cls._registry.keys())},
            ) from exc

    @classmethod
    def known_types(cls) -> list[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def snapshot(cls):
        with cls._lock:
            snapshot = {}
            for name, plugin in cls._registry.items():
                instance = deepcopy(plugin)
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


def register_extractor(target: type[BaseExtractor]) -> type[BaseExtractor]:
    """装饰器：实例化并注册抽取器子类。"""
    ExtractorRegistry.register(target())
    return target
