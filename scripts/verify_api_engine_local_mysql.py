"""Run acceptance in a new local MySQL instance using only a private Unix socket.

Requires an already installed mysqld binary. No configuration, existing database,
service, TCP listener or credentials are used. Own temporary data is removed.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode

import pymysql


def main():
    binary = shutil.which('mysqld')
    if not binary:
        raise SystemExit('mysqld must already be installed')
    print(subprocess.check_output([binary, '--no-defaults', '--version'], text=True).strip(), flush=True)
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='atp-mysql-', dir='/tmp') as temporary:
        folder = Path(temporary)
        data, socket = folder / 'data', folder / 'mysql.sock'
        data.mkdir()
        initialized = subprocess.run([binary, '--no-defaults', '--initialize-insecure',
            f'--datadir={data}', '--skip-log-bin'], capture_output=True, text=True, timeout=60)
        if initialized.returncode:
            raise RuntimeError(initialized.stderr)
        with (folder / 'server.log').open('w+') as log:
            server = subprocess.Popen([binary, '--no-defaults', f'--datadir={data}',
                f'--socket={socket}', f'--pid-file={folder / "server.pid"}',
                '--skip-networking', '--mysqlx=OFF', '--skip-log-bin',
                '--innodb-buffer-pool-size=64M'], stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 30
                while True:
                    try:
                        connection = pymysql.connect(unix_socket=str(socket), user='root', connect_timeout=1)
                        connection.close()
                        break
                    except pymysql.MySQLError:
                        if server.poll() is not None or time.monotonic() >= deadline:
                            log.seek(0)
                            raise RuntimeError(log.read())
                        time.sleep(0.1)
                environment = dict(os.environ)
                environment['API_ENGINE_MYSQL_TEST_URL'] = 'mysql+pymysql://root@localhost/?' + urlencode({'unix_socket': str(socket)})
                environment['API_ENGINE_ALLOW_TEMP_DATABASE'] = '1'
                result = subprocess.run([sys.executable, 'scripts/verify_api_engine_mysql.py'],
                    cwd=root, env=environment, timeout=600)
                return result.returncode
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()


if __name__ == '__main__':
    raise SystemExit(main())
