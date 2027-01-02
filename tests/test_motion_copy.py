"""FrameMind 的纯文案动作保留回归。项目环境中运行，无模型与引擎调用。"""
import unittest
from storyboard_analyzer.code_video.translator import translate_raw_copy_with_source_plan

RAW = """# 再睡五分钟
闹钟也想再睡五分钟。｜画面：先看按钮，再把手往回收。
它按下了贪睡键。｜画面：指尖按到按钮，数字保持清晰。
[静默 1.5s]｜画面：回弹后停在原位。"""

class MotionCopyContract(unittest.TestCase):
    def setUp(self):
        self.brief, self.script, self.plan = translate_raw_copy_with_source_plan(
            RAW, style_id='rubberhose', workflow_mode='explainer'
        )

    def test_narration_and_timing(self):
        lines = self.script['lines']
        self.assertEqual([x['id'] for x in lines], ['shot_01', 'shot_02', 'shot_03'])
        self.assertEqual([x.get('text', '') for x in lines],
                         ['闹钟也想再睡五分钟。', '它按下了贪睡键。', ''])
        self.assertEqual(lines[2]['silence'], 1.5)
        self.assertIn('指尖按到按钮，数字保持清晰。', self.brief)
        self.assertEqual([s.line_id for s in self.plan.shots], [x['id'] for x in lines])

    def test_keep_spoken_shot_visual_action(self):
        self.assertEqual(self.plan.shots[0].visual_action, '先看按钮，再把手往回收。')
        self.assertEqual(self.plan.shots[1].visual_action, '指尖按到按钮，数字保持清晰。')

    def test_keep_silent_shot_visual_action(self):
        self.assertTrue(self.plan.shots[2].is_silent)
        self.assertEqual(self.plan.shots[2].visual_action, '回弹后停在原位。')

if __name__ == '__main__':
    unittest.main()
