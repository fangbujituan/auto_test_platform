from copy import deepcopy
import json

import pytest

from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.exceptions import InvalidRequestSpecError
from app.engine.api_engine.results import RequestRecord, ResponseRecord
from app.engine.api_engine.runtime import RunControl


class FakeTransport:
    def __init__(self, responses=None):
        self.responses = list(responses or [(200, {'token': 'abc', 'ok': True})])
        self.sent = []
        self.closed = False
    def send(self, spec):
        self.sent.append(deepcopy(spec))
        status, body = self.responses[min(len(self.sent)-1,len(self.responses)-1)]
        request = RequestRecord(spec.method,spec.url,spec.headers,spec.params,spec.body,spec.body_type)
        response = ResponseRecord(status,'OK',{},body,json.dumps(body),10,'utf-8',1)
        return request,response,None,None
    def close(self): self.closed=True


def request(**kwargs):
    return {'method':'GET','url':'https://example.test/item',
            'assertions':[{'type':'status_code','config':{'expected':200}}],**kwargs}


def execute(requests, transport=None, **kwargs):
    transport = transport or FakeTransport()
    return ApiEngine(http_client=transport,default_reporters=[]).run({'requests':requests,**kwargs}),transport


def test_chain_commits_verified_typed_values():
    result, transport=execute([request(step_id='login',extracts=[{'name':'ok','type':'json_path','expression':'$.ok'}]),
        request(step_id='read',body='{{ok}}',depends_on=['login'])])
    assert result.gate == 'passed'
    assert transport.sent[1].body is True
    assert result.stats['test_passed'] == 2
    assert transport.closed


def test_unknown_second_check_prevents_first_request():
    transport=FakeTransport()
    with pytest.raises(Exception): execute([request(),request(assertions=[{'type':'not_installed'}])],transport)
    assert not transport.sent


@pytest.mark.parametrize('mode', ['debug', 'verify'])
@pytest.mark.parametrize('url,variables', [
    ('/api/sprints', {}),
    ('api/sprints?token=private-query-value', {}),
    ('{{relative_path}}', {'relative_path': '/api/sprints'}),
])
def test_missing_base_url_is_precise_and_prevents_all_requests(mode, url, variables):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {'mode': mode, 'initial_variables': variables,
               'requests': [request(), request(url=url, base_url='')]}
    validation = engine.validate(payload)
    assert validation['valid'] is False
    error = validation['errors'][0]
    assert error['code'] == 'missing_base_url'
    assert error['field_path'] == 'requests[1].url'
    assert 'absolute' in error['message'] and 'context prefix' in error['message']
    assert 'private-query-value' not in json.dumps(validation)
    with pytest.raises(InvalidRequestSpecError) as failure:
        engine.run(payload)
    assert failure.value.details['code'] == 'missing_base_url'
    assert failure.value.details['field_path'] == 'requests[1].url'
    assert 'private-query-value' not in str(failure.value)
    assert transport.sent == []


@pytest.mark.parametrize('step,options,context_options', [
    (request(url='/api/sprints', base_url='https://example.test'), {}, {}),
    (request(url='/api/sprints'), {'targets': [{'id': 'test', 'base_url': 'https://example.test'}]}, {}),
    (request(url='/api/sprints', prefix_url_id=7), {}, {'prefix_urls': {'7': 'https://example.test'}}),
    (request(url='/api/sprints'), {}, {'prefix_urls': {'default': 'https://example.test'}}),
    (request(url='{{complete_url}}'), {'initial_variables': {'complete_url': 'https://example.test/api/sprints'}}, {}),
    (request(url='/api/sprints', base_url='{{origin}}'), {}, {'project_variables': {'origin': 'https://example.test'}}),
])
def test_base_url_classification_follows_complete_resolution(step, options, context_options):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    context = ExecutionContext(**context_options)
    payload = {'requests': [step], **options}
    assert engine.validate(payload, context=context)['valid'] is True
    assert transport.sent == []
    result = engine.run(payload, context=context)
    assert result.gate == 'passed'
    assert [sent.url for sent in transport.sent] == ['https://example.test/api/sprints']


