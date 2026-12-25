<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import EChart from '@/components/EChart.vue'
import type { EChartsOption } from 'echarts'
import { apiClient } from '@/api/client'

interface Result {
  mode?: 'single'
  provider?: string
  configured: boolean
  model: string
  step: number
  fingerprint: string
  total: number
  rows: Array<{ id: number; content: string; likes: number; label: string;
    topic: string; risk: string; reason: string; action: string; reply: string }>
  summary: { overview: string; priority: string; evidence: number[] } | null
}
const props = defineProps<{ taskId: string }>()
const path = '/tasks/' + props.taskId + '/ai'
const online = ref<Result>()
const offline = ref<Result>()
const result = computed(() => offline.value || online.value)
const importError = ref('')
type CommentItem = { id: number; content: string; likeCount: number }
async function getComments(total: number) {
  const response = await apiClient.get<{ items: CommentItem[] }>('/tasks/' + props.taskId + '/comments?pageSize=50')
  const items = response.data.items.sort((a, b) => a.id - b.id)
  if (items.length !== total) throw new Error('评论数量已变化，请刷新页面。')
  return items
}
async function readReview(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  const state = online.value
  if (!file || !state || busy.value) return
  busy.value = true
  importError.value = ''
  try {
    if (file.size > 1000000) throw new Error('复核文件超过 1 MB。')
    const review = JSON.parse(await file.text())
    if (review?.fingerprint !== state.fingerprint) throw new Error('文件与当前任务不匹配。')
    const { rows, summary } = review
    if (!Array.isArray(rows) || rows.length !== state.total ||
        ![summary?.overview, summary?.priority].every(x => typeof x === 'string' && x.trim()) ||
        !Array.isArray(summary.evidence) || !summary.evidence.length ||
        !summary.evidence.every((id: number) => Number.isInteger(id) && id >= 1 && id <= state.total)) {
      throw new Error('评论数量或汇总依据不完整。')
    }
    const comments = await getComments(state.total)
    const checked = comments.map((comment, index) => {
      const r = rows[index]
      if (r?.id !== index + 1 || !['正面','负面','中性','无关'].includes(r.label) ||
          !(r.label === '负面' ? ['高','中','低'].includes(r.risk) : r.risk === '无') ||
          ![r.topic,r.reason,r.action].every(x => typeof x === 'string' && x.trim()) ||
          typeof r.reply !== 'string') throw new Error('请检查第 ' + (index + 1) + ' 条的编号、标签和建议。')
      return { ...r, content: comment.content, likes: comment.likeCount }
    })
    offline.value = { ...state, model: '本地复核文件', rows: checked, summary }
  } catch (e) {
    importError.value = e instanceof SyntaxError ? '请选择有效 JSON 文件。' : e instanceof Error ? e.message : '读取失败'
  } finally {
    busy.value = false
  }
}
const busy = ref(false)
const error = ref('')
const waitSeconds = ref(0)
const retry = ref(0)
const delays = [15, 30, 60]
let active = true
onBeforeUnmount(() => { active = false })
const counts = computed(() => {
  const rows = result.value?.rows || []
  const relevant = rows.filter(r => r.label !== '无关').length
  return ['正面', '负面', '中性', '无关'].map(label => {
    const count = rows.filter(r => r.label === label).length
    return { label, count, percent: relevant && label !== '无关' ? (100 * count / relevant).toFixed(1) + '%' : '' }
  })
})
const relevantCount = computed(() => result.value?.rows.filter(row => row.label !== '无关').length ?? 0)
const pie = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}　{c} 条（{d}%）' },
  color: ['#277a68', '#c84632', '#d6a84f'],
  legend: { bottom: 0, icon: 'circle' },
  series: [{
    type: 'pie', radius: ['56%', '78%'], center: ['50%', '45%'],
    label: { show: false }, percentPrecision: 1,
    data: counts.value.slice(0, 3).map(c => ({ name: c.label, value: c.count })),
  }],
}))
async function load(run = false) {
  if (busy.value) return
  retry.value = 0
  busy.value = true
  error.value = ''
  try {
    online.value = (await apiClient.get<Result>(path)).data
    while (run && active && result.value?.configured && !result.value.summary) {
      if (result.value.mode !== 'single') throw new Error('请重启本地服务以启用整篇分析。')
      const { step, fingerprint, model } = result.value
      try {
        online.value = (await apiClient.post<Result>(path + '/next', { step, fingerprint, model }, { timeout: 325000 })).data
        return
      } catch (err) {
        const delay = delays[retry.value]
        if (!(err instanceof Error) || !err.message.includes('HTTP 429 / 1305')) throw err
        if (!delay) throw new Error('模型仍繁忙，已暂停。原结果已保留，稍后可重试整篇。')
        retry.value++
        waitSeconds.value = delay
        while (active && waitSeconds.value > 0) {
          await new Promise(resolve => setTimeout(resolve, 1000))
          if (waitSeconds.value === 0) return
          waitSeconds.value--
        }
        if (!active) return
        const latest: Result = (await apiClient.get<Result>(path)).data
        online.value = latest
        if (latest.model !== model || latest.fingerprint !== fingerprint) throw new Error('任务内容已变化，请确认后重新启动。')
        if (latest.step !== step) return
      }
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '请求失败'
  } finally {
    waitSeconds.value = 0
    busy.value = false
  }
}
onMounted(() => load())
</script>

<template>
  <section class="model">
    <header>
      <h2>AI 评论研判</h2>
      <span v-if="result">{{ result.model }} · 已分析 {{ result.rows.length }} / {{ result.total }} 条</span>
    </header>
    <div v-if="online" class="source">
      <button v-if="offline" class="secondary-button" :disabled="busy" @click="offline = undefined; importError = ''">返回在线结果（{{ online.rows.length }}/{{ online.total }}）</button>
      <label v-else>导入本地复核结果 <input type="file" accept=".json" :disabled="busy" @change="readReview" /></label>
      <small>{{ offline ? '本地复核预览 · 评论页、CSV 和 PDF 始终使用在线结果。' : '可选择与本任务匹配的 JSON 文件，不上传文件，不覆盖在线结果。' }}</small>
    </div>
    <p v-if="importError" role="alert">{{ importError }}</p>
    <p v-if="error && !offline" role="alert">{{ error }}</p>
    <template v-if="result">
      <template v-if="!result.summary">
        <h3>待分析</h3>
        <p>仅分析已获授权的内容。启动后将笔记标题、正文、话题、产品信息和评论发送给{{ result.provider || '智谱' }}。已过滤部分个人信息，仍请先检查原文。</p>
        <p v-if="!result.configured">尚未配置{{ result.provider || '智谱' }}密钥。请在本机服务端配置后刷新。</p>
        <p v-else-if="online?.mode !== 'single'">本地服务仍为旧版，请重启服务后刷新。</p>
        <div v-else-if="waitSeconds" role="status">
          模型繁忙，{{ waitSeconds }} 秒后自动重试（{{ retry }}/{{ delays.length }}）。已保存 {{ result.rows.length }} 条。
          <button class="secondary-button" @click="waitSeconds = 0">暂停重试</button>
        </div>
        <button v-else class="primary-button" :disabled="busy" @click="load(true)">
          {{ busy ? '正在分析整篇并汇总…' : '整篇分析 · ' + result.total + ' 条' }}
        </button>
        <small v-if="result.rows.length">旧版已保存 {{ result.rows.length }} 条。整篇校验通过后才会替换。</small>
        <small>一次请求返回全部逐条判断及整篇建议。仅智谱返回 1305 时自动重试，最多 3 次，可暂停。等待期间请勿重复提交。</small>
      </template>
      <div v-if="result.summary" class="numbers">
        <div v-for="c in counts" :key="c.label" :class="{ negative: c.label === '负面' }">
          {{ c.label }} <strong>{{ c.count }}</strong> {{ c.percent }}
        </div>
      </div>
      <div v-if="result.summary" class="findings">
        <div>
          <h3>相关评论情感分布</h3>
          <small>共 {{ result.total }} 条 · 相关 {{ relevantCount }} 条 · 无关 {{ result.total - relevantCount }} 条不计入占比</small>
          <EChart v-if="relevantCount" :option="pie" height="235px" />
          <p v-else>暂无相关评论，无法计算情感占比。</p>
        </div>
        <article>
          <h3>情感概览</h3>
          <p>{{ result.summary.overview }}</p>
          <h3>优先维护建议</h3>
          <p>{{ result.summary.priority }}</p>
          <small>依据评论 #{{ result.summary.evidence.join('、#') }} · 发布回复前请人工复核</small>
        </article>
      </div>
      <h3 v-if="result.summary">逐条研判</h3>
      <template v-if="result.summary">
      <details v-for="r in result.rows" :key="r.id">
        <summary><b :class="{ negative: r.label === '负面' }">#{{ r.id }} {{ r.label }} {{ r.risk === '无' ? '' : r.risk + '风险' }}</b>　{{ r.topic }} · {{ r.likes }} 赞　{{ r.content }}</summary>
        <p>判断依据　{{ r.reason }}</p>
        <p>建议　{{ r.action }}</p>
        <p v-if="r.reply">回复草稿　{{ r.reply }}</p>
      </details>
      </template>
    </template>
  </section>
</template>

<style scoped>
.findings{display:grid;grid-template-columns:minmax(0, 2fr) minmax(0, 3fr);gap:20px;margin:22px 0}
.findings article{padding:22px;border-radius:14px;background:#20261f;color:#fff}
.findings article small{color:#d2dccd}
.findings h3{margin:0 0 4px}
@media(max-width:850px){.findings{grid-template-columns:1fr}}
.model{background:white;border:1px solid #dde4ec;border-radius:18px;padding:24px;line-height:1.65;overflow-wrap:anywhere}
.source{margin:12px 0;font-size:14px}
header,.numbers{display:flex;flex-wrap:wrap;align-items:center;gap:14px}
header{justify-content:space-between}
h2{margin:0;font-size:20px}
span,small{color:#53667d;font-size:13px}
small{display:block;margin:10px 0}
.numbers{margin-top:16px}
.numbers div{background:#f4f7fa;flex:1 1 120px;padding:12px;border-radius:10px}
strong{font-size:22px;margin:0 6px}
.negative,[role=alert]{color:#b32c43}
details{border-top:1px solid #e8edf2;padding:10px 0;font-size:14px}
summary{cursor:pointer}
details p{padding-left:16px}
</style>
