"""Pure, per-chain runtime context. Platform configuration is injected by adapters."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import datetime
import json
from uuid import uuid4

from .variables.resolver import VariableResolver


class ExecutionContext:
    def __init__(self, *, project_id=0, environment_id=None, initial_variables=None,
                 project_variables=None, run_id=None, policy=None, global_headers=None,
                 prefix_urls=None, secrets=None, providers=None, observers=None):
        self.run_id = run_id or str(uuid4())
        self.project_id = project_id
        self.environment_id = environment_id
        self.started_at = datetime.now()
        self._initial = deepcopy(initial_variables or {})
        self._project_vars = deepcopy(project_variables or {})
        self._extracted = {}
        self.invalid_variables = set()
        self.policy = deepcopy(policy or {})
        self.global_headers = deepcopy(global_headers or {})
        self.prefix_urls = deepcopy(prefix_urls or {})
        self.secrets = list(secrets or [])
        self.providers = dict(providers or {})
        self.observers = dict(observers or {})
        self.responses = {}
        self.warnings = []
        self.allow_missing_variables = False
        self.control = None
        self.redactor = None
        self.target_id = 'default'
        self.data_row_id = 'default'
        self.iteration_index = 0
        self.workflow_path = []
        self.assertions = {}
        self.extractors = {}

    @property
    def variables(self):
        return deepcopy({k:v for k,v in {**self._project_vars, **self._initial, **self._extracted}.items() if k not in self.invalid_variables})

    def update_extracted(self, values):
        self._extracted.update(deepcopy(values))
        self.invalid_variables.difference_update(values)

    def fork(self, *, values=None, target=None, iteration=0, row_id='default'):
        child = ExecutionContext(project_id=self.project_id, environment_id=self.environment_id,
            initial_variables={**self._initial, **(values or {})}, project_variables=self._project_vars,
            run_id=self.run_id, policy=self.policy, global_headers=self.global_headers,
            prefix_urls=self.prefix_urls, secrets=self.secrets, providers=self.providers, observers=self.observers)
        child.target_id = (target or {}).get('id', 'default')
        child.data_row_id, child.iteration_index = str(row_id), iteration
        child.control, child.redactor = self.control, self.redactor
        child.assertions, child.extractors = self.assertions, self.extractors
        child.allow_missing_variables = self.allow_missing_variables
        child.workflow_path = list(self.workflow_path)
        return child

    def render(self, value, *, string=False):
        resolver = VariableResolver()
        rendered = resolver.render_string(value, self.variables) if string else resolver.render_value(value, self.variables)
        if resolver.missing_keys:
            message = 'Missing variables: ' + ', '.join(sorted(resolver.missing_keys))
            if not self.allow_missing_variables:
                raise ValueError(message)
            self.warnings.append(message)
        return rendered

    def render_request(self, spec):
        retry = dict(spec.retry)
        if 'idempotency_key' in retry:
            retry['idempotency_key'] = self.render(retry['idempotency_key'], string=True)
        return replace(spec, name=self.render(spec.name, string=True), url=self.render(spec.url, string=True),
            base_url=self.render(spec.base_url, string=True), headers=self.render_headers(spec.headers),
            params=self.render(spec.params), body=self.render(spec.body),
            module=self.render(spec.module, string=True), service=self.render(spec.service, string=True),
            assertions=list(spec.assertions),
            extracts=[replace(e, expression=self.render(e.expression, string=True), default=self.render(e.default))
                      for e in spec.extracts],
            retry=retry, poll=dict(spec.poll), auth=self.render(spec.auth))

    def render_headers(self, headers):
        # Header values are text even when a complete placeholder resolves to a
        # typed script value. JSON bodies retain their native types separately.
        values = self.render(headers)
        return {name: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
                for name, value in values.items()}

    def request_base_url(self, spec):
        """Select a request's original base without rendering its variables."""
        base = spec.base_url or self.prefix_urls.get(str(spec.prefix_url_id), '')
        if not base:
            base = self.prefix_urls.get(f'{spec.module or ""}:{spec.service or ""}', self.prefix_urls.get('default', ''))
        return base

    def resolve_full_url(self, spec):
        if spec.url.startswith(('https://', 'http://')):
            return spec.url
        base = self.request_base_url(spec)
        if not spec.base_url:
            # Configured prefixes are still templates here. Resolve them after
            # the pre-script using the same variables as URL, headers and body.
            base = self.render(base, string=True)
        return base.rstrip('/') + '/' + spec.url.lstrip('/') if base else spec.url

    def merge_global_params_into_headers(self, headers):
        result = dict(self.global_headers)
        lower = {str(k).lower() for k in headers}
        result = {k: v for k, v in result.items() if k.lower() not in lower}
        result.update(headers)
        return result
