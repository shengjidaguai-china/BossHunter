import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { formatActivityTime } from '@/lib/serverTimestamp'
import type { HistoryItem } from '@/hooks/useDashboard'

interface RecentActivityProps {
  data: HistoryItem[]
}

const ACTION_LABELS: Record<string, string> = {
  scrape: '采集',
  scored: '评分',
  sent: '发送',
  manual_sent: '手动已发送',
  replied: '回复',
  hr_reply_detected: 'HR 消息',
  auto_replied: '自动回复',
  error: '错误',
  approved: '确认',
  filtered: '过滤',
  resume_sent: '简历',
}

export function RecentActivity({ data }: RecentActivityProps) {
  if (!data.length) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="font-black text-foreground">最近活动</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted">暂无活动记录</p>
        </CardContent>
      </Card>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="font-black text-foreground">最近活动</CardTitle>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        <div className="space-y-2">
          {data.slice(0, 3).map(item => (
            <div key={item.id} className="flex items-start gap-2">
              <div className="w-1.5 h-1.5 rounded-full bg-primary mt-2 shrink-0" />
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-0.5">
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  <Badge variant={item.action as any} className="text-[10px] px-1.5 py-0">
                    {ACTION_LABELS[item.action] || item.action}
                  </Badge>
                  <span className="text-xs font-bold text-foreground truncate">
                    {item.company} · {item.title}
                  </span>
                </div>
                <time className="shrink-0 text-[11px] text-muted" dateTime={item.created_at}>{formatActivityTime(item.created_at)}</time>
              </div>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}
