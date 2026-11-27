from types import SimpleNamespace
import json
import pytest
from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext
from app.engine.api_engine.runtime import RunControl
from tests.api_engine.unit.test_core_execution import FakeTransport, request, execute


class Refresh:
    def authenticate(self,config,credential): return {'Authorization':'Bearer '+credential}
    def refresh(self,config,credential): return 'new-token'


def test_refresh_is_not_implicit_replay():
    transport=FakeTransport([(401,{}),(200,{})])
    ctx=ExecutionContext(policy={'credentials':{'test':'old-token'},'credential_refs':['test']},providers={'fake':Refresh()})
    spec={'requests':[request(auth={'provider':'fake','credential_ref':'test','refresh':True})]}
    result=ApiEngine(http_client=transport,default_reporters=[]).run(spec,context=ctx)
    assert len(transport.sent)==1 and result.verdict=='failed'


def test_authorized_refresh_replay_has_one_instance_two_attempts():
    transport=FakeTransport([(401,{}),(200,{})])
    ctx=ExecutionContext(policy={'credentials':{'test':'old-token'},'credential_refs':['test']},providers={'fake':Refresh()})
    spec={'requests':[request(auth={'provider':'fake','credential_ref':'test','refresh':True},
        retry={'max_attempts':2,'idempotent':True,'authorized':True,'idempotency_key':'stable'})]}
    result=ApiEngine(http_client=transport,default_reporters=[]).run(spec,context=ctx)
    assert result.gate=='passed' and result.total==1 and result.stats['attempts']==2
    assert transport.sent[1].headers['Authorization']=='Bearer new-token'
    assert all(r.headers['Idempotency-Key']=='stable' for r in transport.sent)
    output=json.dumps(result.to_dict())
    assert 'old-token' not in output and 'new-token' not in output


def test_cross_target_diff_with_baseline_check():
    comparisons=[{'type':'status_code','config':{'expected':200}},
                 {'type':'response_compare','config':{'response_id':'read','target_id':'base','path':'$'}}]
    result,transport=execute([request(step_id='read',assertions=comparisons)],FakeTransport([(200,{'a':1}),(200,{'a':2})]),
        targets=[{'id':'base'},{'id':'next'}])
    assert len(transport.sent)==2
    assert result.steps[0].status=='passed'
    assert result.steps[1].status=='failed'
    assert result.gate=='failed'


def test_cleanup_does_not_propagate_failed_extraction():
    result,transport=execute([
        request(step_id='create',extracts=[{'name':'resource','type':'json_path','expression':'$.id'}]),
        request(step_id='clean',role='cleanup',action_statuses=[200],url='https://example.test/{{resource}}')],
        FakeTransport([(500,{'id':'unknown'})]))
    assert len(transport.sent)==1
    assert result.steps[-1].status=='error'


def test_poll_is_complete_predicate_and_records_observations():
    transport=FakeTransport([(200,{'ready':False}),(200,{'ready':True})])
    result,_=execute([request(poll={'observer':'http','conditions':[{'type':'json_path','config':{'path':'$.ready','value':True,'op':'equals'}}],
        'timeout':5,'interval':0.01})],transport)
    assert result.gate=='passed'
    assert any(event['type']=='poll_completed' for event in result.events)


def test_invalid_poll_prevents_main_write():
    transport=FakeTransport()
    with pytest.raises(Exception): execute([request(method='POST',poll={'conditions':[{'type':'status_code','config':{'expected':200}}]})],transport)
    assert not transport.sent


def test_current_response_relation():
    result,_=execute([request(step_id='one'),request(step_id='two',assertions=[{'type':'response_compare','config':{'response_id':'one'}}])])
    assert result.gate=='passed'
