"""Bounded, parameterized database operations shared by workflows and scripts."""
import json
import re


def validate_sql(sql):
    """Only a single parameterized DML/query statement. Never interpolate values."""
    if not isinstance(sql, str) or not sql.strip() or len(sql.encode()) > 100_000:
        raise ValueError('SQL must be a nonempty string within 100000 bytes')
    # Reject comments and multiple statements; quoted semicolons are fine.
    # Deliberately exclude DDL, PRAGMA, CALL, COPY and SELECT INTO / OUTFILE.
    tokens, quote, index = [], None, 0
    sanitized = []
    while index < len(sql):
        char = sql[index]
        if quote:
            if char == quote:
                if index + 1 < len(sql) and sql[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            elif char == '\\':
                raise ValueError('Use named parameters for SQL strings containing backslashes')
            index += 1
            continue
        if char in "'\"`":
            quote = char
            sanitized.append(' ')
        elif sql[index:index + 2] in ('--', '/*') or char == '#':
            raise ValueError('SQL comments are not supported')
        else:
            sanitized.append(char)
        index += 1
    if quote:
        raise ValueError('Unterminated SQL string')
    text = ''.join(sanitized).strip()
    if text.endswith(';'):
        text = text[:-1].rstrip()
    if ';' in text:
        raise ValueError('Only one SQL statement is allowed')
    words = re.findall(r'[A-Za-z_]+', text.upper())
    operation = words[0] if words else ''
    if operation not in {'SELECT', 'INSERT', 'UPDATE', 'DELETE'}:
        raise ValueError('Only SELECT, INSERT, UPDATE and DELETE are supported')
    if operation == 'SELECT' and any(word in {'INTO', 'OUTFILE', 'DUMPFILE', 'FOR', 'LOCK'} for word in words):
        raise ValueError('SELECT must not write data or acquire an explicit lock')
    if '{{' in sql or '}}' in sql:
        raise ValueError('Use named SQL parameters (:name) and params instead of SQL interpolation')
    return operation


def execute_database(connection_config, sql, params, max_bytes):
    """A spawned, killable transaction; no live engine or connection crosses IPC."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    engine = None
    try:
        operation = validate_sql(sql)
        read_only = connection_config.get('read_only', True)
        if read_only and operation != 'SELECT': raise ValueError('Database connection is read-only')
        url = make_url(connection_config['url'])
        backend = url.get_backend_name()
        if backend not in {'sqlite', 'mysql', 'postgresql'}:
            raise ValueError('Database dialect must be sqlite, mysql or postgresql')
        connect_args = {'timeout': 5} if backend == 'sqlite' else {'connect_timeout': 5}
        if backend == 'mysql': connect_args.update(read_timeout=10, write_timeout=10)
        engine = create_engine(url, connect_args=connect_args, pool_pre_ping=False)
        with engine.connect() as connection:
            if backend == 'sqlite' and read_only:
                connection.exec_driver_sql('PRAGMA query_only = ON')
                connection.commit()
            if backend == 'mysql' and read_only:
                connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                connection.commit()
            with connection.begin():
                if backend == 'postgresql':
                    connection.exec_driver_sql("SET LOCAL statement_timeout = '10000ms'")
                    if read_only: connection.exec_driver_sql('SET TRANSACTION READ ONLY')
                result = connection.execute(text(sql), params)
                output = {'rows': [], 'row_count': 0, 'affected_rows': result.rowcount if not result.returns_rows else 0}
                if result.returns_rows:
                    values = result.mappings().fetchmany(501)
                    if len(values) > 500: raise ValueError('Database result exceeds 500 rows; add a SQL LIMIT')
                    output['rows'] = [dict(value) for value in values]
                    output['row_count'] = len(values)
                encoded = json.dumps(output, ensure_ascii=False, default=str, allow_nan=False)
                if len(encoded.encode()) > max_bytes: raise ValueError('Database result exceeds evidence size limit')
                return json.loads(encoded)
    except Exception as exc:
        # Driver errors can include connection strings, SQL parameters and credentials.
        # Return the error category only; secrets stay in the execution policy.
        raise RuntimeError('Database operation failed (' + type(exc).__name__ + '); check SQL, connection and result limits') from None
    finally:
        if engine is not None: engine.dispose()


