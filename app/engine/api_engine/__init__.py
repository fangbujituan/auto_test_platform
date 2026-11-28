"""
api_engine：接口测试统一执行引擎。

对外只暴露一个门面 ``ApiEngine``，内部按职责拆分子包：

- ``specs``       运行时输入 DTO（RequestSpec / CollectionSpec / AssertionRule / ExtractRule）
- ``results``     运行时输出 DTO（StepResult / CollectionResult / 各类 Outcome）
- ``exceptions``  引擎自有异常
- ``context``     ExecutionContext，按 run_id 隔离的上下文
- ``variables``   变量解析（{{var}} 渲染、prefix_url 解析、global params 合并）
- ``http``        HttpClient，唯一的 HTTP IO 出口
- ``assertions``  断言注册中心 + 6 种内置断言
- ``extractors``  抽取注册中心 + 3 种内置抽取器
- ``strategies``  失败策略（ContinueOnError / FailFast）
- ``runner``      StepExecutor + SequenceRunner
- ``loaders``     数据适配层（dict / apis / test_cases / automation_tasks → spec）
- ``reporters``   报告器（控制台 / AutomationDb / TestResultDb）

调用方仅需：

    from app.engine.api_engine import ApiEngine, get_api_engine

老的接口测试流水线代码（``liu_shui_xian.py`` / ``test_factory.py`` /
``read_env.py`` / ``read_case.py`` / ``assertion_handler.py`` /
``report_generator.py``）已迁入 ``app/engine/_legacy/``，仅作历史归档，
不被任何业务路径引用，import 时会触发 ``DeprecationWarning``。

作者: yandc
"""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.engine.api_engine.engine import ApiEngine, get_api_engine, reset_api_engine

# 异常
from app.engine.api_engine.exceptions import (  # noqa: F401
    ApiEngineError,
    AssertionTypeNotFoundError,
    ExtractorTypeNotFoundError,
    ExtractFailedError,
    HttpInvocationError,
    InvalidRequestSpecError,
    LoaderError,
)

# 输入 DTO
from app.engine.api_engine.specs import (  # noqa: F401
    AssertionRule,
    CollectionSpec,
    ExtractRule,
    RequestSpec,
)

# 输出 DTO
from app.engine.api_engine.results import (  # noqa: F401
    AssertionOutcome,
    CollectionResult,
    ExtractOutcome,
    RequestRecord,
    ResponseRecord,
    StepResult,
)

# Spawn workers also import this package to load runtime/DTO/reporter modules.
# Load the full execution pipeline only when a caller asks for the facade.
# Its imports still register built-in assertions and extractors before use.
def __getattr__(name):
    if name in {"ApiEngine", "get_api_engine", "reset_api_engine"}:
        from importlib import import_module
        value = getattr(import_module(".engine", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))

__all__ = [
    # 异常
    "ApiEngineError",
    "AssertionTypeNotFoundError",
    "ExtractorTypeNotFoundError",
    "ExtractFailedError",
    "HttpInvocationError",
    "InvalidRequestSpecError",
    "LoaderError",
    # 输入 DTO
    "AssertionRule",
    "CollectionSpec",
    "ExtractRule",
    "RequestSpec",
    # 输出 DTO
    "AssertionOutcome",
    "CollectionResult",
    "ExtractOutcome",
    "RequestRecord",
    "ResponseRecord",
    "StepResult",
    # 门面
    "ApiEngine",
    "get_api_engine",
    "reset_api_engine",
]
