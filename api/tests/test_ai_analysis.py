import pytest
from fastapi.testclient import TestClient

from api import ai_analysis as ai
from api.main import create_app
from api.models import Task, NoteContext, Comment


@pytest.fixture
def client(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail('unexpected network request')

    monkeypatch.setattr(ai.requests, 'post', no_network)
    app = create_app('sqlite:///' + str(tmp_path / 'test.db'), tmp_path)
    app.state.ai_key = 'test-only'
    with TestClient(app) as c:
        yield c
    app.state.engine.dispose()


def seed(client, count):
    with client.app.state.session_factory() as session:
        session.add(Task(id='a', source_type='scrape', source_name='sample', status='completed',
                         created_at='1', updated_at='1'))
        session.flush()
        session.add(NoteContext(task_id='a', snapshot={'title': '产品', 'body': '说明', 'tags': ['主题']}))
        for _ in range(count):
            session.add(Comment(task_id='a', content='回复 昵称：如何使用 12345678901',
                                username='昵称', sentiment='positive'))
        session.commit()


URL = '/api/v1/tasks/a/ai'


def advance(client, state):
    return client.post(URL + '/next', json={k: state[k] for k in ('step', 'fingerprint')})


def row(i):
    return dict(id=i, label='中性', risk='无', topic='用法', reason='咨询', action='答疑', reply='')


@pytest.mark.parametrize('n', [0, 1, 10, 11, 45, 50, 51])
def test_flow(n, client, monkeypatch):
    seed(client, n)
    calls = []

    def generate(key, prompt, data):
        assert '昵称' not in str(data) and '12345678901' not in str(data)
        if prompt == ai.SUMMARY:
            calls.append('summary')
            assert len(data['rows']) == n
            return dict(overview='概况', priority='建议', evidence=[1])
        calls.append(len(data['comments']))
        return dict(rows=[row(c['id']) for c in reversed(data['comments'])])

    monkeypatch.setattr(ai, 'generate', generate)
    status = client.get(URL)
    if not 1 <= n <= 50:
        assert status.status_code == 409
        return
    state = status.json()
    for _ in range((n + 9) // 10 + 1):
        state = advance(client, state).json()
    assert state['summary'] and [r['id'] for r in state['rows']] == list(range(1, n + 1))
    assert advance(client, state).json() == state
    assert calls == [min(n-i, 10) for i in range(0, n, 10)] + ['summary']


def test_retry(client, monkeypatch):
    seed(client, 12)
    first = client.get(URL).json()
    client.app.state.ai_key = ''
    assert advance(client, first).status_code == 503
    client.app.state.ai_key = 'test-only'
    outputs = iter([dict(rows=[row(i) for i in range(1, 11)]),
                    dict(rows=[row(11)]), dict(rows=[row(11), row(11)]),
                    dict(rows=[row(11), dict(row(12), risk='高')]),
                    dict(rows=[row(11), row(12)]),
                    dict(overview='概况', priority='建议', evidence=[13]),
                    dict(overview='概况', priority='建议', evidence=[12])])
    monkeypatch.setattr(ai, 'generate', lambda *args: next(outputs))
    second = advance(client, first).json()
    assert advance(client, first).status_code == 409
    for _ in range(3):
        assert advance(client, second).status_code == 502
        assert client.get(URL).json() == second
    last = advance(client, second).json()
    assert advance(client, last).status_code == 502
    assert client.get(URL).json() == last
    assert advance(client, last).json()['summary']['evidence'] == [12]


def test_connection_check(monkeypatch):
    from unittest.mock import Mock

    response = Mock(status_code=401)
    response.json.return_value = {'error': {'code': '1005', 'message': 'private'}}
    post = Mock(return_value=response)
    monkeypatch.setattr(ai.requests, 'post', post)
    with pytest.raises(ai.ServiceError) as error:
        ai.check_connection('test-only')
    assert '401 / 1005' in error.value.message and 'private' not in error.value.message
    assert post.call_args.kwargs['json']['messages'] == [{'role': 'user', 'content': '只回复 OK'}]
    response.status_code = 429
    response.json.return_value = {'error': {'code': 1305}}
    with pytest.raises(ai.ServiceError) as busy:
        ai.check_connection('test-only')
    assert '429 / 1305' in busy.value.message and '访问量过大' in busy.value.message
    response.status_code = 200
    response.json.return_value = {'choices': [{'message': {'content': 'OK'}}]}
    ai.check_connection('test-only')
