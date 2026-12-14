"""Local acceptance checks against the running application, with isolated data."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "内测产品"))
from server import App, Handler, ThreadingHTTPServer


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, str(ROOT / "知识库" / "build_kb.py")], check=True)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.app = App(Path(tmp.name) / "demo.sqlite", full=False)
        cls.server.app.config["value_case_directory"] = tmp.name
        cls.addClassCleanup(cls.server.app.services.close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.server.shutdown)

    def api(self, path, data=None):
        body = None if data is None else json.dumps(data).encode()
        request = Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=body,
                          headers={"Content-Type": "application/json",
                                   "Authorization": "Bearer " + getattr(self, "token", "")})
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def setUp(self):
        self.token = self.api("/api/login", {"user": "jack"})["token"]
        self.info = self.api("/api/bootstrap")
        self.sid = self.api("/api/sessions", {})["session"]["id"]

    def tearDown(self):
        self.api("/api/end", {"session_id": self.sid, "outcome": "closed"})

    def scenario(self, name):
        scenario = next(s for s in self.info["scenarios"] if s["id"] == name)
        index = scenario["order_index"]
        if index is not None:
            self.api("/api/bind-order", {"session_id": self.sid, "order_id": self.info["orders"][index]["id"]})
        reply = self.api("/api/chat", {"session_id": self.sid, "text": scenario["prompt"]})["message"]
        self.assertIsNone(reply["prediction"]["confidence"])
        return reply

    def test_demo_assets(self):
        self.assertEqual(self.info["status"]["mode"], "demo")
        self.assertEqual(self.info["status"]["chunk_count"], 57)
        self.assertEqual(len(self.info["orders"]), 24)
        self.assertEqual(len(self.info["scenarios"]), 12)

    def test_shipping(self):
        msg = self.scenario("logistics")
        self.assertIn(self.info["orders"][0]["parcels"][0]["tracking_number"], msg["content"])

    def test_refund(self):
        msg = self.scenario("refund")
        self.assertEqual(msg["intent"], "refund_progress")
        self.assertIn("退款处理中", msg["content"])
        self.assertNotIn("已到账", msg["content"])

    def test_complaint(self):
        self.assertEqual(self.scenario("complaint")["intent"], "transfer_human")

    def test_promotion(self):
        msg = self.scenario("promo")
        self.assertEqual(msg["rag"]["cache_mode"], "bm25")
        self.assertTrue(msg["rag"]["hits"])
        for hit in msg["rag"]["hits"]:
            self.assertEqual(hit["activity_id"], "double11_2026")


if __name__ == "__main__":
    unittest.main()
