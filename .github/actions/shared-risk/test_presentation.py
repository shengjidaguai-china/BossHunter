"""Use the same isolated TypeScript parser as the workflow for TSX fixtures."""

import unittest
from unittest.mock import patch

import review
from test_review import risky


class TextTest(unittest.TestCase):
    def test_help_preserves_defaults_and_sensitive_commands(self):
        old = '@click.option("--limit", default=1, help="最多抓取岗位数")\ndef scrape(): pass\n'
        new = old.replace("最多抓取岗位数", "抓取上限")
        self.assertFalse(risky(review.CLI, old, new))
        for edit in (new.replace("default=1", "default=2"), new.replace('"抓取上限"', 'get_secret()')):
            self.assertTrue(risky(review.CLI, old, edit))
        self.assertTrue(risky(review.CLI, old.replace('scrape', 'send'), new.replace('scrape', 'send')))

    def test_mode_names_preserve_keys_and_confirmation(self):
        old = 'MODE_LABELS = {"score": "评分", "deliver": "确认投递"}\n'
        new = old.replace("评分", "AI 评分")
        self.assertFalse(risky(review.TASKS, old, new))
        for edit in (new.replace("score", "send"), new.replace("确认投递", "查看"), new + "run()\n"):
            self.assertTrue(risky(review.TASKS, old, edit))

    def test_preflight_copy_cannot_change_outcome_or_action(self):
        old = 'def check_browser_connection():\n    return _check("id", "检查", "error", "失败", "重试", "browser")\n'
        new = old.replace("失败", "简历附件检查失败")
        self.assertFalse(risky(review.PREFLIGHT, old, new))
        for edit in (new.replace("error", "pass"), new.replace('"browser"', '"send"'),
                     new.replace('"重试"', 'read_key()')):
            self.assertTrue(risky(review.PREFLIGHT, old, edit))

    def test_notice_can_mention_sensitive_words(self):
        old = "setNotice('简历附件')\n"
        self.assertFalse(risky(review.DASHBOARD, old, "setNotice('未找到简历附件')\n"))
        self.assertTrue(risky(review.DASHBOARD, old, "setNotice('简历附件' + api_key)\n"))


PLAIN = (
    "const table = <tbody>{jobs.map(job => <tr key={job.id}><td>{job.status}</td><td>{job.deleted_at || '-'}</td>"
    "<td><Button onClick={() => onPermanentDelete([job.id])}>永久删除</Button></td></tr>)}</tbody>\n"
)
LOCALIZED = """import { formatActivityTime } from '@/lib/serverTimestamp'
import { getStatusLabel } from '@/lib/status'
const table = <tbody>{jobs.map(job => {
  const deletedTime = formatActivityTime(job.deleted_at)
  return (
    <tr key={job.id}>
      <td>{getStatusLabel(job.status)}</td>
      <td title={job.deleted_at || undefined}>{deletedTime || job.deleted_at || '-'}</td>
      <td><Button onClick={() => onPermanentDelete([job.id])}>永久删除</Button></td>
    </tr>
  )
})}</tbody>
"""


class PanelTest(unittest.TestCase):
    def test_display_only(self):
        for path, old, new in (
            (review.DASHBOARD, '<h2 className="text-lg">今日行动</h2>', '<h2 className="text-xl">今日求职行动</h2>'),
            (review.RECYCLE, '<th>删除时间</th>', '<th>删除时间（本地）</th>'),
            (review.RESUME, '<label>简历</label>', '<label>简历文件</label>'),
            (review.WINDOWS, '<p className="text-sm">按本机时间</p>', '<p className="text-base">按本机时间</p>'),
        ):
            with self.subTest(path=path):
                self.assertFalse(risky(path, old, new))

    def test_empty_state_caption_keeps_structure_and_events(self):
        old = '<tbody><tr><td colSpan={6} className="text-sm">回收站为空</td></tr></tbody>'
        new = old.replace("回收站为空", "暂无已删除岗位")
        self.assertFalse(risky(review.RECYCLE, old, new))
        self.assertTrue(risky(review.RECYCLE, old, new.replace("{6}", "{5}")))
        self.assertTrue(risky(review.RECYCLE, old, new.replace("{6}", "{refresh()}")))
        self.assertFalse(risky(review.RECYCLE, '<div>加载中</div>', '<div>正在读取回收站</div>'))
        self.assertTrue(risky(review.RECYCLE, '<div onClick={remove}>删除</div>', '<div onClick={remove}>查看</div>'))

    def test_mixed_behavior_and_unrecognized_changes(self):
        old = '<div><h2 className="text-lg">标题</h2><Button onClick={confirm}>确认</Button></div>'
        for edit in ('<h2 hidden>标题</h2>', '<h2>{send()}</h2>', '<h2 className="opacity-0">标题</h2>',
                     '<h2>标题', '<h2 onClick={send}>标题</h2>'):
            self.assertTrue(risky(review.RECYCLE, old, old.replace('<h2 className="text-lg">标题</h2>', edit)))
        new = old.replace('标题', '新标题')
        for edit in (new.replace('confirm', 'send'), new.replace('确认', '取消')):
            self.assertTrue(risky(review.RECYCLE, old, edit))
        for path, before in (
            (review.RESUME, '<label onClick={upload}>上传</label>'),
            (review.WINDOWS, '<p role="alert">未设置</p>'),
            (review.WINDOWS, '<p>窗口之间暂停发送</p>'),
            (review.DASHBOARD, '<Button><span>确认投递</span></Button>'),
        ):
            self.assertTrue(risky(path, before, before.replace('>', '>查看', 1)))

    def test_local_time_and_status_retain_actions_and_data(self):
        self.assertFalse(risky(review.RECYCLE, PLAIN, LOCALIZED))
        for original, change in (
            ('[job.id]', 'selectedIds'), ('永久删除', '恢复'), ('@/lib/status', '@/untrusted'),
            ('job.status', 'job.resume'), ('job.deleted_at', 'send()'), ('return (', 'onRestore(); return ('),
        ):
            with self.subTest(change=change):
                self.assertTrue(risky(review.RECYCLE, PLAIN, LOCALIZED.replace(original, change)))

    def test_parser_is_isolated_and_failure_stops_check(self):
        with patch.dict(review.os.environ, {"GH_TOKEN": "unused", "NODE_OPTIONS": "unused"}):
            with patch.object(review.subprocess, "run") as run:
                run.return_value.returncode = 1
                with self.assertRaises(RuntimeError):
                    risky(review.RECYCLE, PLAIN, LOCALIZED)
                env = run.call_args.kwargs["env"]
                self.assertNotIn("GH_TOKEN", env)
                self.assertNotIn("NODE_OPTIONS", env)

    def test_formatters_must_come_from_base(self):
        def git(*args):
            if args[0] == "merge-base":
                return "base"
            if "--name-only" in args:
                return review.FRONTEND + "lib/status.ts\n"
            return "@@ -1 +1 @@\n" if args[-1] == review.RECYCLE else ""

        with patch.object(review, "git", git):
            self.assertEqual(list(review.review_files("base", "head")), [review.RECYCLE])
