"""Manifiesto completo Swarm. JSON es un subconjunto valido de YAML.

Solo configura rutas a secretos externos; no recibe valores de credenciales.
"""
import copy
import json

IMAGES = {
    'audit': 'cna-audit-svc:1.1.0-f52dbd6-65e9ef98f880',
    'bridge': 'cna-event-bridge-svc:1.1.0-f52dbd6-65e9ef98f880',
    'search': 'cna-search-svc:1.1.0-f52dbd6-65e9ef98f880',
    'export': 'cna-export-svc:1.0.0-a151dc4-e9c7ee889430',
    'export_worker': 'cna-export-svc:1.0.0-a151dc4-e9c7ee889430',
    'media': 'cna-media-svc:1.0.0-a151dc4-fc03bcebeae1',
    'postgres': 'postgres:17.6-alpine', 'nats': 'nats:2.11.8-alpine',
    'export_redis': 'redis:7.4.6-alpine', 'minio': 'cna-minio:2025.09.07',
}


def manifest():
    services = {}
    secrets = set()

    def service(name, memory, cpu='0.50', **fields):
        item = {'image': IMAGES[name], 'networks': ['backend'],
                'deploy': {'replicas': 1, 'placement': {'constraints': ['node.hostname == cna-node1']},
                           'restart_policy': {'condition': 'any', 'delay': '5s'},
                           'update_config': {'parallelism': 1, 'order': 'stop-first'},
                           'resources': {'limits': {'cpus': cpu, 'memory': str(memory)+'M'}}}}
        item.update(fields)
        for secret in item.get('secrets', []):
            secrets.add(secret if isinstance(secret, str) else secret['source'])
        services[name] = item
        return item

    def tmpfs(size=8388608):
        return {'type': 'tmpfs', 'target': '/tmp', 'tmpfs': {'size': size}}

    def config(source, target, mode=292):  # 0444
        return {'source': source, 'target': target, 'mode': mode}

    def health(test, start='20s'):
        return {'test': test, 'interval': '10s', 'timeout': '4s', 'start_period': start, 'retries': 3}

    def port(public, target=8000):
        return {'published': public, 'target': target, 'protocol': 'tcp', 'mode': 'host'}

    nats_env = {'NATS_URL': 'nats://nats:4222', 'NATS_TOKEN_FILE': '/run/secrets/nats_token'}
    ca = config('bookstack_ca', '/run/configs/bookstack-ca.crt')
    book_env = {'BOOKSTACK_URL': 'https://bookstack.local',
                'BOOKSTACK_CA_FILE': '/run/configs/bookstack-ca.crt'}
    app = {'user': '10001:10001', 'read_only': True, 'volumes': [tmpfs()]}

    service('postgres', 256, environment={
        'POSTGRES_PASSWORD_FILE': '/run/secrets/pg_admin_password',
        'POSTGRES_INITDB_ARGS': '--auth-host=scram-sha-256'},
        secrets=['pg_admin_password', 'audit_db_password'],
        configs=[config('postgres_init', '/docker-entrypoint-initdb.d/10-audit.sh', 365)],
        volumes=['postgres_data:/var/lib/postgresql/data'],
        command=['postgres', '-c', 'shared_buffers=32MB', '-c', 'max_connections=30'],
        healthcheck=health(['CMD-SHELL', 'pg_isready -U postgres -d audit_db'], '30s'))
    service('nats', 128, '0.25', user='10001:10001', read_only=True,
        entrypoint=['/bin/sh'], command=['/etc/nats/start.sh'], secrets=['nats_token'],
        configs=[config('nats_config', '/etc/nats/nats.conf'), config('nats_start', '/etc/nats/start.sh', 365)],
        volumes=['nats_data:/data'],
        healthcheck=health(['CMD', '/bin/busybox', 'wget', '-q', '-O', '/dev/null',
                           'http://127.0.0.1:8222/healthz']))
    service('export_redis', 128, '0.25', user='redis', read_only=True,
        entrypoint=['/bin/sh', '/etc/cna/redis-start.sh'], secrets=['export_redis_password'],
        configs=[config('redis_start', '/etc/cna/redis-start.sh', 365)],
        volumes=['export_redis_data:/data', tmpfs()],
        healthcheck=health(['CMD-SHELL', 'REDISCLI_AUTH=$$(cat /run/secrets/export_redis_password) redis-cli ping | grep -qx PONG']))
    service('minio', 256, user='10001:10001', read_only=True,
        command=['--certs-dir', '/tmp/certs', 'server', '/data', '--console-address', ':9001'],
        environment={'MINIO_ROOT_USER_FILE': '/run/secrets/minio_root_user',
                     'MINIO_ROOT_PASSWORD_FILE': '/run/secrets/minio_root_password',
                     'GOMEMLIMIT': '180MiB', 'GOMAXPROCS': '2'},
        secrets=['minio_root_user', 'minio_root_password'],
        volumes=['minio_data:/data', tmpfs(16777216)],
        ports=[port(9000, 9000), port(9001, 9001)],
        healthcheck=health(['CMD', 'curl', '-fsS', 'http://127.0.0.1:9000/minio/health/live'], '30s'))

    for name, memory, cpu, database, role, password, api_key, ports in [
        ('audit', 192, '0.50', 'audit_db', 'audit_owner', 'audit_db_password', 'audit_api_key', [port(8082)]),
        ('bridge', 128, '0.25', 'bridge_db', 'bridge_owner', 'bridge_db_password', 'bridge_webhook_token', [port(8085)]),
        ('search', 192, '0.50', 'search_db', 'search_owner', 'search_db_password', 'search_api_key', [port(8081)]),
    ]:
        env = dict(nats_env, PGHOST='postgres', PGDATABASE=database, PGUSER=role,
                   PGPASSWORD_FILE='/run/secrets/'+password,
                   SERVICE_API_KEY_FILE='/run/secrets/'+('webhook_token' if name=='bridge' else api_key),
                   MAX_EVENT_ATTEMPTS='5',
                   OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='http://192.168.145.129:9088/v1/traces')
        mounted = ['nats_token', password, api_key]
        configs = []
        extra = {}
        if name == 'bridge':
            mounted[-1] = {'source': api_key, 'target': 'webhook_token'}
            env['WEBHOOK_TOKEN_FILE'] = '/run/secrets/webhook_token'
            mounted.append('bridge_events_api_key')
            env['SERVICE_API_KEY_FILE'] = '/run/secrets/bridge_events_api_key'
        if name in ('bridge', 'search'):
            mounted.append('bookstack_api_token')
            env.update(book_env, BOOKSTACK_TOKEN_FILE='/run/secrets/bookstack_api_token',
                       BOOKSTACK_PAGE_SIZE='100', RECONCILE_SECONDS='60')
            configs.append(ca)
            extra['extra_hosts'] = ['bookstack.local:192.168.145.129']
        if name == 'bridge':
            env['CAPTURE_SEARCH_CHANGES'] = '1'
        if name == 'search':
            mounted.append('bridge_events_api_key')
            env.update(EVENT_HISTORY_URL='http://bridge:8000',
                       EVENT_HISTORY_KEY_FILE='/run/secrets/bridge_events_api_key')
        service(name, memory, cpu, **copy.deepcopy(app), environment=env,
                secrets=mounted, configs=configs, ports=ports, **extra)

    for name, role, memory, token in [
        ('export', 'api', 128, 'bookstack_api_token'),
        ('export_worker', 'worker', 192, 'bookstack_export_token')]:
        env = dict(nats_env, **book_env, EXPORT_ROLE=role,
                   SERVICE_API_KEY_FILE='/run/secrets/export_api_key', REDIS_HOST='export_redis',
                   REDIS_PASSWORD_FILE='/run/secrets/export_redis_password',
                   BOOKSTACK_TOKEN_FILE='/run/secrets/bookstack_token', S3_ENDPOINT='http://minio:9000',
                   S3_PUBLIC_URL='https://api.bookstack.local', S3_BUCKET='exports',
                   S3_ACCESS_KEY_FILE='/run/secrets/export_s3_access_key',
                   S3_SECRET_KEY_FILE='/run/secrets/export_s3_secret_key', EXPORT_URL_TTL='60')
        service(name, memory, **copy.deepcopy(app), environment=env,
            extra_hosts=['bookstack.local:192.168.145.129'], configs=[ca],
            secrets=['export_api_key', 'export_redis_password', 'export_s3_access_key',
                     'export_s3_secret_key', 'nats_token', {'source': token, 'target': 'bookstack_token'}],
            **({'ports': [port(8083)]} if role=='api' else {}))
    media = copy.deepcopy(app)
    media['volumes'] = [tmpfs(33554432)]
    service('media', 320, **media, configs=[ca], extra_hosts=['bookstack.local:192.168.145.129'],
        ports=[port(8084)], secrets=['media_api_key', 'media_s3_access_key', 'media_s3_secret_key',
                                  'nats_token', {'source': 'bookstack_api_token', 'target': 'bookstack_token'}],
        environment=dict(nats_env, **book_env, SERVICE_API_KEY_FILE='/run/secrets/media_api_key',
            S3_ENDPOINT='http://minio:9000', S3_BUCKET='media',
            S3_ACCESS_KEY_FILE='/run/secrets/media_s3_access_key',
            S3_SECRET_KEY_FILE='/run/secrets/media_s3_secret_key',
            BOOKSTACK_TOKEN_FILE='/run/secrets/bookstack_token'))
    configs = {name: {'external': True, 'name': '${'+name.upper()+'_CONFIG}'}
               for name in ['postgres_init', 'nats_config', 'nats_start', 'redis_start']}
    configs['bookstack_ca'] = {'external': True, 'name': 'cna_bookstack_ca_v1'}
    return {'version': '3.8', 'services': services,
            'networks': {'backend': {'external': True, 'name': 'cna_backend'}},
            'volumes': {name: {'external': True, 'name': 'cna_'+name}
                        for name in ['postgres_data', 'nats_data', 'export_redis_data', 'minio_data']},
            'secrets': {name: {'external': True, 'name': 'cna_'+name} for name in sorted(secrets)},
            'configs': configs}


if __name__ == '__main__':
    print(json.dumps(manifest(), indent=2))
