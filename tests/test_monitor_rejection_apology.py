import unittest

from bosshunter.executor import monitor


def _messages(hr_text: str) -> list[dict]:
    return [
        {"sender": "me", "text": "您好，我对这个岗位很感兴趣。"},
        {"sender": "hr", "text": hr_text},
    ]


class MonitorRejectionApologyTests(unittest.TestCase):
    def test_delay_apology_is_not_a_rejection(self):
        for text in (
            "对不起，回复晚了。方便发一份简历吗？",
            "对不起让您久等了，我们继续聊聊吧",
            "很遗憾没能及时回复，您的经历挺匹配的",
        ):
            with self.subTest(text=text):
                self.assertFalse(monitor._detect_rejection(_messages(text)))

    def test_no_problem_for_now_is_not_a_rejection(self):
        for text in (
            "暂时没有问题，可以发简历过来看看",
            "暂时没有其他问题了，下一步约个时间聊聊",
        ):
            with self.subTest(text=text):
                self.assertFalse(monitor._detect_rejection(_messages(text)))

    def test_real_rejections_still_detected(self):
        for text in (
            "对不起，这个岗位已经招满了",
            "暂时没有合适的岗位，祝您早日找到满意的工作",
            "很遗憾，您的经历和岗位不太匹配",
            # A benign phrase must not mask a real rejection in the same message.
            "对不起回复晚了，看了简历暂时没有合适岗位",
        ):
            with self.subTest(text=text):
                self.assertTrue(monitor._detect_rejection(_messages(text)))


if __name__ == "__main__":
    unittest.main()
