<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertCircle, ArrowRight, Download, Heart, MessageSquare, ThumbsUp, Users } from 'lucide-vue-next'
import type { EChartsOption } from 'echarts'
import ModelPanel from '@/components/ModelPanel.vue'
import PageHeader from '@/components/PageHeader.vue'
import MetricCard from '@/components/MetricCard.vue'
import EChart from '@/components/EChart.vue'
import { taskApi } from '@/api/tasks'
import type { AnalysisResult } from '@/types'

const route = useRoute()
const router = useRouter()
const analysis = ref<AnalysisResult | null>(null)
const error = ref('')
const taskId = String(route.params.id)

const timeOption = computed<EChartsOption>(() => ({
  grid: { left: 36, right: 18, top: 24, bottom: 28 }, tooltip: { trigger: 'axis' },
  xAxis: { type: 'category', data: Object.keys(analysis.value?.timeDistribution || {}), axisLine: { lineStyle: { color: '#d9d7cf' } }, axisTick: { show: false } },
  yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eceae4' } } },
  series: [{ type: 'line', smooth: true, symbolSize: 7, data: Object.values(analysis.value?.timeDistribution || {}), lineStyle: { color: '#c84632', width: 3 }, itemStyle: { color: '#c84632' }, areaStyle: { color: 'rgba(200,70,50,.08)' } }],
}))

onMounted(async () => {
  try { analysis.value = await taskApi.analysis(taskId) } catch (loadError) { error.value = loadError instanceof Error ? loadError.message : '分析结果加载失败' }
})
</script>

<template>
  <div v-if="analysis" class="page-stack">
    <PageHeader eyebrow="COMMENT ANALYSIS" title="分析看板" description="情感标签、评论筛选及导出均采用当前模型的完整结果。">
      <a class="secondary-button" :href="taskApi.reportUrl(taskId)"><Download :size="16" />下载 PDF</a>
      <a class="secondary-button" :href="taskApi.exportCsvUrl(taskId)"><Download :size="16" />导出 CSV</a><button class="primary-button" @click="router.push(`/tasks/${taskId}/comments`)">查看评论 <ArrowRight :size="16" /></button>
    </PageHeader>
    <ModelPanel :key="taskId" :task-id="taskId" />
    <h2>样本基础统计</h2>
    <section class="metrics-grid analysis-metrics">
      <MetricCard label="评论总数" :value="String(analysis.statistics.commentCount || 0)" meta="本次实采" :icon="MessageSquare" />
      <MetricCard label="独立用户" :value="String(analysis.statistics.userCount || 0)" meta="去重用户数" :icon="Users" />
      <MetricCard label="累计点赞" :value="Number(analysis.statistics.totalLikes || 0).toLocaleString()" meta="互动热度" tone="red" :icon="Heart" />
      <MetricCard label="平均字数" :value="Number(analysis.statistics.averageCommentLength || 0).toFixed(1)" meta="每条评论" tone="gold" :icon="ThumbsUp" />
    </section>
    <section class="analysis-grid">
      <article class="panel keyword-panel"><div class="panel-header"><div><span class="eyebrow">KEYWORD SIGNAL</span><h3>高频关键词</h3></div></div><div class="keyword-list"><div v-for="(keyword, index) in analysis.keywords" :key="keyword.word"><span class="keyword-rank">0{{ index + 1 }}</span><strong>{{ keyword.word }}</strong><div><i :style="{ width: `${keyword.weight}%` }" /></div><em>{{ keyword.weight }}</em></div></div></article>
      <article class="panel"><div class="panel-header"><div><span class="eyebrow">VOLUME TREND</span><h3>评论时间分布</h3></div></div><EChart :option="timeOption" height="300px" /></article>
    </section>
  </div>
  <div v-else class="error-card"><AlertCircle :size="21" /><div><strong>无法加载分析结果</strong><p>{{ error || '正在加载分析结果' }}</p></div></div>
</template>
