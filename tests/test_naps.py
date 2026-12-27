import tempfile
import unittest
from pathlib import Path
from unittest import mock

from factory import loop, naps


class NapsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)

    def test_only_time_the_computer_did_not_run_is_a_nap(self):
        seen = naps.Naps()
        seen.look(self.state, 1000, 50)
        seen.look(self.state, 1600, 650)
        self.assertEqual(naps.read(self.state), [])
        seen.look(self.state, 9200, 652)
        seen.look(self.state, 9201, 653)
        self.assertEqual(naps.read(self.state), [[1602, 9200]])

    def test_the_last_ones_are_kept(self):
        seen = naps.Naps()
        for n in range(naps.KEPT + 3):
            seen.look(self.state, n * 1000, n)
        found = naps.read(self.state)
        self.assertEqual((len(found), found[-1][1]), (naps.KEPT, (naps.KEPT + 2) * 1000))

    def test_the_loop_notices_one(self):
        factory = loop.Loop("factory.toml", load=mock.Mock())
        factory.sv = mock.Mock(state=self.state)
        clock = iter([(1000, 10), (5000, 12)])

        def step():
            now, ran = next(clock)
            times.time.return_value, times.monotonic.return_value = now, ran
            factory.stopping = now == 5000

        with mock.patch.object(loop, "time") as times, mock.patch.object(factory, "step", step):
            factory.pending = {}
            factory.run()
        self.assertEqual(naps.read(self.state), [[1002, 5000]])


if __name__ == "__main__":
    unittest.main()
