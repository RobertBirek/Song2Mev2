import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from song2me.api import create_app
    from song2me.store import Store
except ImportError:
    create_app = None


@unittest.skipIf(create_app is None, "Test wymaga zależności API")
class RiffsApiTest(unittest.TestCase):
    def test_saves_edited_notes_only_for_their_fragment_and_instrument(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = Store(root)
            project = store.reserve("Utwór.wav")
            store.update(project, "ready")
            fragment = store.add_fragment(project, "Riff", 10, 12)
            other = store.add_fragment(project, "Solo", 20, 22)
            base = f"/api/projects/{project}/fragments"
            guitar = f"{base}/{fragment['id']}/riffs/guitar"
            headers = {"X-Song2Me-Request": "1", "Authorization": "Basic c29uZzJtZTpzZWNyZXQ="}
            client = TestClient(create_app(root, "secret"), headers=headers)
            notes = [{"time": 10.1, "duration": 0.3, "pitch": 64, "string": 1, "fret": 0}]
            self.assertEqual(client.put(guitar, json={"notes": notes}, headers=headers).status_code, 204)
            client = TestClient(create_app(root, "secret"), headers=headers)
            self.assertEqual(client.get(guitar).json(), {"notes": notes})
            self.assertIsNone(client.get(f"{base}/{fragment['id']}/riffs/bass").json())
            self.assertIsNone(client.get(f"{base}/{other['id']}/riffs/guitar").json())
            for bad in [{"time": 9}, {"duration": 3}, {"fret": 2}]:
                self.assertEqual(client.put(guitar, json={"notes": [{**notes[0], **bad}]},
                                            headers=headers).status_code, 422)
            overlap = [notes[0], {**notes[0], "time": 10.2}]
            self.assertEqual(client.put(guitar, json={"notes": overlap}, headers=headers).status_code, 422)
            self.assertEqual(client.get(guitar).json(), {"notes": notes})
            self.assertEqual(client.delete(f"{base}/{fragment['id']}", headers=headers).status_code, 204)
            self.assertEqual(client.get(guitar).status_code, 404)
