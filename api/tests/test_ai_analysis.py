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

    def generate(key, prompt, data, model):
        assert '昵称' not in str(data) and '12345678901' not in str(data)
        assert prompt == ai.REPORT_PROMPT
        calls.append(len(data['comments']))
        return dict(rows=[row(c['id']) for c in reversed(data['comments'])],
                    summary=dict(overview='概况', priority='建议', evidence=[n]))

    monkeypatch.setattr(ai, 'generate', generate)
    status = client.get(URL)
    if not 1 <= n <= 50:
        assert status.status_code == 409
        return
    state = advance(client, status.json()).json()
    assert state['summary'] and [r['id'] for r in state['rows']] == list(range(1, n + 1))
    assert advance(client, state).json() == state
    assert calls == [n]


def test_legacy_results_survive_errors(client, monkeypatch):
    seed(client, 50)
    first = client.get(URL).json()
    client.app.state.ai_key = ''
    assert advance(client, first).status_code == 503
    client.app.state.ai_key = 'test-only'
    with client.app.state.session_factory() as session:
        session.add(ai.ModelAnalysis(task_id='a', fingerprint=first['fingerprint'],
                                     rows=[row(i) for i in range(1, 21)]))
        session.commit()
    old = client.get(URL).json()
    assert len(old['rows']) == 20
    assert advance(client, first).status_code == 409
    rows = [dict(row(i), topic='新结果') for i in range(1, 51)]
    summary = dict(overview='概况', priority='建议', evidence=[50])
    outputs = iter([dict(rows=rows), dict(rows=rows[:-1], summary=summary),
                    dict(rows=rows[:-1]+[row(1)], summary=summary),
                    dict(rows=rows[:-1]+[dict(row(50), risk='高')], summary=summary),
                    dict(rows=rows, summary=dict(summary, evidence=[51])),
                    dict(rows=rows, summary=summary)])

    def generate(key, prompt, data, model):
        assert len(data['comments']) == 50
        return next(outputs)

    monkeypatch.setattr(ai, 'generate', generate)
    for _ in range(5):
        assert advance(client, old).status_code == 502
        assert client.get(URL).json() == old
    result = advance(client, old).json()
    assert result['summary'] == summary and len(result['rows']) == 50
    assert result['rows'][0]['topic'] == '新结果'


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


def test_qwen_isolated(client, monkeypatch):
    import json
    from unittest.mock import Mock

    seed(client, 1)
    client.app.state.ai_model = ai.QWEN
    state = client.get(URL).json()
    assert state['model'] == ai.QWEN
    assert advance(client, state).status_code == 409
    response = Mock(status_code=200)
    post = Mock(return_value=response)
    monkeypatch.setattr(ai.requests, 'post', post)
    response.json.return_value = {'choices': [{'message': {'content': 'OK'}}]}
    ai.check_connection('test-only', ai.QWEN)
    assert post.call_args.args[0].startswith('https://dashscope.aliyuncs.com/')
    assert len(post.call_args.kwargs['json']['messages']) == 1
    report = dict(rows=[row(1)], summary=dict(overview='概况', priority='建议', evidence=[1]))
    response.json.return_value = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(report)}}]}
    result = client.post(URL + '/next', json=dict(model=ai.QWEN, step=0, fingerprint=state['fingerprint']))
    assert result.json()['summary'] == report['summary']
    assert post.call_count == 2
    assert post.call_args.kwargs['json']['enable_thinking'] is False
    assert post.call_args.kwargs['json']['model'] == ai.QWEN
    assert post.call_args.args[0].startswith('https://dashscope.aliyuncs.com/')
    client.app.state.ai_model = ai.MODEL
    assert client.get(URL).json()['rows'] == []


@pytest.mark.parametrize('error, expected', [
    ({'error': {'code': 'access_denied', 'message': 'Access denied by API-Key restrictions. private'}}, '密钥限制'),
    ({'code': 'Workspace.AccessDenied'}, '业务空间'),
    ({'error': {'code': 'Arrearage'}}, '账户状态'),
    ({'error': {'code': 'AllocationQuota.FreeTierOnly'}}, '免费额度'),
    ({'error': {'code': 'private', 'message': 'private'}}, '未识别'),
])
def test_bailian_errors(monkeypatch, error, expected):
    from unittest.mock import Mock
    response = Mock(status_code=403)
    response.json.return_value = error
    monkeypatch.setattr(ai.requests, 'post', Mock(return_value=response))
    with pytest.raises(ai.ServiceError) as exc:
        ai.check_connection('test-only', ai.QWEN)
    assert expected in exc.value.message and 'private' not in exc.value.message


def test_model_labels_across_views(client, monkeypatch):
    from api.service import distribution
    assert distribution({1: 'irrelevant'})['negativeRatio'] is None
    data = '用户名,评论内容,发布时间,点赞数' + chr(10)
    data += chr(10).join(f'测试,好看{i},今天,{i}' for i in range(4))
    task = client.post('/api/v1/tasks/import', files={'file': ('sample.csv', data.encode(), 'text/csv')}).json()
    url = '/api/v1/tasks/' + task['id']
    original = client.get(url + '/ai').json()
    assert '待分析' in client.get(url + '/export.csv').content.decode('utf-8-sig')
    labels = ['正面', '负面', '中性', '无关']
    rows = [dict(row(i), label=label, risk='低' if label == '负面' else '无')
            for i, label in enumerate(labels, 1)]
    def generate(*args):
        return dict(rows=rows, summary=dict(overview='样本 <&>', priority='回复', evidence=[2]))
    monkeypatch.setattr(ai, 'generate', generate)
    response = client.post(url + '/ai/next', json=dict(step=0, fingerprint=original['fingerprint']))
    assert response.status_code == 200
    assert 'rule' not in response.json()['rows'][0]
    report = client.get(url + '/analysis').json()
    assert report['sentiment']['negativeRatio'] == pytest.approx(1/3)
    assert report['sentiment']['irrelevantCount'] == 1
    assert report['hotComments'][0]['sentiment'] == 'irrelevant'
    assert client.get(url + '/comments?sentiment=irrelevant').json()['items'][0]['content'] == '好看3'
    assert client.get(url + '/comments?sentiment=negative').json()['items'][0]['content'] == '好看1'
    csv = client.get(url + '/export.csv').content.decode('utf-8-sig')
    assert [line.split(',')[-1] for line in csv.splitlines()[1:]] == labels
    assert client.get(url + '/report.pdf').content.startswith(b'%PDF')
