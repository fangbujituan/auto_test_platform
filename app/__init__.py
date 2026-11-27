"""
自动化测试平台源码包。

作者: yandc
创建时间: 2026-01-13
"""
def create_app(*args, **kwargs):
    """Load the web host only when requested; core imports have no side effects."""
    from app.flask_app import create_app as factory
    return factory(*args, **kwargs)