@pytest.mark.parametrize('use_context', [False, True])
@pytest.mark.parametrize('url', [
    'ftp://example.test/api/sprints',
    'file:///api/sprints',
    'http:api/sprints',
    '//example.test/api/sprints',
    '///example.test/api/sprints',
    'https://user:password@example.test/api/sprints',
])
def test_invalid_absolute_or_network_urls_are_not_missing_base(url, use_context):
    transport = FakeTransport()
    engine = ApiEngine(http_client=transport, default_reporters=[])
    payload = {'requests': [request(url=url)]}
    context = ExecutionContext() if use_context else None
    validation = engine.validate(payload, context=context)
    assert validation['valid'] is False
    assert validation['errors'][0]['code'] == 'invalid_spec'
    with pytest.raises(InvalidRequestSpecError) as failure:
        engine.run(payload, context=context)
    assert failure.value.details['code'] == 'invalid_spec'
    assert transport.sent == []


def test_zero_assertions_never_produces_quality_pass():
    result,_=execute([request(assertions=[])],mode='debug')
    assert result.steps[0].status == 'unverified'
    assert result.gate == 'blocked'
    with pytest.raises(Exception): execute([request(assertions=[])])


def test_negative_expected_status_is_precise():
    result,_=execute([request(assertions=[{'type':'status_code','config':{'expected':400}}])],FakeTransport([(500,{})]))
    assert result.verdict == 'failed'
    assert result.gate == 'failed'


def test_failure_does_not_commit_extracted_output():
    result,transport=execute([request(step_id='login',extracts=[{'name':'token','type':'json_path','expression':'$.token'}]),
         request(step_id='read',headers={'Authorization':'Bearer {{token}}'})],FakeTransport([(500,{'token':'bad'})]))
    assert len(transport.sent) == 1
    assert result.steps[1].status == 'error'
    assert result.gate == 'blocked'


def test_current_step_checks_can_use_pending_extraction():
    result,_=execute([request(extracts=[{'name':'value','type':'json_path','expression':'$.ok'}],
        assertions=[{'type':'json_path','config':{'path':'$.ok','op':'equals','value':'{{value}}'}}])])
    assert result.gate == 'passed'


def test_fail_fast_materializes_all_planned_instances():
    result,transport=execute([request(),request(),request()],FakeTransport([(500,{})]),iterations=2,fail_strategy='fail_fast')
    assert len(transport.sent)==1
    assert [s.status for s in result.steps]==['failed']+['skipped']*5
    assert result.total==6 and result.stats['test_total']==6
    assert result.gate=='blocked'


def test_cancel_before_send_leaves_evidence_and_no_http():
    transport=FakeTransport()
    result=ApiEngine(http_client=transport,default_reporters=[]).run({'requests':[request(),request()]},control=RunControl(cancel_check=lambda:True))
    assert result.lifecycle=='cancelled' and not transport.sent
    assert len(result.steps)==2 and result.gate=='blocked'


class BrokenReporter:
    required=True
    def on_collection_started(self,spec,ctx): raise RuntimeError('unavailable')


def test_required_reporter_failure_prevents_business_request():
    transport=FakeTransport()
    result=ApiEngine(http_client=transport,default_reporters=[]).run({'requests':[request()]},reporters=[BrokenReporter()])
    assert not transport.sent
    assert result.report_status=='failed' and result.gate=='blocked'


class FinalBrokenReporter:
    required=True
    def on_collection_finished(self,result,ctx): raise RuntimeError('commit failed')


def test_report_failure_keeps_verified_facts_without_replaying():
    transport=FakeTransport()
    result=ApiEngine(http_client=transport,default_reporters=[]).run({'requests':[request()]},reporters=[FinalBrokenReporter()])
    assert len(transport.sent)==1
    assert result.steps[0].status=='passed'
    assert result.report_status=='failed' and result.gate=='blocked'


