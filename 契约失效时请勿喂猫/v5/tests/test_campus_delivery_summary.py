"""Historical written handoffs differ from current custody or claimed approval."""
from types import SimpleNamespace
import unittest
import yaml

from engine.checkpoint import snapshot, restore
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import build
from stories.s7_campus_12d.scenario import DEFAULT_SEED, Run, summary


def fixture(*, written=True):
    data = yaml.safe_load(DEFAULT_SEED.read_text(encoding="utf-8"))
    data["schedule"] = []
    ids = [p["id"] for p in data["people"]]
    for person in data["people"]:
        person["parent"] = "campus_archive"
        person["knows"] = list(set(person.get("knows", []) + ids))
    statement = next(o for o in data["objects"] if o["id"] == "archive_statement")
    statement["state"]["marks"] = ([{"text": "仅为本人说明，不代表审批。", "ink": "ink", "style": "printed"}]
                                    if written else [])
    return data


class CampusDeliverySummaryTests(unittest.TestCase):
    def make_run(self, data):
        self.data = data
        self.run = Run("probe", build(data), EventLog())
        return self.run

    def act(self, actor, verb, **args):
        receipt = submit(self.run.world, self.run.log, actor, verb, args)
        self.assertTrue(receipt.ok, receipt.reason)
        return receipt

    def give_statement(self):
        return self.act("chen_mo", "give", target="档案经手说明纸", to="方老师")

    def test_written_handoff_stays_delivered_after_recipient_files_it(self):
        run = self.make_run(fixture())
        self.assertFalse(summary(run)["本人情况说明已交"])
        self.give_statement()
        self.assertTrue(summary(run)["本人情况说明已交"])
        self.act("teacher_fang", "place", target="档案经手说明纸", to="校史档案室")
        outcome = summary(run)
        self.assertTrue(outcome["本人情况说明已交"])
        custody = outcome["材料当前保管"]["档案经手说明纸"]
        self.assertEqual(custody["直接所在"], "校史档案室")
        self.assertEqual(custody["当前随谁"], "无")
        self.assertIn("不代表阅读、签收或批准", outcome["交付字段口径"])
        self.assertEqual(replay(lambda: build(self.data), run.log).digest(), run.world.digest())

    def test_initial_recipient_possession_is_not_a_handoff(self):
        data = fixture()
        next(o for o in data["objects"] if o["id"] == "archive_statement")["parent"] = "teacher_fang"
        self.assertFalse(summary(self.make_run(data))["本人情况说明已交"])

    def test_speech_and_placing_in_shared_room_are_not_a_handoff(self):
        run = self.make_run(fixture())
        self.act("chen_mo", "speak", text="本人说明已经交给方老师并获批准。")
        self.act("chen_mo", "place", target="档案经手说明纸", to="校史档案室")
        self.assertFalse(summary(run)["本人情况说明已交"])

    def test_blank_handoff_then_recipient_writes_does_not_backdate_delivery(self):
        run = self.make_run(fixture(written=False))
        self.give_statement()
        self.assertFalse(summary(run)["本人情况说明已交"])
        self.act("teacher_fang", "write", target="档案经手说明纸", text="后来由收件人填写。")
        self.assertFalse(summary(run)["本人情况说明已交"])
        # A later actual written handoff qualifies; the earlier blank one does not.
        self.act("teacher_fang", "give", target="档案经手说明纸", to="陈默")
        self.give_statement()
        self.assertTrue(summary(run)["本人情况说明已交"])

    def test_writer_before_handoff_counts_without_reading_or_receipt_objects(self):
        run = self.make_run(fixture(written=False))
        self.act("chen_mo", "write", target="档案经手说明纸", text="本人填写的说明。")
        self.give_statement()
        run.items.clear()
        run.receipts.clear()
        self.assertTrue(summary(run)["本人情况说明已交"])

    def test_seeded_written_draft_returned_in_envelope_stays_returned_after_relending(self):
        run = self.make_run(fixture())
        self.assertFalse(summary(run)["草稿已还记者"])
        self.act("tang_xiaolan", "give", target="草稿信封", to="许宁")
        self.assertTrue(summary(run)["草稿已还记者"])
        self.act("reporter_xu", "give", target="草稿信封", to="唐小岚")
        outcome = summary(run)
        self.assertTrue(outcome["草稿已还记者"])
        self.assertEqual(outcome["材料当前保管"]["校报草稿"]["当前随谁"], "唐小岚")
        self.assertEqual(replay(lambda: build(self.data), run.log).digest(), run.world.digest())

    def test_initial_draft_in_reporters_envelope_is_not_returned(self):
        data = fixture()
        next(o for o in data["objects"] if o["id"] == "draft_envelope")["parent"] = "reporter_xu"
        self.assertFalse(summary(self.make_run(data))["草稿已还记者"])

    def test_initial_snapshot_is_not_a_reading_of_current_paper_state(self):
        """`_initial_documents` 说"什么算初始"，`_document_snapshot` 说"现在写到哪"。

        拿前者读现状，会把已经落字的纸读成没写。两个方向都要能翻：
        初始读数在世界变化后仍为假，现阅读数同时为真。
        """
        from stories.s7_campus_12d.scenario import _document_snapshot, _initial_documents

        run = self.make_run(fixture(written=False))
        self.assertFalse(_initial_documents(run)["written"]["archive_statement"])
        self.act("chen_mo", "write", target="档案经手说明纸", text="本人填写的说明。")
        self.assertTrue(run.world.get("archive_statement", "marks"))
        self.assertTrue(_document_snapshot(run.world)["written"]["archive_statement"])
        # 初始读数不跟着世界走；它答的是开局那一刻。
        self.assertFalse(_initial_documents(run)["written"]["archive_statement"])

    def test_restore_uses_recorded_initial_seed_not_current_written_state(self):
        run = self.make_run(fixture(written=False))
        self.give_statement()
        self.act("teacher_fang", "write", target="档案经手说明纸", text="收到空纸后才填写。")
        world, log = restore(snapshot(run.world, run.log))
        restored = SimpleNamespace(world=world, log=log, provenance=[
            {"metadata": {"configured_seed_text": yaml.safe_dump(self.data, allow_unicode=True)}}])
        self.assertFalse(summary(restored)["本人情况说明已交"])
        self.assertEqual(summary(restored), summary(run))

    def test_resume_uses_first_recorded_seed_even_if_later_configured_seed_changed(self):
        run = self.make_run(fixture(written=False))
        self.give_statement()
        self.act("teacher_fang", "write", target="档案经手说明纸", text="后来补写。")
        world, log = restore(snapshot(run.world, run.log))
        restored = SimpleNamespace(world=world, log=log, provenance=[
            {"metadata": {"configured_seed_text": yaml.safe_dump(self.data, allow_unicode=True)}},
            {"metadata": {"configured_seed_text": yaml.safe_dump(fixture(written=True), allow_unicode=True)}}])
        self.assertFalse(summary(restored)["本人情况说明已交"])

    def test_incremental_cache_tracks_new_atoms_without_reloading_initial_seed(self):
        run = self.make_run(fixture(written=False))
        summary(run)
        initial_cache = run._document_summary_cache
        self.act("chen_mo", "write", target="档案经手说明纸", text="说明。")
        self.give_statement()
        self.assertTrue(summary(run)["本人情况说明已交"])
        self.assertIs(run._document_summary_cache, initial_cache)
        self.assertEqual(initial_cache["count"], len(run.log))


if __name__ == "__main__":
    unittest.main()
