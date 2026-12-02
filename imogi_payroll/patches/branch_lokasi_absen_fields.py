"""Branch: section "Lokasi Absen" (Koordinat Cabang + Radius Absen) - user 2026-12-02: "samain kayak di local".

Only the Branch fields of patches/lokasi_absen_cabang.py (the geofence feature), so the Branch form shows its
check-in point and radius on the map (public/js/imogi_payroll_branch.js) before the check-in rule itself
(checkin_gate.py) ships. Same field definitions, so the two patches agree; idempotent.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Branch": [
				{
					"fieldname": "checkin_location_section",
					"label": "Lokasi Absen",
					"fieldtype": "Section Break",
					"insert_after": "ump_region",
				},
				{
					"fieldname": "checkin_coordinates",
					"label": "Koordinat Cabang",
					"fieldtype": "Data",
					"insert_after": "checkin_location_section",
					"description": "Tempel dari Google Maps: klik kanan titik cabang, klik angka koordinatnya "
					"(contoh: -6.178431, 106.712345). Karyawan cabang ini hanya bisa absen dari app "
					"di dalam radius titik ini.",
				},
				{
					"fieldname": "checkin_radius",
					"label": "Radius Absen (meter)",
					"fieldtype": "Int",
					"default": "50",
					"insert_after": "checkin_coordinates",
				},
			],
		},
		ignore_validate=True,
	)
	frappe.db.sql("update `tabBranch` set checkin_radius = 50 where ifnull(checkin_radius, 0) = 0")
	frappe.clear_cache(doctype="Branch")
