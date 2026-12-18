"""附件回归，使用临时档案、合成的检验单和内存文件。"""

import io
import json
import secrets
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
import app

TEXT = "检测日期 2025-10-11\n糖化血红蛋白 6.2 % 4.0-6.0\n空腹血糖 5.3 mmol/L 3.9-6.1"
URL = "/api/personal/"


class Attachments(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "demo.sqlite"
        settings = patch.dict(
            app.app.config, TESTING=True, HEALTH_DB=str(self.db), PERSONAL_MODEL=lambda: None
        )
        settings.start()
        self.addCleanup(settings.stop)
        self.c = app.app.test_client()
        self.login()
        self.configure(True)

    def login(self):
        res = self.c.post(
            "/api/profile",
            json=dict(action="create", name=secrets.token_hex(6), password=secrets.token_hex(12)),
        )
        self.c.environ_base["HTTP_X_HEALTH_VIEW"] = res.headers["X-Health-View"]

    def configure(self, enabled):
        self.assertTrue(
            self.c.post(
                URL + "settings",
                json=dict(mode="local", archive=enabled, learn=False, follow=False, confirmed=True),
            ).json["success"]
        )

    def upload(self, *files, **kwargs):
        return self.c.post(
            URL + "attachments",
            data=dict(
                files=[(io.BytesIO(data), name) for name, data in files],
                body=json.dumps(dict(mode="local", **kwargs)),
            ),
        )

    def send(self, text=TEXT, **kwargs):
        res = self.upload(("report.txt", text.encode()), **kwargs)
        self.assertEqual(res.status_code, 200, res.json)
        return res.json

    def records(self):
        return self.c.get("/api/records").json["records"]

    def test_archive_undo_and_isolation(self):
        row = dict(code="HBA1C", date="2024-05-08", value="5.8", unit="%")
        self.c.post("/api/records", json=dict(records=[row], confirmed=True))
        result = self.send()
        report = result["reports"][0]
        self.assertEqual(report["rows"][0]["flag"], "偏高")
        self.assertIn("+0.4 个百分点", report["rows"][0]["change"])
        self.assertNotIn(TEXT.encode(), self.db.read_bytes())
        self.assertEqual(len(self.records()), 3)
        self.assertIn("未重复", self.send()["reports"][0]["notice"])
        self.assertEqual(len(self.records()), 3)
        did = report["id"]
        path = URL + "original/" + did
        self.assertEqual(self.c.get(path).data, TEXT.encode())
        original = self.c
        self.c = app.app.test_client()
        self.login()
        self.assertEqual(self.c.get(path).status_code, 404)
        self.c = original
        changed = self.records()[0]
        self.c.put("/api/records/" + changed["id"], json=dict(record=changed, confirmed=True))
        self.assertTrue(
            self.c.post(URL + "library", json=dict(confirmed=True, id=did, action="delete")).json["success"]
        )
        self.assertEqual(self.c.get(path).status_code, 404)
        self.assertEqual(len(self.records()), 2)

    def test_ambiguous_and_missing_date(self):
        self.send("糖化血红蛋白 6.2 %")
        self.send(TEXT + "\n采样日期 2025-08-21")
        self.send("采样日期 2025-01-01\nALT 31 U/L\nALT 60 U/L")
        self.assertFalse(self.records())

    def test_permissions(self):
        self.configure(False)
        self.assertNotIn("id", self.send()["reports"][0])
        self.configure(True)
        self.assertTrue(self.send("姓名：示范者\n" + TEXT)["reports"][0]["protected"])
        self.send(question="不要保存")
        self.send(question="请帮我看看我妈妈的报告")
        self.send(scope=["records"])
        self.assertFalse(self.records())
        self.assertFalse(self.c.get(URL + "library").json["items"])

    def test_ocr_and_batch(self):
        def ocr(*args, **kwargs):
            return dict(success=True, text=TEXT, line_confidence=[0.93, 0.99, 0.99])

        with patch.dict(app.app.config, CHAT_OCR=ocr):
            result = self.upload(("a.png", b"fake"), ("b.csv", b"ALT,41,U/L,0-40"))
        self.assertEqual(len(result.json["reports"]), 2)
        self.assertFalse(result.json["reports"][0]["rows"][0]["verified"])
        self.assertEqual(result.json["reports"][1]["rows"][0]["flag"], "偏高")
        self.assertFalse(self.records())
        self.assertEqual(self.upload(("a.txt", TEXT.encode()), ("b.exe", b"xx")).status_code, 400)
        self.assertFalse(self.records())

    def test_lab_panel(self):
        rows = self.send(
            "检查日期 2025-08-21\n25-羟维生素D 28 ng/mL 20-50\nFT4 12.0 pmol/L 9-19\nMCV 92 fL 80-100\n白蛋白 45 g/L 40-55"
        )["reports"][0]["rows"]
        self.assertEqual([r["code"] for r in rows], ["VITD", "FT4", "MCV", "ALB"])

    def test_draft_stays_in_conversation(self):
        self.send()
        self.send(TEXT.replace("10-11", "11-11"))
        ids = [r["id"] for r in self.records() if r["code"] == "FPG"]
        view = self.c.environ_base["HTTP_X_HEALTH_VIEW"]
        page = self.c.post("/api/records/draft", data=dict(view=view, rid=ids)).get_data(as_text=True)
        self.assertIn('data-comparison="请对比', page)
        self.assertNotIn("init-panel", page)

    def test_office_documents(self):
        from zipfile import ZipFile

        def office(path, content):
            out = io.BytesIO()
            with ZipFile(out, "w") as z:
                z.writestr(path, content)
            return out.getvalue()

        docx = office(
            "word/document.xml", '<document xmlns="urn:demo"><body><p><t>ALT 48 U/L</t></p></body></document>'
        )
        xlsx = office(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="urn:demo"><sheetData><row><c><v>ALT</v></c><c><v>29</v></c><c><v>U/L</v></c></row></sheetData></worksheet>',
        )
        result = self.upload(("a.docx", docx), ("b.xlsx", xlsx))
        self.assertEqual([d["rows"][0]["value"] for d in result.json["reports"]], ["48", "29"])

    def test_pdf(self):
        import fitz

        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((70, 70), "ALT 42 U/L 0-40")
            result = self.upload(("a.pdf", doc.tobytes()))
        self.assertEqual(result.json["reports"][0]["rows"][0]["value"], "42")

    def test_medication(self):
        result = self.send("华法林\n布洛芬")
        self.assertIn("布洛芬", result["answer"])
        self.assertTrue(result["references"])
        self.assertFalse(self.c.get(URL + "library").json["items"])

    def test_protected_never_sent(self):
        with patch.dict(app.app.config, PERSONAL_MODEL=lambda: lambda *a: self.fail("不应调用模型")):
            self.c.post(
                URL + "settings",
                json=dict(mode="private", archive=True, learn=False, follow=False, confirmed=True),
            )
            result = self.c.post(
                URL + "attachments",
                data=dict(
                    body=json.dumps({"mode": "private"}),
                    files=(io.BytesIO(("姓名：测试\n" + TEXT).encode()), "a.txt"),
                ),
            )
        self.assertTrue(result.json["reports"][0]["protected"])
        self.assertFalse(self.records())
