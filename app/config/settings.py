"""
应用程序配置设置。

所有配置值从环境变量读取，默认值见 .env.example。
作者: yandc
创建时间: 2026-01-13
"""
import os
from pathlib import Path


class Config:
    """基础配置。"""

    SECRET_KEY = os.getenv("SECRET_KEY")

    # JSON配置 - 确保中文正常显示
    JSON_AS_ASCII = False
    JSONIFY_MIMETYPE = "application/json; charset=utf-8"

    # MySQL配置
    MYSQL_HOST = os.getenv("MYSQL_HOST")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", 3306))
    MYSQL_USER = os.getenv("MYSQL_USER")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD")
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE")

    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}"
        f"@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}?charset=utf8mb4"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Project-independent evaluations. Suite files contain trusted runner config.
    EVALUATION_SUITES_FILE = os.getenv("EVALUATION_SUITES_FILE") or str(Path(__file__).with_name("evaluation_suites.json"))
    EVALUATION_RESULTS_DIR = os.getenv("EVALUATION_RESULTS_DIR") or str(Path(__file__).resolve().parents[2] / "evaluation-results")
    EVALUATION_SKILL_UP_BIN = os.getenv("EVALUATION_SKILL_UP_BIN") or str(Path(__file__).resolve().parents[2] / ".tools/skill-up")
    EVALUATION_WORKER_ENABLED = os.getenv("EVALUATION_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}
    EVALUATION_AGENTS_FILE = os.getenv("EVALUATION_AGENTS_FILE") or str(Path(__file__).with_name("evaluation_agents.json"))
    EVALUATION_LOCAL_SKILL_ROOTS = os.getenv("EVALUATION_LOCAL_SKILL_ROOTS", os.pathsep.join([str(Path(__file__).resolve().parents[2]), str(Path.home() / ".codex/skills"), str(Path.home() / ".agents/skills")])).split(os.pathsep)
    EVALUATION_GIT_HOSTS = os.getenv("EVALUATION_GIT_HOSTS", "github.com,gitlab.com,gitee.com").split(",")


class DevelopmentConfig(Config):
    """开发环境配置。"""

    DEBUG = True


class TestingConfig(Config):
    """测试环境配置。"""

    TESTING = True
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


class ProductionConfig(Config):
    """生产环境配置。"""

    DEBUG = False


config = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
