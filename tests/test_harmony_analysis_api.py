import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
    from song2me.api import create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class HarmonyAnalysisApiTest(unittest.TestCase):
    def test_analysis_uses_the_worker_and_never_replaces_saved_harmony(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "ready")
            queued_separation = store.reserve("Inny utwór.wav")
            store.update(queued_separation, "queued")
            path = f"/api/projects/{project}/harmony"
            headers = {"X-Song2Me-Request": "1", "Authorization": "Basic c29uZzJtZTpzZWNyZXQ="}
            with patch.dict("os.environ", {"SONG2ME_EXTENDED_HARMONY": "0"}):
                disabled = TestClient(create_app(root, "secret"), headers=headers)
            self.assertFalse(disabled.get(path + "/analysis").json()["available"])
            self.assertEqual(disabled.post(path + "/analysis").status_code, 503)
            with patch.dict("os.environ", {"SONG2ME_EXTENDED_HARMONY": "1"}):
                client = TestClient(create_app(root, "secret"), headers=headers)
            self.assertEqual(client.get(path + "/analysis").status_code, 200)
            self.assertEqual(client.get(path + "/analysis").json()["status"], "none")
            saved = '{"key":"Am","uncertain":false,"changes":[{"time":0,"chord":"Am"}]}'
            store.save_harmony(project, saved)
            self.assertEqual(client.post(path + "/analysis").status_code, 202)
            self.assertEqual(client.post(path + "/analysis").status_code, 409)
            self.assertEqual(client.delete(f"/api/projects/{project}").status_code, 409)
            self.assertIsNone(store.claim_harmony())
            self.assertEqual(store.claim(), queued_separation)
            store.update(queued_separation, "ready")
            self.assertEqual(store.claim_harmony(), project)
            store.finish_harmony(project, "ready", result='[{"time":0,"chord":"Am7"}]')
            self.assertEqual(client.get(path + "/analysis").json()["result"], [{"time": 0, "chord": "Am7"}])
            self.assertEqual(client.get(path).json()["changes"], [{"time": 0, "chord": "Am"}])
            self.assertEqual(client.post(path + "/analysis").status_code, 202)
            self.assertEqual(store.claim_harmony(), project)
            store.interrupt_harmony_jobs()
            self.assertEqual(client.get(path + "/analysis").json()["status"], "failed")
