"""Geofence absen per cabang (plan-hrms-mobile-ui.md, "Lokasi absen per cabang").

1. Branch: section "Lokasi Absen" berisi
   - checkin_coordinates (Data): koordinat titik cabang, ditempel dari Google Maps,
     format "-6.178431, 106.712345".
   - checkin_radius (Int, default 50): radius absen dalam meter.
2. Employee.bebas_lokasi_absen (Check): karyawan keliling/towing/dinas luar boleh absen di mana saja.

Aturan validasinya ada di imogi_payroll.checkin_gate._guard_branch_location.
Idempoten: boleh dijalankan berulang.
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
			"Employee": [
				{
					"fieldname": "bebas_lokasi_absen",
					"label": "Bebas Lokasi Absen",
					"fieldtype": "Check",
					"default": "0",
					"insert_after": "wajib_absen_sebelum_masuk",
					"description": "Centang untuk karyawan keliling/towing/dinas luar: boleh absen dari app "
					"di luar radius cabangnya.",
				}
			],
		},
		ignore_validate=True,
	)
	frappe.db.sql("update `tabBranch` set checkin_radius = 50 where ifnull(checkin_radius, 0) = 0")
	frappe.db.commit()
	frappe.clear_cache(doctype="Branch")
	frappe.clear_cache(doctype="Employee")
