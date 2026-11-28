"""Full query traversal uses bounded scalar projections and real project authorization."""
from datetime import date, datetime
import time
import json

import pytest
from sqlalchemy import event

from app.models.base import db
from app.models.requirement import Requirement
from app.models.requirement_extension import RequirementExtension, RequirementPersonalMark
from app.routes.requirement_projection import requirement_projection_blp
from app.tests.test_requirement_workbench import app as base_app, client


@pytest.fixture
def app(base_app):
    base_app.register_blueprint(requirement_projection_blp)
    with base_app.app_context():
        for identifier in range(100, 460):
            db.session.add(Requirement(id=identifier, req_number=f"ATP{identifier:06}", project_id=1,
                creator_id=1, title=f"Projection {identifier}", description="large-content-" * 3000,
                status="testing" if identifier % 2 else "draft", priority="high" if identifier % 3 else "low",
                created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 2, 1),
                planned_start_date=date(2026, 1, 1) if identifier == 100 else None,
                planned_end_date=date(2027, 1, 1) if identifier == 459 else None))
        db.session.flush()
        db.session.add(RequirementExtension(requirement_id=459,parent_id=100))
        db.session.commit()
    return base_app


def batch(client, **params):
    return client.get('/api/requirements/projection',query_string={"project_id":1,**params})


def collect(client, **params):
    rows, cursor, snapshot = [], None, None
    while True:
        response=batch(client,**params,**({"cursor":cursor,"snapshot":snapshot} if cursor else {}))
        assert response.status_code == 200, response.json
        data=response.json['data'];rows.extend(data['items'])
        if data['complete']:
            assert len(rows) == data['summary']['total']
            return rows,data
        cursor,snapshot=data['next_cursor'],data['snapshot']


@pytest.mark.parametrize('sort_by,sort_order',[('updated_at','desc'),('created_at','asc'),('priority','desc'),('priority','asc')])
def test_traverses_every_match_across_original_pages_in_the_same_order(client,sort_by,sort_order):
    rows,data=collect(client,limit=71,sort_by=sort_by,sort_order=sort_order)
    assert len(rows)==366 and len({row['id'] for row in rows})==366
    full=[]
    for page in range(1,5):
        response=client.get('/api/requirements',query_string={'project_id':1,'per_page':100,'page':page,'sort_by':sort_by,'sort_order':sort_order})
        full.extend(response.json['data']['items'])
    assert [row['id'] for row in rows]==[row['id'] for row in full]
    assert data['summary']['date_range']=={'start':'2026-01-01','end':'2027-01-01'}
    assert sum(data['summary']['status_counts'].values())==366
    assert all('description' not in row and 'custom_values' not in row and 'tags' not in row for row in rows)


def test_scope_filters_and_cross_batch_parent_are_explicit(client):
    response=batch(client,limit=5,keyword='Projection')
    data=response.json['data']
    child=next(row for row in data['items'] if row['id']==459)
    assert child['parent_id']==100 and child['parent_title']=='Projection 100' and child['parent_matches'] is True
    assert data['summary']['total']==360
    rows,data=collect(client,limit=40,statuses='testing',priorities='high',keyword='Projection')
    assert all(row['status']=='testing' and row['priority']=='high' for row in rows)
    recent,_=collect(client,scope='recent',recent_ids='459,100,7,1',limit=2)
    assert [row['id'] for row in recent]==[459,100,1]
    excluded=batch(client,statuses='testing',keyword='Projection').json['data']
    assert next(row for row in excluded['items'] if row['id']==459)['parent_matches'] is False


def test_advanced_and_personal_filters_share_the_same_query_contract(app,client):
    with app.app_context():
        db.session.add(RequirementPersonalMark(requirement_id=459,user_id=1,favorited=True,followed=False))
        db.session.commit()
    expression=json.dumps({'op':'and','conditions':[{'field':'title','operator':'contains','value':'Projection'},{'field':'status','operator':'eq','value':'testing'}]})
    rows,data=collect(client,personal='favorited',advanced_filter=expression,limit=5)
    assert [row['id'] for row in rows]==[459]
    assert data['summary']['status_counts']=={'testing':1} and rows[0]['parent_matches'] is False
    assert batch(client,advanced_filter='broken').status_code==400


def test_cursors_reject_changed_queries_mutations_deleted_anchors_and_bad_sizes(app,client):
    data=batch(client,limit=5).json['data'];cursor={'cursor':data['next_cursor'],'snapshot':data['snapshot'],'limit':5}
    assert batch(client,**cursor,statuses='testing').status_code==409
    with app.app_context():
        record=db.session.get(Requirement,100);record.title='Changed';db.session.commit()
    assert batch(client,**cursor).status_code==409
    data=batch(client,limit=5).json['data'];cursor={'cursor':data['next_cursor'],'snapshot':data['snapshot'],'limit':5}
    with app.app_context():
        db.session.delete(db.session.get(Requirement,int(data['next_cursor'])));db.session.commit()
    assert batch(client,**cursor).status_code==409
    for params in ({'limit':501},{'limit':0},{'cursor':'bad'},{'cursor':100},{'snapshot':'bad'}):
        assert batch(client,**params).status_code==400


def test_projection_auth_permissions_and_project_boundary(app,client):
    assert client.get('/api/requirements/projection').status_code==400
    assert batch(client,project_id=2).status_code==403
    anonymous=app.test_client(use_cookies=False)
    assert anonymous.get('/api/requirements/projection?project_id=1').status_code==401
    viewer=app.test_client(use_cookies=False)
    response=viewer.get('/api/requirements/projection?project_id=1&limit=500',headers=app.config['VIEWER_HEADERS'])
    assert response.status_code==200
    assert all(row['permissions']['edit'] is False and row['project_id']==1 for row in response.json['data']['items'])
    assert response.json['data']['summary']['total']==366


def test_large_scope_uses_bounded_payloads_and_queries_without_loading_html(app,client):
    with app.app_context():
        db.session.bulk_insert_mappings(Requirement,[dict(id=identifier,req_number=f'ATP{identifier:06}',project_id=1,
            creator_id=1,title=f'Benchmark {identifier}',description='x'*10000,status='draft',priority='medium',revision=1,
            created_at=datetime(2026,1,1),updated_at=datetime(2026,2,1)) for identifier in range(1000,11000)])
        db.session.commit()
        statements=[]
        def capture(conn,cursor,statement,parameters,context,many):statements.append(statement)
        engine=db.engine;event.listen(engine,'before_cursor_execute',capture)
    started=time.perf_counter()
    response=batch(client,keyword='Benchmark',limit=500)
    elapsed=time.perf_counter()-started
    with app.app_context():event.remove(engine,'before_cursor_execute',capture)
    assert response.status_code==200
    data=response.json['data']
    assert len(data['items'])==500 and data['summary']['total']==10000 and not data['complete']
    assert len(response.data)<450000
    assert len(statements)<40
    selected=[statement.partition('FROM')[0].lower() for statement in statements if statement.lstrip().upper().startswith('SELECT')]
    assert all('requirements.description' not in statement for statement in selected)
    loaded=len(data['items']);batches=1
    while not data['complete']:
        response=batch(client,keyword='Benchmark',limit=500,cursor=data['next_cursor'],snapshot=data['snapshot'])
        assert response.status_code==200
        data=response.json['data'];loaded+=len(data['items']);batches+=1
        assert len(response.data)<450000
    assert loaded==10000 and batches==20
    print(f'projection_10000_first_batch_seconds={elapsed:.4f}, all_20_batches_seconds={time.perf_counter()-started:.4f}, first_queries={len(statements)}, last_bytes={len(response.data)}')
