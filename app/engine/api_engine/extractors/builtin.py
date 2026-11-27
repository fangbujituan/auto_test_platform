"""Extractors preserve presence, null and failure; Runner owns fallback policy."""
from __future__ import annotations

import re

from app.engine.api_engine._utils import navigate_json_path, parse_json_path
from app.engine.api_engine.checks import _validate_parameters, has_template
from app.engine.api_engine.extractors.base import BaseExtractor, register_extractor
from app.engine.api_engine.results import ExtractOutcome


class CheckedExtractor(BaseExtractor):
    def extract(self, response, name, expression, default=None):
        config = {"expression": expression}
        _validate_parameters(config, self.parameter_schema, runtime=True)
        self.validate_config(config, runtime=True)
        found, value, reason = self._extract(response, expression)
        return ExtractOutcome(name=name, type=self.type_name, expression=expression,
                              value=value if found else default, succeeded=found,
                              message="抽取成功" if found else reason)


@register_extractor
class JsonPathExtractor(CheckedExtractor):
    type_name = "json_path"

    def validate_config(self, config, *, runtime=False):
        if runtime or not has_template(config["expression"]):
            parse_json_path(config["expression"])

    def _extract(self, response, expression):
        found, value = navigate_json_path(response.body, expression)
        return found, value, f"路径 {expression} 未命中"


@register_extractor
class RegexExtractor(CheckedExtractor):
    type_name = "regex"

    def validate_config(self, config, *, runtime=False):
        if runtime or not has_template(config["expression"]):
            try:
                re.compile(config["expression"])
            except re.error as exc:
                raise ValueError(f"正则非法: {exc}") from exc

    def _extract(self, response, expression):
        text = response.body_raw if response.body_raw is not None else ""
        if isinstance(text, bytes):
            text = text.decode(response.encoding or "utf-8", errors="replace")
        if not isinstance(text, str):
            raise ValueError("响应 body_raw 必须为文本或 bytes 数据")
        match = re.search(expression, text)
        if match is None:
            return False, None, "正则未匹配"
        value = match.group(1) if match.re.groups else match.group(0)
        return value is not None, value, "正则分组未命中"


@register_extractor
class HeaderExtractor(CheckedExtractor):
    type_name = "header"

    def _extract(self, response, expression):
        headers = {key.lower(): value for key, value in (response.headers or {}).items()}
        key = expression.lower()
        return key in headers, headers.get(key), f"Header {expression} 不存在"
