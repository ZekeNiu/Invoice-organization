import copy
import logging
import tempfile
import unittest
import zipfile
from email.message import EmailMessage
from pathlib import Path

import organize


def make_app(base_dir: Path) -> organize.App:
    cfg = copy.deepcopy(organize.DEFAULT_CONFIG)
    cfg["base_dir"] = str(base_dir)
    cfg["email"] = ""
    return organize.App(
        cfg=cfg,
        base_dir=base_dir,
        state_path=base_dir / "state.json",
        log_path=base_dir / "log.txt",
        state={"version": 2, "mail": {}, "hashes": {}, "messages": {}},
        logger=logging.getLogger("test_invoice_organizer"),
    )


def write_fake_ofd(path: Path, text: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Doc_0/Document.xml", f"<ofd><text>{text}</text></ofd>")


class OrganizerTests(unittest.TestCase):
    def test_email_body_can_classify_invoice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            msg = EmailMessage()
            msg["Subject"] = "电子发票通知"
            msg["From"] = "东方航空 <noreply@example.com>"
            msg.set_content("项目名称 *交通运输服务*国内航空 旅客运输服务 航班号1:MU6358 日期1:2026-06-22 航段1:HET-PVG")

            context = organize.email_context_text(msg, "电子发票通知")
            analysis = organize.analyze_content(app, "invoice.pdf", "", context_text=context)

            self.assertEqual(analysis.category, "机票")
            self.assertEqual(analysis.folder, "交通/机票")
            self.assertEqual(organize.best_business_date(analysis), "20260622")

    def test_flight_and_charging_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            flight_text = "项目名称 *交通运输服务*国内航空 旅客运输服务 客票号:781-1 航班号1:MU6358 日期1:2026-06-22 航段1:HET-PVG"
            charge_text = "项目名称 *经营租赁*充电服务 云快充 特来电 星星充电 交易日期2026年06月20日"

            flight = organize.analyze_content(app, "机票.pdf", flight_text)
            charge = organize.analyze_content(app, "充电发票.pdf", charge_text)

            self.assertEqual(flight.folder, "交通/机票")
            self.assertEqual(charge.category, "加油充电")
            self.assertEqual(charge.folder, "交通/加油充电")
            self.assertNotEqual(charge.category, "打车")

    def test_business_date_prefers_trip_date_over_ofd_template_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Path(tmp))
            text = "2022-03-17 Doc_0/Document.xml 开票日期:2026年06月29日 北京南站 上海虹桥站 G14 2026年06月26日 11:00开 中国铁路"
            analysis = organize.analyze_content(app, "99990000111122223333.ofd", text)

            self.assertEqual(analysis.category, "高铁")
            self.assertEqual(organize.best_business_date(analysis), "20260626")

    def test_zip_group_shares_ofd_context_with_unreadable_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = make_app(base)
            project = base / "20260626项目"
            project.mkdir()
            zip_path = project / "rail.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("99990000111122223333.pdf", b"not a real pdf")
                with tempfile.TemporaryDirectory() as ofd_tmp:
                    ofd_path = Path(ofd_tmp) / "99990000111122223333.ofd"
                    write_fake_ofd(ofd_path, "中国铁路 乘车日期2026年06月26日 北京南站 上海虹桥站 G14 二等座")
                    zf.write(ofd_path, "99990000111122223333.ofd")

            organize.process_single_file(app, zip_path, project)

            rail_dir = project / "交通" / "高铁"
            self.assertTrue(any(p.suffix.lower() == ".pdf" for p in rail_dir.iterdir()))
            self.assertTrue(any(p.suffix.lower() == ".ofd" for p in rail_dir.iterdir()))

    def test_local_scan_is_conservative_and_retries_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = make_app(base)
            project = base / "20260601项目"
            manual = project / "去程车票"
            pending = project / "待确认"
            original = project / "原始压缩包"
            manual.mkdir(parents=True)
            pending.mkdir()
            original.mkdir()
            (manual / "人工保留.pdf").write_bytes(b"not a real pdf")
            (pending / "机票.pdf").write_bytes(b"not a real pdf")
            with zipfile.ZipFile(original / "原始.zip", "w") as zf:
                zf.writestr("x.pdf", b"not a real pdf")

            organize.scan_local_folders(app)

            self.assertTrue((manual / "人工保留.pdf").exists())
            self.assertTrue((original / "原始.zip").exists())
            self.assertTrue((project / "交通" / "机票" / "机票.pdf").exists())

    def test_preview_execute_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = make_app(base)
            project = base / "20260622项目"
            project.mkdir()
            source = project / "机票.pdf"
            source.write_bytes(b"not a real pdf")

            plan = organize.build_plan(app)
            self.assertEqual(len(plan["items"]), 1)
            self.assertTrue(source.exists())
            self.assertIn("交通/机票", plan["items"][0]["target_folder"])

            run = organize.execute_plan(app, plan)
            self.assertEqual(run["actions"][0]["status"], "done")
            target = Path(run["actions"][0]["target_path"])
            self.assertTrue(target.exists())
            self.assertFalse(source.exists())

            report = organize.rollback_run(run)
            self.assertEqual(report["actions"][0]["status"], "done")
            self.assertTrue(source.exists())
            self.assertFalse(target.exists())

    def test_invoice_fields_build_invoice_key(self) -> None:
        text = "发票号码:88880000111122223333 开票日期:2026年06月23日 价税合计（小写）¥960.00 销售方信息 名称:示例航空公司"
        fields = organize.extract_invoice_fields(text)
        key = organize.build_invoice_key(fields)

        self.assertEqual(fields["invoice_number"], "88880000111122223333")
        self.assertEqual(fields["invoice_date"], "20260623")
        self.assertIn("960.00", key)


if __name__ == "__main__":
    unittest.main()
