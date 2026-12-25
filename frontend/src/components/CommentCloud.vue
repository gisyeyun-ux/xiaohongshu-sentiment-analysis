<script setup lang="ts">
import { computed, ref } from 'vue'

type Term = { word: string; count: number }
type Placed = Term & { x: number; y: number; w: number; h: number; size: number; color: string }
const props = defineProps<{ terms: Term[] }>()
const active = ref<Term>()
const colors = ['#c3442e', '#207568', '#343c36', '#a46a21', '#526a84', '#875268']
const layout = computed(() => {
  const ctx = document.createElement('canvas').getContext('2d')!
  const boxes: Placed[] = []
  const max = props.terms[0]?.count || 1
  for (const [i, term] of props.terms.entries()) {
    let size = Math.round(17 + 49 * Math.sqrt(term.count / max))
    if (max === 1) size = 30
    ctx.font = 'bold ' + size + 'px "Microsoft YaHei", sans-serif'
    const initialSize = size
    const width = ctx.measureText(term.word).width
    size = Math.min(size, Math.floor(size * 360 / Math.max(1, width)))
    const w = Math.ceil(width * size / initialSize) + 12
    const h = size + 8
    for (let t = 0; t < 3800; t++) {
      const a = t * 0.106 + i * 2.4
      const x = 300 + Math.cos(a) * t * 0.104
      const y = 140 + Math.sin(a) * t * 0.051
      if (x < w/2 || x > 600-w/2 || y < h/2 || y > 280-h/2) continue
      if (boxes.some(b => Math.abs(x-b.x)*2 < w+b.w && Math.abs(y-b.y)*2 < h+b.h)) continue
      boxes.push({ ...term, x, y, w, h, size, color: colors[i % colors.length] })
      break
    }
  }
  return boxes
})
</script>

<template>
  <div v-if="layout.length" class="cloud">
    <svg viewBox="0 0 600 280" aria-label="关键词按提及评论数排列">
      <text v-for="term in layout" :key="term.word" :x="term.x" :y="term.y"
        :font-size="term.size" :fill="term.color" text-anchor="middle" dy=".35em"
        tabindex="0" :aria-label="term.word + '，' + term.count + ' 条评论提及'"
        @mouseenter="active = term" @mouseleave="active = undefined"
        @focus="active = term" @blur="active = undefined" @click="active = term">
        {{ term.word }}
      </text>
    </svg>
    <p aria-live="polite"><b>{{ (active || layout[0]).word }}</b> · {{ (active || layout[0]).count }} 条评论提及</p>
  </div>
  <p v-else>暂无可展示的关键词</p>
</template>

<style scoped>
.cloud { padding: 6px 16px 0 }
svg { display:block; width:100%; height:246px }
text { font-family:"Microsoft YaHei", sans-serif; font-weight:700; cursor: pointer }
text:hover, text:focus { text-decoration:underline; text-underline-offset:4px }
p { text-align:center; font-size:13px; color:#65675f; padding:8px 0 16px }
b { color:#207568 }
@media(max-width:560px) { svg { height:auto } }
</style>
