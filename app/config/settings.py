"""
应用程序配置设置。

所有配置值从环境变量读取，默认值见 .env.example。
作者: yandc
创建时间: 2026-01-13
"""
import os
import json
from pathlib import Path


class Config:
    """基础配置。"""

    SECRET_KEY = os.getenv("SECRET_KEY")
    # Authentication settings are parsed/validated at app creation by
    # app.services.auth.config.configure_auth (AUTH_MODE defaults to local).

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

    # Shared private file storage; never expose this directory as static files.
    FILE_STORAGE_DIR = os.getenv("FILE_STORAGE_DIR") or str(Path(__file__).resolve().parents[2] / "file-storage")
    FILE_MAX_UPLOAD_BYTES = int(os.getenv("FILE_MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))
    FILE_TEMP_TTL_HOURS = int(os.getenv("FILE_TEMP_TTL_HOURS", "24"))
    FILE_TRASH_RETENTION_DAYS = int(os.getenv("FILE_TRASH_RETENTION_DAYS", "7"))

    # Python script limits are defined once; environment overrides are loaded here.
    from app.config.api_scripts import script_limits as _script_limits
    for _key, _value in _script_limits(os.environ).items():
        locals()["API_SCRIPT_" + _key.upper()] = _value
    del _key, _value, _script_limits

    # Opt in only after readers and the additive API engine migration are ready.
    API_ENGINE_V2_ENABLED = os.getenv("API_ENGINE_V2_ENABLED", "false").lower() in {"1", "true", "yes"}
    AUTOMATION_ENGINE_ENABLED = os.getenv("AUTOMATION_ENGINE_ENABLED", "false").lower() in {"1", "true", "yes"}
    API_ENGINE_STORAGE_KEY = os.getenv("API_ENGINE_STORAGE_KEY")
    API_ENGINE_DOMAIN = os.getenv("API_ENGINE_DOMAIN", "atp")
    API_ENGINE_WORKER_ENABLED = os.getenv("API_ENGINE_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}
    API_ENGINE_CONCURRENCY = int(os.getenv("API_ENGINE_CONCURRENCY", "2"))
    API_ENGINE_CAPACITY = int(os.getenv("API_ENGINE_CAPACITY", "100"))
    API_ENGINE_IDEMPOTENCY_SECONDS = int(os.getenv("API_ENGINE_IDEMPOTENCY_SECONDS", "86400"))
    API_ENGINE_LEASE_SECONDS = float(os.getenv("API_ENGINE_LEASE_SECONDS", "30"))
    API_ENGINE_MAX_TIMEOUT = float(os.getenv("API_ENGINE_MAX_TIMEOUT", "300"))
    API_ENGINE_MAX_INPUT_BYTES = int(os.getenv("API_ENGINE_MAX_INPUT_BYTES", "4000000"))
    API_ENGINE_SYNC_WAIT_SECONDS = float(os.getenv("API_ENGINE_SYNC_WAIT_SECONDS", "10"))
    API_ENGINE_PROJECT_POLICIES = json.loads(os.getenv("API_ENGINE_PROJECT_POLICIES", "{}"))

    # Project-independent evaluations. Suite files contain trusted runner config.
    EVALUATION_SUITES_FILE = os.getenv("EVALUATION_SUITES_FILE") or str(Path(__file__).with_name("evaluation_suites.json"))
    EVALUATION_RESULTS_DIR = os.getenv("EVALUATION_RESULTS_DIR") or str(Path(__file__).resolve().parents[2] / "evaluation-results")
    EVALUATION_SKILL_UP_BIN = os.getenv("EVALUATION_SKILL_UP_BIN") or str(Path(__file__).resolve().parents[2] / ".tools/skill-up")
    EVALUATION_WORKER_ENABLED = os.getenv("EVALUATION_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}
    EVALUATION_AGENTS_FILE = os.getenv("EVALUATION_AGENTS_FILE") or str(Path(__file__).with_name("evaluation_agents.json"))
    EVALUATION_LOCAL_SKILL_ROOTS = os.getenv("EVALUATION_LOCAL_SKILL_ROOTS", os.pathsep.join([str(Path(__file__).resolve().parents[2]), str(Path.home() / ".codex/skills"), str(Path.home() / ".agents/skills")])).split(os.pathsep)
    EVALUATION_GIT_HOSTS = os.getenv("EVALUATION_GIT_HOSTS", "github.com,gitlab.com,gitee.com").split(",")

    # Project-scoped Skill acceptance; explicit opt-in after isolated runner setup.
    SKILL_EVALUATION_WORKER_ENABLED = os.getenv("SKILL_EVALUATION_WORKER_ENABLED", "false").lower() in {"1", "true", "yes"}
    SKILL_EVALUATION_RUNTIMES_FILE = os.getenv("SKILL_EVALUATION_RUNTIMES_FILE") or str(Path(__file__).with_name("skill_evaluation_runtimes.json"))
    SKILL_EVALUATION_STORAGE_DIR = os.getenv("SKILL_EVALUATION_STORAGE_DIR") or str(Path(__file__).resolve().parents[2] / "skill-evaluation-packages")
    SKILL_EVALUATION_RESULTS_DIR = os.getenv("SKILL_EVALUATION_RESULTS_DIR") or str(Path(__file__).resolve().parents[2] / "skill-evaluation-results")
    SKILL_EVALUATION_DOCKER_BIN = os.getenv("SKILL_EVALUATION_DOCKER_BIN", "docker")
    SKILL_EVALUATION_GIT_HOSTS = [host.strip() for host in os.getenv("SKILL_EVALUATION_GIT_HOSTS", "github.com").split(",") if host.strip()]
    SKILL_EVALUATION_MAX_UPLOAD_BYTES = int(os.getenv("SKILL_EVALUATION_MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))
    SKILL_EVALUATION_MAX_UNITS = int(os.getenv("SKILL_EVALUATION_MAX_UNITS", "1800"))
    SKILL_EVALUATION_MAX_PENDING_RUNS = int(os.getenv("SKILL_EVALUATION_MAX_PENDING_RUNS", "20"))
    SKILL_EVALUATION_MAX_CONCURRENT_RUNS = int(os.getenv("SKILL_EVALUATION_MAX_CONCURRENT_RUNS", "20"))
    SKILL_EVALUATION_PROJECT_CONCURRENCY = int(os.getenv("SKILL_EVALUATION_PROJECT_CONCURRENCY", "2"))
    SKILL_EVALUATION_LEASE_SECONDS = float(os.getenv("SKILL_EVALUATION_LEASE_SECONDS", "60"))
    SKILL_EVALUATION_PIPELINE_USER_IDS = [int(value.strip()) for value in os.getenv("SKILL_EVALUATION_PIPELINE_USER_IDS", "").split(",") if value.strip()]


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
