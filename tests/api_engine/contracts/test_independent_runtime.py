"""Public import and execution must not load the web/ORM/AI host."""
import os
from pathlib import Path
import subprocess
import sys


def test_public_entry_with_host_imports_unavailable(tmp_path):
    project = Path(__file__).resolve().parents[3]
    script = tmp_path / 'standalone.py'
    script.write_text('''import importlib.abc
import sys
class NoHost(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'flask','flask_sqlalchemy','sqlalchemy','dotenv','langchain','langgraph'}:
            raise ImportError('Host module unavailable: ' + fullname)
sys.meta_path.insert(0, NoHost())
from app.engine.api_engine import ApiEngine
from app.engine.api_engine.results import RequestRecord, ResponseRecord
class Fake:
    def send(self, spec):
        return (RequestRecord(spec.method,spec.url,{}, {},None,'json'),
                ResponseRecord(200,'OK',{}, {'value':1}, '{"value":1}',11,'utf-8',1),None,None)
    def close(self): pass
if __name__ == '__main__':
    result=ApiEngine(http_client=Fake(),default_reporters=[]).run({'requests':[
      {'method':'GET','url':'https://example.test','assertions':[{'type':'status_code','config':{'expected':200}}]}]})
    assert result.gate=='passed', result.to_dict()
    assert not any(name.startswith(('flask','sqlalchemy','dotenv','langchain')) for name in sys.modules)
    print('independent-runtime-ok')
''')
    env = {'PATH':os.environ.get('PATH',''), 'PYTHONPATH':str(project), 'PYTHONNOUSERSITE':'1'}
    result = subprocess.run([sys.executable,str(script)],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=15)
    assert result.returncode == 0, result.stdout+result.stderr
    assert result.stdout.strip() == 'independent-runtime-ok'


def test_repeated_end_failure_cancel_closes_all_clients():
    from app.engine.api_engine import ApiEngine
    from app.engine.api_engine.runtime import RunControl
    from tests.api_engine.unit.test_core_execution import FakeTransport, request
    clients=[]
    for index in range(100):
        client=FakeTransport([(500 if index%3==1 else 200,{})])
        clients.append(client)
        control=RunControl(cancel_check=(lambda:True) if index%3==2 else None)
        result=ApiEngine(http_client=client,default_reporters=[]).run({'mode':'debug','requests':[request(assertions=[])]},control=control)
        assert result.gate=='blocked'
        assert result.error_message is None, result.to_dict()
        assert result.steps[0].status == ('skipped' if index % 3 == 2 else 'unverified'), result.to_dict()
    assert all(client.closed for client in clients)
