"""Regression checks for fixed delivery matching, the two-year axis and FX."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from build_december_spread import build, seasonal_day
from build_data import FX, BU_PER_TONNE


class DecemberSpreadTest(unittest.TestCase):
    def test_calendar_alignment_and_second_year(self):
        self.assertEqual(seasonal_day(dt.date(2026, 1, 2), 2027), 1)
        self.assertEqual(seasonal_day(dt.date(2027, 1, 2), 2027), 367)
        self.assertEqual(seasonal_day(dt.date(2024, 3, 1), 2025), 60)
        self.assertEqual(seasonal_day(dt.date(2026, 3, 1), 2027), 60)
        self.assertEqual(seasonal_day(dt.date(2024, 2, 29), 2025), 59)
        self.assertEqual(seasonal_day(dt.date(2027, 12, 31), 2027), 731)

    def test_matching_conversion_and_fx_age(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'fx.csv'
            p.write_text('date,eurusd_usd_per_eur\n2026-01-02,1.25\n')
            fx = FX(p, dt.date(2026, 12, 2))
            dates = [dt.date(2026, 1, d) for d in (2, 3, 5, 6)]
            matif = {(2027, d): 250 for d in dates}
            # Jan 3 has only a DIFFERENT delivery year's Chicago quote.
            cbot = {(2027, d): 600 for d in dates if d.day != 3}
            cbot[2026, dates[1]] = 600
            data = build(matif, cbot, fx, dt.date(2026, 12, 2))
            ps = data['series'][0]['points']
            self.assertEqual([p['date'] for p in ps], ['2026-01-02', '2026-01-05'])
            expected = 250 * 1.25 - 6 * float(BU_PER_TONNE)
            self.assertAlmostEqual(ps[0]['usd'], expected, places=4)
            self.assertAlmostEqual(ps[0]['eur'], expected/1.25, places=4)
            self.assertEqual(data['currentYear'], 2027)
            self.assertFalse(data['series'][0]['complete'])

    def test_completed_history_excludes_both_live_years(self):
        class DailyFX:
            days = [dt.date(2026, 12, 2)]
            def at(self, day): return 1.2, day, 0
        matif, cbot = {}, {}
        for year in (2025, 2026, 2027):
            d = dt.date(year-1, 1, 1)
            while d <= min(dt.date(year, 12, 10), dt.date(2026, 12, 2)):
                if d.weekday() < 5:
                    matif[year, d] = 250
                    cbot[year, d] = 600
                d += dt.timedelta(days=1)
        data = build(matif, cbot, DailyFX(), dt.date(2026, 12, 2))
        self.assertEqual([s['year'] for s in data['series'] if s['complete']], [2025])
        self.assertEqual(len(data['series']), 3)


if __name__ == '__main__':
    unittest.main()
