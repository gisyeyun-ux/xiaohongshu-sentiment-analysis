import csv
import io
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pandas as pd
from sqlalchemy import func, or_, select

from sample_limits import MAX_NOTE_COMMENTS
from api.sample_charts import cloud, timeline
from api.models import NoteContext, AnalysisResult, Artifact, Comment, Task, TaskEvent
from report_generator import ReportGenerator
from safety import safe_csv_cell, validate_xhs_note_url
from sentiment_analyzer import SentimentAnalyzer


MAX_UPLOAD_SIZE = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
MAX_CSV_COLUMNS = 20
MAX_TEXT_LENGTH = 10000
MAX_ACTIVE_SCRAPE_TASKS = 20
SCRAPE_TASK_THROTTLE_SECONDS = 2
ALLOWED_CONTENT_TYPES = {'text/csv', 'application/csv', 'application/vnd.ms-excel', 'text/plain', 'application/octet-stream'}
LABELS = {'positive': '正面', 'negative': '负面', 'neutral': '中性', 'irrelevant': '无关', 'pending': '待分析'}
CODES = {v: k for k, v in LABELS.items()}
RUNNING_STATUSES = {'pending', 'waiting_login', 'scraping', 'analyzing', 'reporting'}


class ServiceError(Exception):
    def __init__(self, status_code, code, message, details=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def task_to_dict(task):
    return {
        'id': task.id,
        'sourceType': task.source_type,
        'sourceName': task.source_name,
        'status': task.status,
        'progress': task.progress,
        'commentCount': task.actual_comment_count,
        'errorMessage': task.error_message,
        'createdAt': task.created_at,
        'updatedAt': task.updated_at,
    }


def task_detail_dict(task):
    result = task_to_dict(task)
    result['sourceUrl'] = task.source_url
    result['requestedCommentCount'] = task.requested_comment_count
    return result


def comment_to_dict(comment, labels):
    return {
        'id': comment.id,
        'username': comment.username,
        'content': comment.content,
        'publishedAtText': comment.published_at_text,
        'likeCount': comment.like_count,
        'sentiment': labels.get(comment.id, 'pending'),
    }


def model_results(session, task_id, comments, model):
    """Read the same validated snapshot as /ai. Never trigger a provider call on read."""
    from api.ai_analysis import analyze

    if not model or not 1 <= len(comments) <= MAX_NOTE_COMMENTS:
        return {}, None
    try:
        state = analyze(session, task_id, '', model=model)
    except ServiceError as error:
        if error.code == 'AI_INPUT':
            return {}, None
        raise
    rows = state['rows']
    if not state['summary'] or [r['id'] for r in rows] != list(range(1, len(comments) + 1)):
        return {}, None
    labels = {c.id: CODES[r['label']] for c, r in zip(comments, rows)}
    return labels, state


def distribution(labels):
    if not labels:
        return None
    values = list(labels.values())
    counts = {key: values.count(key) for key in LABELS if key != 'pending'}
    relevant = len(values) - counts['irrelevant']
    result = {key + 'Count': n for key, n in counts.items()}
    result['relevantCount'] = relevant
    for key in ('positive', 'neutral', 'negative'):
        result[key + 'Ratio'] = counts[key] / relevant if relevant else None
    return result


def api_analysis(result, comments, labels, timestamp):
    periods, unit, unknown = timeline(comments, timestamp)
    stats = result['基础统计']
    comment_items = [comment_to_dict(comment, labels) for comment in comments]
    hot_comments = sorted(comment_items, key=lambda item: (-item['likeCount'], item['id']))[:10]
    return {
        'statistics': {
            'commentCount': stats['总评论数'],
            'userCount': stats['用户数'],
            'totalLikes': stats['总点赞数'],
            'averageLikes': stats['平均点赞数'],
            'maxLikes': stats['最高点赞数'],
            'averageCommentLength': stats['平均评论长度'],
            'maxCommentLength': stats['最长评论长度'],
            'minCommentLength': stats['最短评论长度'],
        },
        'sentiment': distribution(labels),
        'keywords': [{'word': item['关键词'], 'weight': item['权重']} for item in result['关键词']],
        'hotComments': hot_comments,
        'activeUsers': [{'username': item['用户名'], 'commentCount': item['评论数']} for item in result['活跃用户']],
        'wordCloud': cloud(comments),
        'timeDistribution': periods, 'timeUnit': unit, 'unknownTimeCount': unknown,
    }


def parse_csv(content):
    if len(content) > MAX_UPLOAD_SIZE:
        raise ServiceError(413, 'FILE_TOO_LARGE', 'CSV 文件不能超过 10 MB')
    if not content:
        raise ServiceError(400, 'EMPTY_FILE', '上传文件为空')
    try:
        dataframe = pd.read_csv(io.BytesIO(content), encoding='utf-8-sig', nrows=MAX_IMPORT_ROWS + 1)
    except UnicodeDecodeError as exc:
        raise ServiceError(400, 'INVALID_ENCODING', 'CSV 必须使用 UTF-8 或 UTF-8 BOM 编码') from exc
    except Exception as exc:
        raise ServiceError(400, 'INVALID_CSV', 'CSV 文件无法解析') from exc
    if len(dataframe) > MAX_IMPORT_ROWS:
        raise ServiceError(400, 'TOO_MANY_ROWS', f'CSV 最多包含 {MAX_IMPORT_ROWS} 条数据')
    if len(dataframe.columns) > MAX_CSV_COLUMNS:
        raise ServiceError(400, 'TOO_MANY_COLUMNS', f'CSV 最多包含 {MAX_CSV_COLUMNS} 列')
    text_columns = [column for column in dataframe.columns if pd.api.types.is_object_dtype(dataframe[column].dtype) or pd.api.types.is_string_dtype(dataframe[column].dtype)]
    for column in text_columns:
        if dataframe[column].fillna('').astype(str).str.len().gt(MAX_TEXT_LENGTH).any():
            raise ServiceError(400, 'FIELD_TOO_LONG', f'CSV 单元格不能超过 {MAX_TEXT_LENGTH} 个字符')
    analyzer = SentimentAnalyzer(dataframe=dataframe)
    result = analyzer.run_full_analysis(include_sentiment=False)
    if result is None:
        raise ServiceError(400, 'INVALID_CSV', analyzer.last_error or 'CSV 数据无效')
    return analyzer, result


def import_task(session, storage_root, filename, content_type, content):
    safe_name = Path(filename or '').name
    if not safe_name.lower().endswith('.csv'):
        raise ServiceError(400, 'INVALID_FILE_TYPE', '仅支持 .csv 文件')
    if content_type and content_type.lower().split(';', 1)[0] not in ALLOWED_CONTENT_TYPES:
        raise ServiceError(400, 'INVALID_MIME_TYPE', '文件 MIME 类型不是 CSV')
    analyzer, result = parse_csv(content)
    task_id = uuid4().hex
    task_dir = Path(storage_root) / 'tasks' / task_id
    task_dir.mkdir(parents=True, exist_ok=False)
    source_path = task_dir / 'source.csv'
    try:
        safe_dataframe = analyzer.df.map(safe_csv_cell)
        safe_dataframe.to_csv(source_path, index=False, encoding='utf-8-sig', quoting=csv.QUOTE_MINIMAL)
        now = utc_now()
        task = Task(
            id=task_id,
            source_type='csv_import',
            source_name=safe_name,
            status='completed',
            progress=100,
            actual_comment_count=len(analyzer.df),
            created_at=now,
            updated_at=now,
        )
        session.add(task)
        session.flush()
        for index, row in analyzer.df.iterrows():
            session.add(Comment(
                task_id=task_id,
                username=row['用户名'] or '匿名用户',
                content=row['评论内容'],
                published_at_text=row['发布时间'],
                like_count=analyzer._parse_likes(row['点赞数']),
                sentiment='pending',
                scraped_at=str(row['爬取时间']) if '爬取时间' in analyzer.df.columns and not pd.isna(row['爬取时间']) else None,
            ))
        session.add(AnalysisResult(task_id=task_id, result_json=json.dumps(result, ensure_ascii=False), engine_version='statistics-v2', created_at=now))
        session.add(Artifact(task_id=task_id, artifact_type='source_csv', file_path=str(source_path), file_size=source_path.stat().st_size, created_at=now))
        session.add(TaskEvent(task_id=task_id, stage='completed', message='CSV 导入与基础统计完成', progress=100, created_at=now))
        session.commit()
    except Exception:
        session.rollback()
        shutil.rmtree(task_dir, ignore_errors=True)
        raise
    return task


def create_scrape_task(session, note_url, max_comments, product_info=''):
    try:
        normalized_url = validate_xhs_note_url(note_url)
    except ValueError as exc:
        raise ServiceError(400, 'INVALID_NOTE_URL', str(exc)) from exc
    try:
        max_comments = int(max_comments)
    except (TypeError, ValueError) as exc:
        raise ServiceError(400, 'INVALID_COMMENT_LIMIT', '评论数量上限无效') from exc
    if not 1 <= max_comments <= MAX_NOTE_COMMENTS:
        raise ServiceError(400, 'INVALID_COMMENT_LIMIT', f'评论数量必须在 1 到 {MAX_NOTE_COMMENTS} 之间')
    active_count = session.scalar(select(func.count()).select_from(Task).where(Task.source_type == 'scrape', Task.status.in_(RUNNING_STATUSES)))
    if active_count >= MAX_ACTIVE_SCRAPE_TASKS:
        raise ServiceError(429, 'TOO_MANY_ACTIVE_TASKS', '活动采集任务过多，请稍后重试')
    latest_created_at = session.scalar(select(Task.created_at).where(Task.source_type == 'scrape').order_by(Task.created_at.desc()).limit(1))
    now = utc_now()
    if latest_created_at:
        latest = datetime.fromisoformat(latest_created_at)
        if datetime.now(timezone.utc) - latest < timedelta(seconds=SCRAPE_TASK_THROTTLE_SECONDS):
            raise ServiceError(429, 'TASK_CREATION_THROTTLED', '采集任务创建过于频繁，请稍后重试')
    path_parts = [part for part in normalized_url.split('?', 1)[0].split('/') if part]
    task = Task(
        id=uuid4().hex,
        source_type='scrape',
        source_name=f'小红书笔记 {path_parts[-1]}',
        source_url=normalized_url,
        status='pending',
        progress=0,
        requested_comment_count=max_comments,
        actual_comment_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    session.flush()
    session.add(NoteContext(task_id=task.id, product_info=product_info.strip()))
    session.add(TaskEvent(task_id=task.id, stage='pending', message='采集任务已创建，等待 Worker 处理', progress=0, created_at=now))
    session.commit()
    return task


def get_task(session, task_id):
    task = session.get(Task, task_id)
    if task is None:
        raise ServiceError(404, 'TASK_NOT_FOUND', '任务不存在')
    return task


def list_tasks(session, page, page_size, status=None, source_type=None, keyword=None):
    filters = []
    if status:
        filters.append(Task.status == status)
    if source_type:
        filters.append(Task.source_type == source_type)
    if keyword:
        filters.append(or_(Task.source_name.contains(keyword), Task.id.contains(keyword)))
    total = session.scalar(select(func.count()).select_from(Task).where(*filters))
    tasks = session.scalars(
        select(Task).where(*filters).order_by(Task.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {'items': [task_to_dict(task) for task in tasks], 'page': page, 'pageSize': page_size, 'total': total}


def task_detail(session, task_id):
    task = get_task(session, task_id)
    events = session.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.created_at)).all()
    result = task_detail_dict(task)
    if task.source_type == 'scrape':
        context = session.get(NoteContext, task.id)
        result['noteId'] = urlsplit(task.source_url).path.rstrip('/').split('/')[-1]
        result['productInfo'] = context.product_info if context else ''
        result['note'] = context.snapshot if context else None
        result['errorCode'] = task.error_code
    result['events'] = [
        {'stage': event.stage, 'message': event.message, 'progress': event.progress, 'createdAt': event.created_at}
        for event in events
    ]
    return result


def cancel_task(session, task_id):
    task = get_task(session, task_id)
    if task.status not in RUNNING_STATUSES:
        raise ServiceError(409, 'TASK_NOT_CANCELLABLE', '当前任务状态不可取消')
    now = utc_now()
    task.status = 'cancelled'
    task.updated_at = now
    task.error_code = None
    task.error_message = None
    session.add(TaskEvent(task_id=task.id, stage='cancelled', message='任务已取消', progress=task.progress, created_at=now))
    session.commit()
    return task


def retry_task(session, task_id):
    task = get_task(session, task_id)
    if task.status not in {'failed', 'cancelled'}:
        raise ServiceError(409, 'TASK_NOT_RETRYABLE', '仅失败或已取消的任务可以重试')
    if task.source_type != 'scrape':
        raise ServiceError(409, 'TASK_NOT_RETRYABLE', 'CSV 导入任务不支持重试')
    now = utc_now()
    context = session.get(NoteContext, task_id)
    if context:
        context.snapshot = None
    task.status = 'pending'
    task.progress = 0
    task.actual_comment_count = 0
    task.error_code = None
    task.error_message = None
    task.updated_at = now
    session.add(TaskEvent(task_id=task.id, stage='pending', message='任务已重新提交，等待 Worker 处理', progress=0, created_at=now))
    session.commit()
    return task


def report_data(stored, comments):
    data = json.loads(stored.result_json)
    periods, unit, unknown = timeline(comments, stored.created_at)
    data['时间分布'] = periods
    data['时间说明'] = f'按{unit}统计，未识别时间 {unknown} 条。' + ('日期为每周周一。' if unit == '周' else '')
    return data


def generate_report(session, storage_root, task_id):
    task = get_task(session, task_id)
    stored = session.scalar(select(AnalysisResult).where(AnalysisResult.task_id == task_id))
    if stored is None:
        raise ServiceError(409, 'ANALYSIS_NOT_READY', '分析结果尚未生成')
    task_dir = Path(storage_root) / 'tasks' / task.id
    task_dir.mkdir(parents=True, exist_ok=True)
    report_path = task_dir / 'report.pdf'
    now = utc_now()
    task.status = 'reporting'
    task.progress = 90
    task.updated_at = now
    session.add(TaskEvent(task_id=task.id, stage='reporting', message='开始生成 PDF 报告', progress=90, created_at=now))
    session.commit()
    generator = WebReport(report_data(stored, ordered_comments(session, task_id)), str(report_path), None, None)
    if not generator.generate() or not report_path.is_file():
        task.status = 'failed'
        task.error_code = 'REPORT_GENERATION_FAILED'
        task.error_message = 'PDF 报告生成失败'
        task.updated_at = utc_now()
        session.commit()
        raise ServiceError(500, 'REPORT_GENERATION_FAILED', 'PDF 报告生成失败')
    artifact = session.scalar(select(Artifact).where(Artifact.task_id == task.id, Artifact.artifact_type == 'report_pdf'))
    if artifact is None:
        artifact = Artifact(task_id=task.id, artifact_type='report_pdf', file_path=str(report_path), file_size=0, created_at=utc_now())
        session.add(artifact)
    artifact.file_path = str(report_path)
    artifact.file_size = report_path.stat().st_size
    artifact.created_at = utc_now()
    task.status = 'completed'
    task.progress = 100
    task.error_code = None
    task.error_message = None
    task.updated_at = utc_now()
    session.add(TaskEvent(task_id=task.id, stage='completed', message='PDF 报告生成完成', progress=task.progress, created_at=task.updated_at))
    session.commit()
    return task, report_path


class WebReport(ReportGenerator):
    """Keep the original PDF layout for factual statistics only."""
    def __init__(self, data, target, stats, state):
        super().__init__(data, target)
        self.stats = stats
        self.state = state

    def add_overview(self):
        self._section_title('01', '样本概览')
        stats = self.analysis_result['基础统计']
        self.story.append(self._paragraph(' · '.join(
            f'{key} {stats[key]}' for key in ('总评论数', '用户数', '总点赞数', '平均评论长度'))))

    def add_sentiment_analysis(self):
        self._section_title('02', 'AI 情感分布')
        if not self.state:
            self.story.append(self._paragraph('待分析 · 本报告仅含采集样本的基础统计。'))
            return
        stats = self.stats
        self.story.append(self._paragraph(
            f"{self.state['model']} · 相关 {stats['relevantCount']} 条 · 无关 {stats['irrelevantCount']} 条（不计入占比）"))
        if stats['relevantCount']:
            for key in ('positive', 'negative', 'neutral'):
                self.story.append(self._paragraph(
                    f"{LABELS[key]} {stats[key + 'Count']} 条　{stats[key + 'Ratio']:.1%}"))
        else:
            self.story.append(self._paragraph('暂无相关评论'))
        self.story.append(self._paragraph(self.state['summary']['overview']))

    def add_time_distribution(self):
        self._section_title('03', '评论时间分布', self.analysis_result['时间说明'])
        items = list(self.analysis_result['时间分布'].items())
        for i in range(0, len(items), 12):
            self.story.append(self._bar_drawing(items[i:i + 12], [self.CYAN, self.BLUE]))

    def add_recommendations(self):
        if not self.state:
            return
        self._section_title('07', '优先维护建议', '评论编号对应 CSV 原始顺序，回复前请人工复核')
        self.story.append(self._paragraph(self.state['summary']['priority']))
        self.story.append(self._paragraph('依据评论 ' + '、'.join(
            f'#{i}' for i in self.state['summary']['evidence'])))


def render_report(session, task_id, model):
    # A legacy artifact may contain lexicon counts. Render fresh from the current model.
    get_task(session, task_id)
    stored = session.scalar(select(AnalysisResult).where(AnalysisResult.task_id == task_id))
    if not stored:
        raise ServiceError(409, 'REPORT_NOT_READY', '报告尚未就绪')
    comments = ordered_comments(session, task_id)
    labels, state = model_results(session, task_id, comments, model)
    target = io.BytesIO()
    data = report_data(stored, comments)
    if not WebReport(data, target, distribution(labels), state).generate():
        raise ServiceError(500, 'REPORT_GENERATION_FAILED', 'PDF 报告生成失败')
    return target.getvalue()


def ordered_comments(session, task_id):
    return session.scalars(select(Comment).where(Comment.task_id == task_id).order_by(Comment.id)).all()


def get_analysis(session, task_id, model):
    get_task(session, task_id)
    stored = session.scalar(select(AnalysisResult).where(AnalysisResult.task_id == task_id))
    if stored is None:
        raise ServiceError(409, 'ANALYSIS_NOT_READY', '分析结果尚未生成')
    comments = ordered_comments(session, task_id)
    labels, _ = model_results(session, task_id, comments, model)
    return api_analysis(json.loads(stored.result_json), comments, labels, stored.created_at)


def list_comments(session, task_id, page, page_size, sentiment, keyword, sort, model):
    task = get_task(session, task_id)
    labels = {}
    if task.actual_comment_count <= MAX_NOTE_COMMENTS:
        labels, _ = model_results(session, task_id, ordered_comments(session, task_id), model)
    filters = [Comment.task_id == task_id]
    if sentiment:
        if sentiment == 'pending':
            filters.append(Comment.id.not_in(list(labels)))
        else:
            filters.append(Comment.id.in_([i for i, code in labels.items() if code == sentiment]))
    if keyword:
        filters.append(or_(Comment.username.contains(keyword), Comment.content.contains(keyword)))
    order = Comment.like_count.desc() if sort == 'likes_desc' else Comment.id.desc()
    total = session.scalar(select(func.count()).select_from(Comment).where(*filters))
    comments = session.scalars(
        select(Comment).where(*filters).order_by(order).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {'items': [comment_to_dict(comment, labels) for comment in comments], 'page': page, 'pageSize': page_size, 'total': total}


def build_export(session, task_id, model):
    task = get_task(session, task_id)
    comments = session.scalars(select(Comment).where(Comment.task_id == task_id).order_by(Comment.id)).all()
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['序号', '用户名', '评论内容', '发布时间', '点赞数', '情感倾向'])
    labels, _ = model_results(session, task_id, comments, model)
    for index, comment in enumerate(comments, 1):
        writer.writerow([
            index,
            safe_csv_cell(comment.username),
            safe_csv_cell(comment.content),
            safe_csv_cell(comment.published_at_text),
            comment.like_count,
            LABELS[labels.get(comment.id, 'pending')],
        ])
    return task, ('\ufeff' + output.getvalue()).encode('utf-8')
