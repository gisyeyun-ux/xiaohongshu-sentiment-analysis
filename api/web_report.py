"""Dashboard PDF, generated only from saved sample and model output."""
from math import cos, sin, sqrt
import re

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import KeepTogether, PageBreak, Spacer, SimpleDocTemplate

from report_generator import ReportGenerator
from api.sample_charts import split_stamp

RED, GREEN, INK, GOLD, BLUE, PLUM = map(HexColor, [
    '#bf422e', '#207568', '#26332e', '#a46a21', '#526a84', '#875268'])


class WebReport(ReportGenerator):
    def __init__(self, data, target, stats, state):
        super().__init__(data, target)
        self.stats = stats
        self.state = state
        self.heading1_style.textColor = GREEN
        self.body_style.wordWrap = 'CJK'
        self.small_style.wordWrap = 'CJK'

    def text(self, chart, x, y, value, size=10, color=INK, anchor='middle'):
        chart.add(String(x, y, str(value), fontName=self.font_name, fontSize=size,
                         textAnchor=anchor, fillColor=color))

    def overview(self):
        data = self.analysis_result
        title = re.sub(r'[\U00010000-\U0010ffff]', '', data['标题'] or '').strip()
        self.story.append(self._paragraph('观微    /    小红书舆情分析报告', self.small_style))
        self.story.append(self._paragraph(title or '评论分析', self.heading1_style))
        base = data['基础统计']
        self.story.append(self._paragraph(
            f"评论 {base['总评论数']} 条     独立用户 {base['用户数']} 人     累计点赞 {base['总点赞数']}     平均字数 {base['平均评论长度']:.1f}"))
        if not self.state:
            self._section_title('01', '待分析', '尚无当前模型的完整结果，仅展示样本统计。')
            return
        s = self.stats
        self._section_title('01', '评论研判', f"{self.state['model']}    相关 {s['relevantCount']} 条，分母仅计相关评论，无关单列。")
        chart = Drawing(448, 78)
        cursor = 0
        for i, (key, label, color) in enumerate([
                ('positive', '正面', GREEN), ('negative', '负面', RED),
                ('neutral', '中性', GOLD), ('irrelevant', '无关', BLUE)]):
            ratio = s.get(key + 'Ratio')
            self.text(chart, i * 112 + 6, 53, f"{label}  {s[key + 'Count']} 条", 12, color, 'start')
            if ratio is not None:
                self.text(chart, i * 112 + 6, 33, f'{ratio:.1%}', 11, INK, 'start')
                chart.add(Rect(cursor, 10, 448 * ratio, 7, fillColor=color, strokeColor=None))
                cursor += 448 * ratio
        self.story.append(chart)
        summary = self.state['summary']
        self._section_title('02', '情感概览')
        self.story.append(self._paragraph(summary['overview']))
        self._section_title('03', '优先维护建议')
        self.story.append(self._paragraph(summary['priority']))
        evidence = '、'.join(f'#{i}' for i in summary['evidence'])
        self.story.append(self._paragraph('依据评论 ' + evidence + '    发布回复前请人工复核', self.small_style))

        examples = [r for r in self.state['rows'] if r['id'] in summary['evidence']][:4]
        if examples:
            self.story.append(Spacer(1, 14))
            self.story.append(self._paragraph('建议依据 · 原评摘录', self.heading2_style))
            for row in examples:
                excerpt = row['content'][:80] + ('…' if len(row['content']) > 80 else '')
                self.story.append(self._paragraph(f"#{row['id']}    {row['topic']}    {excerpt}"))

    def word_cloud(self):
        self._section_title('04', '评论词云', '字号按提及该词的评论数计算，每条评论对同一词只计一次。')
        terms = self.analysis_result['词云']
        if not terms:
            self.story.append(self._paragraph('暂无可展示的关键词'))
            return
        chart = Drawing(448, 220)
        boxes = []
        for i, term in enumerate(terms):
            word = term['word']
            size = 13 + 32 * sqrt(term['count'] / terms[0]['count']) if terms[0]['count'] > 1 else 22
            size = min(size, 270 / max(1, stringWidth(word, self.font_name, 1)))
            w = stringWidth(word, self.font_name, size) + 9
            h = size + 6
            for t in range(0, 3800, 2):
                a = t * .106 + i * 2.4
                x, y = 224 + cos(a) * t * .078, 110 - sin(a) * t * .039
                if not (w/2 <= x <= 448-w/2 and h/2 <= y <= 220-h/2):
                    continue
                if any(abs(x-bx)*2 < w+bw and abs(y-by)*2 < h+bh for bx, by, bw, bh in boxes):
                    continue
                boxes.append((x, y, w, h))
                self.text(chart, x, y-size*.34, word, size, [RED, GREEN, INK, GOLD, BLUE, PLUM][i % 6])
                break
        self.story.append(chart)
        self.story.append(self._paragraph('    '.join(f"{v['word']} {v['count']} 条" for v in terms[:5]), self.small_style))

    def volume(self):
        data = self.analysis_result
        self._section_title('05', '评论时间分布', data['时间说明'])
        periods = list(data['时间分布'].items())
        if not periods:
            return
        peak = max(n for _, n in periods)
        for pos in range(0, len(periods), 24):
            group = periods[pos:pos + 24]
            chart = Drawing(448, 192)
            width = 448 / len(group)
            for i, (label, n) in enumerate(group):
                x, h = width * (i + .5), n * 130 / peak
                color = RED if n == peak else GREEN
                bar = min(30, width * .6)
                chart.add(Rect(x - bar/2, 32, bar, h, fillColor=color, strokeColor=None))
                if n:
                    self.text(chart, x, 38+h, n, 9, color)
                if i % (1 if width >= 36 else 2) == 0:
                    self.text(chart, x, 15, label[5:] if len(label) == 10 else label, 8)
            self.story.append(chart)
        self.story.append(self._paragraph(f"峰值时段起始日期  {max(periods, key=lambda p: p[1])[0]}    {peak} 条，仅统计本次样本。"))

    def findings(self):
        self._section_title('06', '逐条研判', '编号与评论数据明细一致。回复草稿仅供人工复核。')
        for row in self.state['rows']:
            risk = '' if row['risk'] == '无' else row['risk'] + '风险'
            stamp = '    '.join(filter(None, split_stamp(self.analysis_result['时间地点'][row['id']-1])))
            block = [self._paragraph(
                f"#{row['id']}    {row['label']}  {risk}    {row['topic']}    {row['likes']} 赞    {stamp}", self.heading2_style),
                self._paragraph(row['content']),
                self._paragraph('判断依据    ' + row['reason'], self.small_style),
                self._paragraph('维护建议    ' + row['action'])]
            if row['reply']:
                block.append(self._paragraph('回复草稿    ' + row['reply']))
            block.append(Spacer(1, 12))
            self.story.append(KeepTogether(block))

    def generate(self):
        self.story = []
        self.overview()
        if self.state:
            self.story.append(PageBreak())
        self.word_cloud()
        self.volume()
        if self.state:
            self.story.append(PageBreak())
            self.findings()
        doc = SimpleDocTemplate(self.output_file, pagesize=(self.PAGE_WIDTH, self.PAGE_HEIGHT),
                                leftMargin=62, rightMargin=62, topMargin=54, bottomMargin=50,
                                title='观微 · 小红书舆情分析报告')
        doc.build(self.story, onFirstPage=self._content_page, onLaterPages=self._content_page)
        return True
