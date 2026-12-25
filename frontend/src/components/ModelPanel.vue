<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { apiClient } from '@/api/client'

interface Result {
  configured: boolean
  model: string
  step: number
  fingerprint: string
  total: number
  rows: Array<{ id: number; content: string; likes: number; rule: string; label: string;
    topic: string; risk: string; reason: string; action: string; reply: string }>
  summary: { overview: string; priority: string; evidence: number[] } | null
}
const props = defineProps<{ taskId: string }>()
const path = '/tasks/' + props.taskId + '/ai'
const result = ref<Result>()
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
const rules: Record<string, string> = { positive: '正面', negative: '负面', neutral: '中性' }
async function load(run = false) {
  if (busy.value) return
  retry.value = 0
  busy.value = true
  error.value = ''
  try {
    result.value = (await apiClient.get<Result>(path)).data
    while (run && active && result.value?.configured && !result.value.summary) {
      const { step, fingerprint } = result.value
      try {
        result.value = (await apiClient.post<Result>(path + '/next', { step, fingerprint }, { timeout: 105000 })).data
        retry.value = 0
      } catch (err) {
        const delay = delays[retry.value]
        if (!(err instanceof Error) || !err.message.includes('HTTP 429 / 1305')) throw err
        if (!delay) throw new Error('模型仍繁忙，已暂停。已完成的批次已保存，稍后可继续。')
        retry.value++
        waitSeconds.value = delay
        while (active && waitSeconds.value > 0) {
          await new Promise(resolve => setTimeout(resolve, 1000))
          if (waitSeconds.value === 0) return
          waitSeconds.value--
        }
        if (!active) return
        const latest: Result = (await apiClient.get<Result>(path)).data
        result.value = latest
        if (latest.fingerprint !== fingerprint) throw new Error('任务内容已变化，请确认后重新启动。')
        if (latest.step !== step) retry.value = 0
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
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="result">
      <template v-if="!result.summary">
        <p>仅分析已获授权的内容。启动后将笔记标题、正文、话题、产品信息和评论发送给智谱。已过滤部分个人信息，仍请先检查原文。</p>
        <p v-if="!result.configured">尚未配置智谱密钥。请在本机服务端配置后刷新。</p>
        <div v-else-if="waitSeconds" role="status">
          模型繁忙，{{ waitSeconds }} 秒后自动重试（{{ retry }}/{{ delays.length }}）。已保存 {{ result.rows.length }} 条。
          <button class="secondary-button" @click="waitSeconds = 0">暂停重试</button>
        </div>
        <button v-else class="primary-button" :disabled="busy" @click="load(true)">
          {{ busy ? (result.rows.length === result.total ? '正在汇总' : '正在分析第 ' + (result.step + 1) + ' 批') :
            error || result.step ? '继续分析' : '开始分析' }}
        </button>
        <small>每批最多 10 条，最后单独汇总。模型繁忙时每步最多自动重试 3 次，离开页面后暂停。</small>
      </template>
      <div v-if="result.rows.length" class="numbers">
        <div v-for="c in counts" :key="c.label" :class="{ negative: c.label === '负面' }">
          {{ c.label }} <strong>{{ c.count }}</strong> {{ c.percent }}
        </div>
      </div>
      <small v-if="result.rows.length">{{ counts[3]?.count === result.rows.length ? '暂无相关评论' : '占比仅统计已分析的相关评论，无关单列' }}</small>
      <template v-if="result.summary">
        <p>{{ result.summary.overview }}</p>
        <p><b>优先维护建议　</b>{{ result.summary.priority }}</p>
        <small>依据评论 #{{ result.summary.evidence.join('、#') }} · 发布回复前请人工复核</small>
      </template>
      <details v-for="r in result.rows" :key="r.id">
        <summary><b :class="{ negative: r.label === '负面' }">#{{ r.id }} {{ r.label }} {{ r.risk === '无' ? '' : r.risk + '风险' }}</b>　{{ r.topic }} · {{ r.likes }} 赞　{{ r.content }}</summary>
        <p>词表判为{{ rules[r.rule] || r.rule }} · 模型依据　{{ r.reason }}</p>
        <p>建议　{{ r.action }}</p>
        <p v-if="r.reply">回复草稿　{{ r.reply }}</p>
      </details>
    </template>
  </section>
</template>

<style scoped>
.model{background:white;border:1px solid #dde4ec;border-radius:18px;padding:24px;line-height:1.65;overflow-wrap:anywhere}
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
