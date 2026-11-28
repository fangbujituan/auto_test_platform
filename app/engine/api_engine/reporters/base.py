"""
Reporter 框架基础：Protocol 定义。

引擎为每次 collection 执行依次发出三类事件：
- ``on_collection_started``  开始（创建 DB 行 / 打印开始横幅）
- ``on_step_completed``      每步完成（写 detail 行 / 增量打印）
- ``on_collection_finished`` 结束（更新汇总 / 打印总结）

任意 Reporter 实现 SHALL 满足：
- 必需持久化报告器声明 required=True；写入失败必须抛出，不能吞掉。
- SequenceRunner 将失败转换为 report_status；必需失败阻断后续发送与门禁，
  可选失败标记 degraded。最终回调收到的门禁仍为待确认状态。
- 可选 on_event(event, ctx) 接收 attempt、鉴权与观察的开始/终态证据。
- 普通回调在有截止时间的子进程中运行，须可序列化；bounded_host 仅供
  自行隔离阻塞 I/O 的可信宿主适配器使用。
- 未改写的内置 ConsoleReporter 回调只在当前线程非阻塞入队，仍检查硬截止；
  日志 handler 在后台运行，队列拒收标记 degraded。子类及重写回调仍须隔离。
- 需要平台数据库上下文的适配器声明 requires_flask_context=True；
  同一运行中的其他报告器不会因此初始化 Flask 或数据库组件。

作者: yandc
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from app.engine.api_engine.context import ExecutionContext
    from app.engine.api_engine.results import CollectionResult, StepResult
    from app.engine.api_engine.specs import CollectionSpec


@runtime_checkable
class Reporter(Protocol):
    """报告器协议（鸭子类型）。"""

    def on_collection_started(
        self,
        spec: CollectionSpec,
        ctx: ExecutionContext,
    ) -> None:
        """整批执行开始。"""

    def on_step_completed(
        self,
        step: StepResult,
        ctx: ExecutionContext,
    ) -> None:
        """单步执行完成。"""

    def on_collection_finished(
        self,
        result: CollectionResult,
        ctx: ExecutionContext,
    ) -> None:
        """整批执行结束。"""


class NoopReporter:
    """空实现：测试或无需 reporter 时使用，避免 None 判空。"""

    def on_collection_started(self, spec, ctx) -> None:  # noqa: ARG002
        return None

    def on_step_completed(self, step, ctx) -> None:  # noqa: ARG002
        return None

    def on_collection_finished(self, result, ctx) -> None:  # noqa: ARG002
        return None
