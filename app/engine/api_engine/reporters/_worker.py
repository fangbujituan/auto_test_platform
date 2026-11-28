"""Lightweight entry point for an isolated reporter callback.

Keep runner, HTTP and validation imports out of logging-only worker startup.
Database adapters receive only their explicit Flask configuration.
"""
from __future__ import annotations


def _invoke_reporter(reporter, hook, payload, report_ctx, flask_config):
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