def test_optional_report_failure_can_degrade_success():
    reporter=FinalBrokenReporter(); reporter.required=False
    result=ApiEngine(http_client=FakeTransport(),default_reporters=[]).run({'requests':[request()]},reporters=[reporter])
    assert result.report_status=='degraded' and result.gate=='passed'


def test_rows_iterations_are_isolated():
    result,transport=execute([request(body='{{value}}')],data_rows=[{'id':'a','values':{'value':0}},{'id':'b','values':{'value':False}}],iterations=2)
    assert [r.body for r in transport.sent]==[0,0,False,False]
    assert len({s.instance_id for s in result.steps})==4


def test_matrix_limit_preflight():
    transport=FakeTransport()
    with pytest.raises(Exception): execute([request()],transport,matrix={'x':list(range(20))},limits={'max_instances':10})
    assert not transport.sent


@pytest.mark.parametrize('payload', [None, [], 123, {'sensitive_paths': None},
    {'sensitive_paths': [1]}, {'initial_variables': None},
    {'requests': [request(url=123)]}])
def test_invalid_input_returns_structured_validation_error(payload):
    result = ApiEngine(default_reporters=[]).validate(payload)
    assert result['valid'] is False
    assert result['errors'][0]['phase'] == 'validate'


def test_marked_secrets_redacted_but_sent_intact():
    transport=FakeTransport([(200,{'echo':'test-secret-123'})])
    ctx=ExecutionContext(secrets=['test-secret-123'])
    result=ApiEngine(http_client=transport,default_reporters=[]).run({'requests':[request(headers={'Authorization':'Bearer test-secret-123'})]},context=ctx)
    assert transport.sent[0].headers['Authorization']=='Bearer test-secret-123'
    assert 'test-secret-123' not in json.dumps(result.to_dict())


def test_registered_targets_cannot_be_widened_by_payload():
    transport=FakeTransport()
    ctx=ExecutionContext(policy={'allowed_origins':['https://authorized.test']})
    with pytest.raises(Exception): ApiEngine(http_client=transport).run({'requests':[request()]},context=ctx)
    assert not transport.sent


def test_known_variable_origin_is_rejected_before_earlier_valid_step():
    transport = FakeTransport()
    context = ExecutionContext(policy={'allowed_origins': ['https://example.test']})
    payload = {'initial_variables': {'origin': 'https://outside.invalid'},
               'requests': [request(), request(url='{{origin}}/resource')]}
    with pytest.raises(Exception):
        ApiEngine(http_client=transport, default_reporters=[]).run(payload, context=context)
    assert transport.sent == []


@pytest.mark.parametrize('policy,step', [
    ({'allowed_methods': ['GET']}, request(method='POST')),
    ({'allow_retries': False}, request(retry={'max_attempts': 2, 'authorized': True, 'idempotent': True})),
    ({'allow_cleanup_on_cancel': False}, request(role='cleanup', action_statuses=[200], cleanup_on_cancel=True)),
    ({'allowed_plugins': ['status_code']}, request(extracts=[{'type': 'json_path', 'name': 'value', 'expression': '$.value'}])),
])
def test_spec_cannot_authorize_capability_disallowed_by_host(policy, step):
    transport = FakeTransport()
    result = ApiEngine(http_client=transport, default_reporters=[]).validate(
        {'requests': [step]}, context=ExecutionContext(policy=policy))
    assert result['valid'] is False
    assert not transport.sent


def test_cleanup_runs_after_main_failure_with_declared_input():
    result,transport=execute([request(step_id='main'),request(step_id='cleanup',role='cleanup',action_statuses=[200])],FakeTransport([(500,{}),(200,{})]),fail_strategy='fail_fast')
    assert len(transport.sent)==2
    assert result.steps[1].status=='passed'
    assert result.stats['test_total']==1
    assert result.verdict=='failed', result.to_dict()
