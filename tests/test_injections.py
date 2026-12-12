"""On-demand fault injection: apply now, clear explicitly or after a TTL."""
import asyncio
import unittest

from anl4.assurance.state import AssuranceState


class FakeInjector:
    def __init__(self):
        self.applied = []
        self.cleared = []

    def apply(self, fault, target):
        self.applied.append((fault, target))

    def clear(self, fault, target):
        self.cleared.append((fault, target))


DESIGN = {
    "sites": [
        {"id": "cran-west", "tac": 1,
         "cells": [{"id": "gnb-west-1", "ues": 3, "imsis": []},
                   {"id": "gnb-west-2", "ues": 3, "imsis": []}]},
        {"id": "cran-east", "tac": 2,
         "cells": [{"id": "gnb-east-1", "ues": 2, "imsis": []}]},
    ],
}


class InjectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.injector = FakeInjector()
        self.state = AssuranceState(design=DESIGN, persist=False,
                                    injector_factory=lambda design: self.injector)

    async def test_inject_applies_opens_and_clears(self):
        record = await self.state.inject("gnb-down", "gnb-west-1")
        self.assertEqual(self.injector.applied, [("gnb-down", "gnb-west-1")])
        incident = self.state.store.get(record["incident"])
        self.assertEqual(incident.status, "open")
        self.assertEqual(len(self.state.injections()), 1)
        cleared = await self.state.clear_injection(record["id"])
        self.assertEqual(self.injector.cleared, [("gnb-down", "gnb-west-1")])
        self.assertIsNotNone(cleared)
        self.assertEqual(incident.status, "closed")
        self.assertTrue(incident.scorecard["rca_correct"])
        self.assertEqual(self.state.injections(), [])

    async def test_ttl_clears_the_fault(self):
        record = await self.state.inject("gnb-down", "gnb-west-1", ttl_s=0.2)
        await asyncio.sleep(0.4)
        self.assertEqual(self.injector.cleared, [("gnb-down", "gnb-west-1")])
        self.assertEqual(self.state.store.get(record["incident"]).status, "closed")
        self.assertEqual(self.state.injections(), [])

    async def test_duplicate_is_idempotent_and_target_is_validated(self):
        first = await self.state.inject("gnb-down", "gnb-west-1")
        second = await self.state.inject("gnb-down", "gnb-west-1")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.injector.applied), 1)
        with self.assertRaises(ValueError):
            await self.state.inject("gnb-down", "cran-west")
        with self.assertRaises(ValueError):
            await self.state.inject("not-a-fault", "gnb-west-1")

    async def test_clear_all(self):
        await self.state.inject("gnb-down", "gnb-west-1")
        await self.state.inject("gnb-down", "gnb-east-1")
        cleared = await self.state.clear_injections()
        self.assertEqual(len(cleared), 2)
        self.assertEqual(len(self.injector.cleared), 2)
        self.assertEqual(self.state.injections(), [])


if __name__ == "__main__":
    unittest.main()