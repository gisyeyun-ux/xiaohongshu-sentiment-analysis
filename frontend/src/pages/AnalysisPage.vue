<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertCircle, ArrowRight, Download, Heart, MessageSquare, ThumbsUp, Users } from 'lucide-vue-next'
import type { EChartsOption } from 'echarts'
import ModelPanel from '@/components/ModelPanel.vue'
import PageHeader from '@/components/PageHeader.vue'
import MetricCard from '@/components/MetricCard.vue'
import CommentCloud from '@/components/CommentCloud.vue'
import EChart from '@/components/EChart.vue'
import { taskApi } from '@/api/tasks'
import type { AnalysisResult } from '@/types'

const route = useRoute()
const router = useRouter()
const analysis = ref<AnalysisResult | null>(null)
const error = ref('')
const taskId = String(route.params.id)

const periods = computed(() => Object.entries(analysis.value?.timeDistribution || {}))
const peak = computed(() => periods.value.reduce((best, item) => item[1] > best[1] ? item : best, ['', 0] as [string, number]))
const timeOption = computed<EChartsOption>(() => ({
  grid: { left: 38, right: 28, top: 36, bottom: 35 },
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: '{b} · {c} 条' },
  xAxis: { type: 'category', data: periods.value.map(([label]) => label),
    axisLabel: { color: '#62675e', hideOverlap: true, formatter: (v: string) => v.length === 10 ? v.slice(5) : v },
    axisLine: { lineStyle: { color: '#d9d7cf' } }, axisTick: { show: false } },
  yAxis: { type: 'value', minInterval: 1, splitNumber: 4, splitLine: { lineStyle: { color: '#e9e6dc', type: 'dashed' } } },
  series: [{ type: 'bar', barMaxWidth: 42, itemStyle: { borderRadius: [5,5,0,0] },
    data: periods.value.map(([, value]) => ({ value, itemStyle: { color: value === peak.value[1] ? '#c84632' : '#39877a' } })),
    label: { show: periods.value.length <= 14, position: 'top', color: '#454a42', formatter: p => p.value ? String(p.value) : '' } }],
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
      <article class="panel">
        <div class="panel-header"><div><span class="eyebrow">KEYWORDS</span><h3>评论词云</h3></div><small>字号越大，提及的评论越多</small></div>
        <CommentCloud :terms="analysis.wordCloud || []" />
      </article>
      <article class="panel">
        <div class="panel-header"><div><span class="eyebrow">COMMENT VOLUME</span><h3>评论时间分布</h3></div>
          <small v-if="periods.length">按{{ analysis.timeUnit }}统计{{ analysis.timeUnit === '周' ? ' · 周一起算' : '' }}</small>
        </div>
        <template v-if="periods.length">
          <EChart :option="timeOption" height="252px" />
          <p class="peak">峰值 · {{ peak[0] }}{{ analysis.timeUnit === '周' ? ' 当周' : '' }} · <b>{{ peak[1] }} 条</b>
            <span v-if="analysis.unknownTimeCount"> · 时间未知 {{ analysis.unknownTimeCount }} 条</span>
          </p>
        </template>
        <p v-else class="peak">样本中没有可识别的评论日期</p>
      </article>
    </section>
  </div>
  <div v-else class="error-card"><AlertCircle :size="21" /><div><strong>无法加载分析结果</strong><p>{{ error || '正在加载分析结果' }}</p></div></div>
</template>

<style scoped>
.analysis-grid > article { min-width:0 }
small, .peak { color:#64695f; font-size:13px }
.peak { text-align:center; padding:8px 0 16px }
.peak b { color:#ba402d }
</style>
