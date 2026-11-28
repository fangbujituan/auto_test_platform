"""Lightweight entry point for an isolated reporter callback.

Keep runner, HTTP and validation imports out of logging-only worker startup.
Database adapters receive only their explicit Flask configuration.
"""
from __future__ import annotations

from multiprocessing import parent_process


def _invoke_reporter(reporter, hook, payload, report_ctx, flask_config):
    try:
        if flask_config:
            from flask import Flask
            from app.models.base import db
            app = Flask('engine-report-sink')
            app.config.update(flask_config)
            db.init_app(app)
            with app.app_context():
                getattr(reporter, hook)(payload, report_ctx)
                db.session.remove()
        else:
            getattr(reporter, hook)(payload, report_ctx)
        return reporter.__dict__
    finally:
        if parent_process() is not None:
            # Drain optional reporter logs within the outer hard deadline. A
            # required reporter must acknowledge its result immediately: waiting
            # for ordinary logs could consume the remaining budget after commit
            # and incorrectly turn successful persistence into a report failure.
            try:
                from app.utils.async_logging import shutdown_async_logging
                shutdown_async_logging(timeout=0.0 if getattr(reporter, 'required', False) else 2.0)
            except Exception:
                pass
