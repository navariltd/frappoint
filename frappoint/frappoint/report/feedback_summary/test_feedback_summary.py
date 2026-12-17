# Copyright (c) 2026, Navari Ltd and contributors
# For license information, please see license.txt

import unittest
from unittest.mock import patch

import frappe

from frappoint.frappoint.report.feedback_summary import feedback_summary as report


def row(visit_date, overall, status="Private", **values):
	base = {fieldname: 0 for fieldname, _label in report.RATINGS}
	return frappe._dict(
		base,
		visit_date=visit_date,
		property=values.pop("property", None),
		service_type=values.pop("service_type", None),
		service_provider=values.pop("service_provider", None),
		review_status=status,
		overall_rating=overall,
		**values,
	)


class TestFeedbackSummary(unittest.TestCase):
	def setUp(self):
		translation = patch.object(report, "_", side_effect=lambda value: value)
		translation.start()
		self.addCleanup(translation.stop)
		self.filters = {"from_date": "2026-11-01", "to_date": "2026-12-31"}

	def run_report(self, rows, **filters):
		with patch.object(frappe, "get_list", return_value=rows) as query:
			columns, data = report.execute({**self.filters, **filters})
		return columns, data, query.call_args.kwargs["filters"]

	def test_monthly_averages_skip_unrated_aspects(self):
		rows = [
			row("2026-11-03", 1, room_rating=0.8),
			row("2026-11-20", 0.6, status="Pending"),
			row("2026-12-02", 0.4, room_rating=0.4),
		]
		_columns, data, _filters = self.run_report(rows)
		november, december = data
		self.assertEqual((november["month"], november["feedback_count"]), ("2026-11", 2))
		self.assertAlmostEqual(november["overall_rating"], 0.8)
		# Only one November guest rated the room; the other doesn't count as zero.
		self.assertAlmostEqual(november["room_rating"], 0.8)
		self.assertEqual((november["satisfied_percent"], november["pending_reviews"]), (50, 1))
		self.assertEqual(december["satisfied_percent"], 0)

	def test_group_by_provider_and_only_appointment_columns(self):
		rows = [
			row("2026-11-03", 1, service_provider="P1"),
			row("2026-11-04", 0.8, service_provider="P1"),
			row("2026-11-05", 0.6, service_provider="P2"),
		]
		columns, data, filters = self.run_report(
			rows, group_by="Service Provider", feedback_on="Service Appointment"
		)
		fieldnames = [column["fieldname"] for column in columns]
		self.assertIn("provider_rating", fieldnames)
		self.assertNotIn("room_rating", fieldnames)
		self.assertEqual(filters["reference_doctype"], "Service Appointment")
		self.assertEqual(filters["service_provider"], ["is", "set"])
		self.assertEqual([(r["service_provider"], r["feedback_count"]) for r in data], [("P1", 2), ("P2", 1)])
		self.assertAlmostEqual(data[0]["overall_rating"], 0.9)

	def test_invalid_filters(self):
		with patch.object(frappe, "throw", side_effect=ValueError):
			for overrides in ({"from_date": None}, {"from_date": "2027-01-01"}, {"group_by": "Colour"}):
				with self.subTest(overrides=overrides), self.assertRaises(ValueError):
					report.execute({**self.filters, **overrides})
