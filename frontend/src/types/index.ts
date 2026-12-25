export type TaskStatus = 'pending' | 'waiting_login' | 'scraping' | 'analyzing' | 'reporting' | 'completed' | 'failed' | 'cancelled'

export interface TaskSummary {
  id: string
  sourceType: 'scrape' | 'csv_import'
  sourceName: string
  status: TaskStatus
  progress: number
  commentCount: number
  errorMessage: string | null
  createdAt: string
  updatedAt: string
}

export interface CommentItem {
  id: number
  username: string
  content: string
  publishedAtText: string
  region: string
  likeCount: number
  sentiment: 'positive' | 'negative' | 'neutral' | 'irrelevant' | 'pending'
}

export interface AnalysisResult {
  statistics: {
    commentCount: number
    userCount: number
    totalLikes: number
    averageLikes: number
    maxLikes: number
    averageCommentLength: number
    maxCommentLength: number
    minCommentLength: number
  }
  sentiment: null | {
    irrelevantCount: number
    relevantCount: number
    positiveCount: number
    negativeCount: number
    neutralCount: number
    positiveRatio: number | null
    negativeRatio: number | null
    neutralRatio: number | null
  }
  keywords: Array<{ word: string; weight: number }>
  hotComments: CommentItem[]
  activeUsers: Array<{ username: string; commentCount: number }>
  wordCloud: Array<{ word: string; count: number }>
  timeUnit: string
  unknownTimeCount: number
  timeDistribution: Record<string, number>
}

export interface TaskEvent {
  stage: string
  message: string
  progress: number
  createdAt: string
}

export interface TaskDetail extends TaskSummary {
  noteId?: string
  productInfo?: string
  note?: { title: string; body: string; tags: string[] } | null
  errorCode?: string | null
  sourceUrl?: string
  requestedCommentCount?: number
  events?: TaskEvent[]
}

export interface PaginatedResult<T> {
  items: T[]
  page: number
  pageSize: number
  total: number
}
