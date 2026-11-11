"""Physical current custody cannot erase successful direct transfer history."""
from __future__ import annotations
import copy
from types import SimpleNamespace
import unittest
import library
from engine.checkpoint import restore, snapshot
from engine.events import EventLog, replay
from engine.rules import submit
from engine.seed import load
from stories.s6_parcel_station.scenario import DEFAULT_SEED, Run, play, summary


class ParcelCustodySummaryTests(unittest.TestCase):
    def found(self):
        return play('a')

    def action(self,run,actor,verb,**args):
        receipt=submit(run.world,run.log,actor,verb,args)
        self.assertTrue(receipt.ok,receipt.reason)
        return receipt

    def test_nested_scarf_in_carried_package_is_not_claimed_as_directly_taken(self):
        run=self.found();facts=summary(run)
        self.assertEqual(facts['长包所在'],'周岚')
        self.assertEqual(facts['围巾当前所在'],'长包')
        self.assertEqual(facts['围巾当前随谁'],'周岚')
        self.assertTrue(facts['围巾当前在长包内'])
        self.assertTrue(facts['长包曾直接到顾客手中'])
        self.assertFalse(facts['围巾曾直接到顾客手中'])
        self.assertFalse(facts['围巾曾由顾客拿取'])
        self.assertIn('仍在长包内',facts['结局'])
        self.assertNotIn('已取出',facts['结局'])

    def test_empty_wrapper_return_does_not_erase_real_delivery_and_customer_scarf(self):
        run=self.found()
        self.action(run,'parcel_customer','take',target='旧围巾')
        self.action(run,'parcel_customer','give',target='长包',to='陈站长')
        facts=summary(run)
        self.assertEqual(facts['长包所在'],'陈站长')
        self.assertEqual(facts['长包包装当前随谁'],'陈站长')
        self.assertEqual(facts['围巾当前所在'],'周岚')
        self.assertEqual(facts['围巾当前随谁'],'周岚')
        self.assertFalse(facts['围巾当前在长包内'])
        self.assertTrue(facts['长包曾直接到顾客手中'])
        self.assertTrue(facts['围巾曾直接到顾客手中'])
        self.assertTrue(facts['围巾曾由顾客拿取'])
        self.assertNotIn('未交还',facts['结局'])
        self.assertNotIn('弄丢',facts['结局'])
        self.assertNotIn('失信',facts['结局'])
        self.assertNotIn('借回查标签',facts['结局'],'the reason for a transfer cannot be inferred from its move atom')
        self.assertEqual(replay(lambda:load(DEFAULT_SEED),run.log).digest(),run.world.digest())

    def test_returning_scarf_inside_package_updates_only_current_custody(self):
        run=self.found()
        self.action(run,'parcel_customer','take',target='旧围巾')
        previous=summary(run)
        self.action(run,'parcel_customer','place',target='旧围巾',to='长包')
        self.action(run,'parcel_customer','give',target='长包',to='陈站长')
        facts=summary(run)
        self.assertEqual(facts['围巾当前所在'],'长包')
        self.assertEqual(facts['围巾当前随谁'],'陈站长')
        self.assertTrue(facts['围巾当前在长包内'])
        for key in ('长包曾直接到顾客手中','围巾曾直接到顾客手中','围巾曾由顾客拿取'):
            self.assertTrue(previous[key]);self.assertTrue(facts[key])
        self.assertIn('仍在长包内，当前随陈站长',facts['结局'])
        self.assertEqual(replay(lambda:load(DEFAULT_SEED),run.log).digest(),run.world.digest())

    def test_speech_or_written_claim_and_colocation_do_not_count_as_moves(self):
        w=load(DEFAULT_SEED);run=Run('not-delivered',w,EventLog())
        self.action(run,'parcel_customer','speak',text='长包围巾我都拿到了，赔付也收下了。')
        self.action(run,'parcel_customer','move',target='快递站')
        self.action(run,'parcel_customer','take',target='柜台签字笔')
        self.action(run,'parcel_customer','sign',target='查件登记',text='我已收到长包、围巾及赔付款。')
        facts=summary(run)
        self.assertFalse(facts['长包曾直接到顾客手中'])
        self.assertFalse(facts['围巾曾直接到顾客手中'])
        self.assertFalse(facts['围巾曾由顾客拿取'])
        self.assertFalse(facts['赔付已交付'])
        self.assertEqual(facts['围巾当前随谁'],'无')
        self.assertEqual(facts['围巾当前所在'],'长包')
        self.assertEqual(w.container('missing_parcel'),'returns_cabinet')

    def test_scarf_hand_over_is_not_the_same_action_as_customer_taking_it(self):
        run=self.found()
        self.action(run,'parcel_customer','give',target='长包',to='陈站长')
        self.action(run,'station_owner','take',target='旧围巾')
        self.action(run,'station_owner','give',target='旧围巾',to='周岚')
        facts=summary(run)
        self.assertTrue(facts['围巾曾直接到顾客手中'])
        self.assertFalse(facts['围巾曾由顾客拿取'])
        self.assertEqual(facts['围巾当前随谁'],'周岚')
        self.assertEqual(replay(lambda:load(DEFAULT_SEED),run.log).digest(),run.world.digest())

    def test_compensation_route_still_differs_without_automatic_forgiveness_or_blame(self):
        found=summary(play('a'));paid=summary(play('b'))
        self.assertNotEqual(found['结局'],paid['结局'])
        self.assertFalse(found['赔付已交付'])
        self.assertTrue(paid['赔付已交付'])
        self.assertEqual(paid['赔付现金当前随谁'],'周岚')
        self.assertFalse(paid['长包曾直接到顾客手中'])
        self.assertFalse(paid['围巾曾直接到顾客手中'])
        self.assertEqual(paid['围巾当前随谁'],'无')
        for result in (found,paid):
            for invented in ('原谅','失信','认领','责任已确认','租金已兑现'):
                self.assertNotIn(invented,result['结局'])

    def test_cash_return_changes_current_holder_without_erasing_actual_payment_record(self):
        run=play('b')
        self.action(run,'parcel_customer','give',target='赔付现金',to='陈站长')
        facts=summary(run)
        self.assertTrue(facts['赔付已交付'])
        self.assertEqual(facts['赔付现金当前随谁'],'陈站长')
        self.assertIn('本局现金曾直接到周岚手中',facts['结局'])
        self.assertEqual(replay(lambda:load(DEFAULT_SEED),run.log).digest(),run.world.digest())

    def test_checkpoint_and_replayed_ledger_need_no_receipts_or_story_items(self):
        run=self.found()
        self.action(run,'parcel_customer','take',target='旧围巾')
        self.action(run,'parcel_customer','give',target='长包',to='陈站长')
        before=run.world.digest();ledger=copy.deepcopy(run.log.to_json())
        expected=summary(run)
        w,log=restore(snapshot(run.world,run.log))
        bare=SimpleNamespace(world=w,log=log)
        self.assertEqual(summary(bare),expected)
        again=replay(lambda:load(DEFAULT_SEED),log)
        self.assertEqual(summary(SimpleNamespace(world=again,log=log)),expected)
        self.assertEqual(run.world.digest(),before)
        self.assertEqual(run.log.to_json(),ledger)


if __name__=='__main__':unittest.main()
