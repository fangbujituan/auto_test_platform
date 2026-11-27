"""Explicit real-MySQL acceptance; invoked only by verify_api_engine_mysql.py.

The filename intentionally avoids normal test_ discovery. A missing temporary
schema fails this explicit check; it is never reported as a passing fake test.
"""
from __future__ import annotations

from functools import partial
import os
import re
import secrets
from types import SimpleNamespace
from uuid import uuid4

import pymysql
import pytest
from sqlalchemy.engine import make_url

from app.engine.api_engine.extensions.poll import MySQLReadOnlyObserver
from app.engine.api_engine.runtime import RunControl


@pytest.fixture
def mysql_observation():
    uri = os.environ.get('API_ENGINE_TEST_DATABASE_URI')
    if not uri:
        pytest.fail('Explicit MySQL acceptance requires API_ENGINE_TEST_DATABASE_URI')
    url = make_url(uri)
    database = url.database or ''
    if not re.fullmatch(r'atp_engine_test_[A-Za-z0-9_]+', database):
        pytest.fail('Observer acceptance requires a dedicated atp_engine_test_* schema')
    config = {'host': url.host or 'localhost', 'port': url.port or 3306,
              'user': url.username or 'root', 'password': url.password or '',
              'database': database, 'charset': 'utf8mb4', 'autocommit': True,
              'connect_timeout': 5, 'read_timeout': 5, 'write_timeout': 5}
    if url.query.get('unix_socket'):
        config['unix_socket'] = url.query['unix_socket']
    admin = pymysql.connect(**config)
    table, user, password = 'observer_' + uuid4().hex[:12], 'atp_ro_' + uuid4().hex[:12], secrets.token_hex(20)
    created_user = False
    try:
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE TABLE `{table}` (id INT PRIMARY KEY, lookup_value VARCHAR(255) NULL, state VARCHAR(20))')
            cursor.executemany(f'INSERT INTO `{table}` VALUES (%s,%s,%s)',
                               [(1, None, 'null'), (2, "x' OR 1=1 --", 'literal'), (3, 'other', 'ready')])
            cursor.execute("CREATE USER %s@'localhost' IDENTIFIED BY %s", (user, password))
            created_user = True
            cursor.execute(f"GRANT SELECT ON `{database}`.`{table}` TO %s@'localhost'", (user,))
        yield {'config': config, 'readonly_config': {**config, 'user': user, 'password': password},
               'table': table, 'admin': admin}
    finally:
        admin.rollback()
        with admin.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS `{table}`')
            if created_user:
                cursor.execute("DROP USER %s@'localhost'", (user,))
        admin.close()


def observer_for(fixture, connect, *, all_rows=False, max_rows=100):
    table = fixture['table']
    return MySQLReadOnlyObserver(connect, templates={'by_value': {'table': table,
        'columns': ['id', 'lookup_value', 'state'], 'where': [] if all_rows else ['lookup_value'], 'order_by': ['id']}},
        query='by_value', parameters={} if all_rows else {'lookup_value': {'variable': 'needle'}},
        allowed_tables=[table], allowed_columns={table: ['id', 'lookup_value', 'state']}, max_rows=max_rows)


@pytest.mark.parametrize('needle,expected_id', [(None, 1), ("x' OR 1=1 --", 2)])
def test_real_driver_parameterized_null_and_injection_literal_and_close(mysql_observation, needle, expected_id):
    connections = []
    def connect():
        connection = pymysql.connect(**mysql_observation['readonly_config'])
        connections.append(connection)
        return connection
    result = observer_for(mysql_observation, connect).observe(SimpleNamespace(variables={'needle': needle}))
    assert result['row_count'] == 1 and result['rows'][0]['id'] == expected_id
    assert len(connections) == 1 and not connections[0].open


def test_real_readonly_account_cannot_write(mysql_observation):
    connection = pymysql.connect(**mysql_observation['readonly_config'])
    try:
        with connection.cursor() as cursor:
            with pytest.raises(pymysql.err.OperationalError) as rejected:
                cursor.execute(f"INSERT INTO `{mysql_observation['table']}` VALUES (20, 'write', 'forbidden')")
        assert rejected.value.args[0] == 1142
    finally:
        connection.close()


def test_real_server_readonly_transaction_denies_write_even_for_admin(mysql_observation):
    connection = pymysql.connect(**mysql_observation['config'])
    table = mysql_observation['table']
    class ReadonlyCursor:
        def __init__(self): self.cursor = connection.cursor()
        def execute(self, sql, params=None):
            if sql.startswith('SELECT '):
                with pytest.raises(pymysql.err.OperationalError) as rejected:
                    self.cursor.execute(f"INSERT INTO `{table}` VALUES (21, 'write', 'forbidden')")
                assert rejected.value.args[0] == 1792
            return self.cursor.execute(sql, params)
        def fetchmany(self, size): return self.cursor.fetchmany(size)
        def close(self): self.cursor.close()
    class Connection:
        def cursor(self): return ReadonlyCursor()
        def rollback(self): connection.rollback()
        def close(self): connection.close()
    result = observer_for(mysql_observation, Connection).observe(SimpleNamespace(variables={'needle': None}))
    assert result['row_count'] == 1 and not connection.open


def test_real_observation_is_spawn_picklable_and_bounded(mysql_observation):
    observer = observer_for(mysql_observation, partial(pymysql.connect, **mysql_observation['readonly_config']))
    result = RunControl(timeout=10).call(observer.observe, SimpleNamespace(variables={'needle': None}))
    assert result['rows'][0]['id'] == 1


def test_real_row_limit_closes_connection_and_whitelist_blocks_before_connect(mysql_observation):
    connection = pymysql.connect(**mysql_observation['readonly_config'])
    with pytest.raises(ValueError, match='row limit'):
        observer_for(mysql_observation, lambda: connection, all_rows=True, max_rows=1).observe(SimpleNamespace(variables={}))
    assert not connection.open
    called = []
    with pytest.raises(ValueError, match='allowlisted'):
        MySQLReadOnlyObserver(lambda: called.append(True), templates={'no': {'table': 'unapproved', 'columns': ['id']}},
            query='no', allowed_tables=[mysql_observation['table']], allowed_columns={mysql_observation['table']: ['id']})
    assert called == []
