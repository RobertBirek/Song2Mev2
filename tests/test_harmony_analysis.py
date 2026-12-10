import unittest


class HarmonyAnalysisTest(unittest.TestCase):
    def test_keeps_supported_chords_on_the_original_timeline(self):
        from song2me.harmony_analysis import chord_changes

        intervals = [
            {"start_time": 0.02, "end_time": 1.0, "chord": "Db:maj7/3"},
            {"start_time": 1, "end_time": 2, "chord": "C#:maj7"},
            {"start_time": 2, "end_time": 2.5, "chord": "G:7(*5)"},
            {"start_time": 2.5, "end_time": 3, "chord": "C:hdim7"},
            {"start_time": 3, "end_time": 4.01, "chord": "D:min7/1"},
            {"start_time": 4.01, "end_time": 4.02, "chord": "N"},
        ]
        self.assertEqual(chord_changes(intervals, 4), [
            {"time": 0.02, "chord": "C#maj7"},
            {"time": 2, "chord": "G7"},
            {"time": 2.5, "chord": ""},
            {"time": 3, "chord": "Dm7"},
        ])
