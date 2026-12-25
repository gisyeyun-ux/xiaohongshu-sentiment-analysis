<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertCircle, ArrowRight, Check, Clock3, FileText, LoaderCircle, RotateCcw, XCircle } from 'lucide-vue-next'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { taskApi } from '@/api/tasks'
import type { TaskDetail } from '@/types'

const route = useRoute()
const router = useRouter()
const detail = ref<TaskDetail | null>(null)
const error = ref('')
let timer: number | undefined
const id = computed(() => String(route.params.id))
const stages = ['创建任务', '数据获取', '规则分析', '报告生成', '任务完成']
const activeStage = computed(() => detail.value?.status === 'completed' ? 5 : detail.value?.status === 'reporting' ? 4 : detail.value?.status === 'analyzing' ? 3 : detail.value?.status === 'scraping' ? 2 : 1)

const load = async () => {
  try {
    detail.value = await taskApi.detail(id.value)
    error.value = ''
  } catch (loadError) {
    detail.value = null
    error.value = loadError instanceof Error ? loadError.message : '任务详情加载失败'
  }
}
const retry = async () => {
  try {
    await taskApi.retry(id.value)
    ElMessage.success('已提交重试')
    await load()
  } catch (retryError) {
    ElMessage.error(retryError instanceof Error ? retryError.message : '重试失败')
  }
}

onMounted(() => {
  load()
  timer = window.setInterval(load, 5000)
})
onBeforeUnmount(() => window.clearInterval(timer))
</script>

<template>
  <div v-if="detail" class="page-stack">
    <PageHeader eyebrow="TASK TRACE" :title="detail.sourceName" :description="`任务编号 ${detail.id} · 创建于 ${detail.createdAt}`">
      <button v-if="detail.status === 'failed' || detail.status === 'cancelled'" class="secondary-button" @click="retry"><RotateCcw :size="16" />重试任务</button>
      <button v-if="detail.status === 'completed'" class="primary-button" @click="router.push(`/tasks/${id}/analysis`)">查看分析 <ArrowRight :size="16" /></button>
    </PageHeader>
    <section class="task-hero panel"><div><StatusBadge :status="detail.status" /><h3>{{ detail.progress }}%</h3><p>已处理 {{ detail.commentCount.toLocaleString() }} 条评论，任务状态每 5 秒自动刷新。</p></div><div class="hero-progress"><i :style="{ width: `${detail.progress}%` }" /></div></section>
    <section v-if="detail.sourceType === 'scrape'" class="panel context">
      <span class="eyebrow">NOTE CONTEXT</span>
      <h3>笔记信息</h3>
      <small>笔记 ID · {{ detail.noteId }}</small>
      <template v-if="detail.note">
        <h4>{{ detail.note.title || '未读取到标题' }}</h4>
        <p>{{ detail.note.body || '未读取到正文' }}</p>
        <div class="tags">
          <span v-for="tag in detail.note.tags" :key="tag">#{{ tag }}</span>
          <small v-if="!detail.note.tags.length">未识别到话题</small>
        </div>
      </template>
      <p v-else>{{ detail.status === 'completed' ? '此历史任务未保存笔记信息。' : '暂无笔记信息' }}</p>
      <h4>产品补充信息</h4>
      <p>{{ detail.productInfo || '未填写' }}</p>
    </section>
    <section v-if="!['failed', 'cancelled'].includes(detail.status)" class="stage-panel panel"><div v-for="(stage, index) in stages" :key="stage" :class="['stage-item', { done: index + 1 < activeStage, active: index + 1 === activeStage }] "><span><Check v-if="index + 1 < activeStage" :size="17" /><LoaderCircle v-else-if="index + 1 === activeStage" :size="17" /><Clock3 v-else :size="17" /></span><strong>{{ stage }}</strong><small>{{ index + 1 < activeStage ? '已完成' : index + 1 === activeStage ? '进行中' : '等待中' }}</small></div></section>
    <div class="detail-grid">
      <section class="panel"><div class="panel-header"><div><span class="eyebrow">EVENT STREAM</span><h3>任务动态</h3></div></div><div class="event-list"><div v-for="event in detail.events" :key="event.createdAt" class="event-item"><span class="event-dot" /><div><strong>{{ event.message }}</strong><p>{{ event.stage }} · 进度 {{ event.progress }}%</p></div><time>{{ event.createdAt }}</time></div></div></section>
      <aside class="panel task-facts"><div class="panel-header"><div><span class="eyebrow">TASK FACTS</span><h3>任务信息</h3></div></div><dl><div><dt>数据来源</dt><dd>{{ detail.sourceType === 'scrape' ? '链接采集' : 'CSV 导入' }}</dd></div><div><dt>计划评论数</dt><dd>{{ detail.requestedCommentCount || '—' }}</dd></div><div><dt>实际评论数</dt><dd>{{ detail.commentCount }}</dd></div><div><dt>最后更新</dt><dd>{{ detail.updatedAt }}</dd></div></dl><button class="download-link" @click="router.push('/reports')"><FileText :size="17" />前往报告中心</button></aside>
    </div>
    <div v-if="detail.errorMessage" class="error-card"><XCircle :size="21" /><div><strong>{{ detail.errorCode === 'NO_COMMENTS' ? '暂无评论' : '任务执行失败' }}</strong><p>{{ detail.errorMessage }}</p></div><AlertCircle :size="18" /></div>
  </div>
  <div v-else class="error-card"><AlertCircle :size="21" /><div><strong>无法加载任务</strong><p>{{ error || '正在加载任务详情' }}</p></div></div>
</template>

<style scoped>
.context { padding:22px; overflow-wrap:anywhere }
.context h3 { margin:6px 0 }
.context h4 { margin:18px 0 6px; font-size:14px }
.context small { color:var(--muted) }
.context p { white-space:pre-wrap; line-height:1.75; margin:0; font-size:14px; max-height:240px; overflow:auto }
.tags { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px }
.tags span { color:#256652; background:#edf5ef; padding:4px 8px; border-radius:5px; font-size:12px }
</style>
