"""Wajibkan karyawan (System User) mampir ke /checkin dulu sebelum masuk Desk,
selama dia belum absen (Employee Checkin log_type=IN) hari ini.

Ini bukan default Frappe/HRMS, dan gak nyala otomatis buat semua Employee.
Aktif per-orang lewat custom field "Wajib Absen Sebelum Masuk" (checkbox)
di form Employee, satu section sama field User ID -- default kosong/mati,
jadi harus dicentang manual per Employee.

Dipasang lewat hook `boot_session`: dijalankan setiap kali Desk (/app) dimuat,
jadi bukan cuma sekali pas login, tapi tiap kali dia buka/refresh Desk selama
belum absen hari itu.
"""

import frappe
from frappe.utils import now_datetime, today


def force_server_time(doc, method=None):
	"""before_insert Employee Checkin: cegah karyawan absen pakai jam palsu
	(jam device diubah, atau panggil API langsung) lewat halaman /checkin.

	Aturannya bukan berdasarkan role (role kayak "HR User" ternyata nempel
	juga ke akun karyawan biasa di sistem ini, jadi gak bisa dipercaya buat
	nentuin siapa yang "berhak"). Yang dipakai: SIAPA yang lagi diabsenin.
	- Ngabsenin diri sendiri (Employee.user_id == user yang lagi login)
	  -> jam server dipaksa, titik. Siapapun dia, HR sekalipun.
	- Nginput/ngoreksi jam punya ORANG LAIN (lewat Desk, misal lupa absen)
	  -> jam yang diinput dipercaya, karena itu jelas bukan self-checkin.
	"""
	employee_user = frappe.db.get_value("Employee", doc.employee, "user_id")
	if employee_user and employee_user == frappe.session.user:
		doc.time = now_datetime()
		_guard_daily_sequence(doc)
		_guard_branch_location(doc)


def parse_coordinates(value):
	"""'-6.178431, 106.712345' (format salin Google Maps) -> (lat, lng) atau None."""
	if not value:
		return None
	parts = [p.strip() for p in str(value).replace(";", ",").split(",")]
	if len(parts) != 2:
		return None
	try:
		lat, lng = float(parts[0]), float(parts[1])
	except ValueError:
		return None
	if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
		return None
	return lat, lng


def validate_branch_location(doc, method=None):
	"""Hook validate Branch: koordinat cabang harus berformat 'lat, lng' yang benar."""
	from frappe import _

	if not doc.get("checkin_coordinates"):
		return
	coords = parse_coordinates(doc.checkin_coordinates)
	if not coords:
		frappe.throw(
			_("Koordinat Cabang tidak valid. Tempel dari Google Maps, contoh: -6.178431, 106.712345")
		)
	doc.checkin_coordinates = f"{coords[0]:.6f}, {coords[1]:.6f}"
	if (doc.get("checkin_radius") or 0) <= 0:
		frappe.throw(_("Radius Absen harus lebih dari 0 meter."))


def get_branch_geofence(employee):
	"""Aturan lokasi absen untuk karyawan, atau None bila tidak dibatasi.

	Tidak dibatasi bila: karyawan dicentang "Bebas Lokasi Absen", atau belum punya cabang.
	Cabang yang koordinatnya belum diisi HR -> {"missing": True} (absen ditolak, minta lapor HR).
	"""
	emp = frappe.db.get_value("Employee", employee, ["branch", "bebas_lokasi_absen"], as_dict=True)
	if not emp or emp.bebas_lokasi_absen or not emp.branch:
		return None
	branch = frappe.db.get_value(
		"Branch", emp.branch, ["checkin_coordinates", "checkin_radius"], as_dict=True
	)
	coords = parse_coordinates(branch and branch.checkin_coordinates)
	if not coords:
		return {"branch": emp.branch, "missing": True}
	return {
		"branch": emp.branch,
		"missing": False,
		"latitude": coords[0],
		"longitude": coords[1],
		"radius": int(branch.checkin_radius or 50),
	}


def _guard_branch_location(doc):
	"""Absen sendiri harus di dalam radius cabang karyawan (permintaan User 2026-12-02,
	plan-hrms-mobile-ui.md). Koreksi HR untuk karyawan lain tidak dibatasi."""
	from frappe import _
	from hrms.hr.utils import get_distance_between_coordinates

	fence = get_branch_geofence(doc.employee)
	if not fence:
		return
	if fence["missing"]:
		frappe.throw(
			_("Lokasi absen cabang {0} belum diatur. Hubungi HR.").format(fence["branch"])
		)
	lat, lng = frappe.utils.flt(doc.get("latitude")), frappe.utils.flt(doc.get("longitude"))
	if not lat and not lng:
		frappe.throw(_("Lokasi Anda tidak terbaca. Aktifkan GPS/izin lokasi lalu coba lagi."))
	distance = get_distance_between_coordinates(fence["latitude"], fence["longitude"], lat, lng)
	if distance > fence["radius"]:
		frappe.throw(
			_("Anda berada {0} m dari cabang {1}. Absen hanya bisa dalam radius {2} m.").format(
				int(round(distance)), fence["branch"], fence["radius"]
			)
		)


def _guard_daily_sequence(doc):
	"""Absen sendiri: sehari hanya sekali masuk lalu sekali pulang (permintaan User 2026-11-18,
	plan-hrms-mobile-ui.md). Koreksi oleh HR untuk karyawan lain (lewat Desk) tidak dibatasi,
	karena fungsi ini hanya dipanggil untuk self-checkin."""
	from frappe import _

	day_logs = frappe.get_all(
		"Employee Checkin",
		filters={
			"employee": doc.employee,
			"time": ["between", [f"{today()} 00:00:00", f"{today()} 23:59:59"]],
		},
		pluck="log_type",
	)
	if doc.log_type == "IN" and "IN" in day_logs:
		frappe.throw(_("Anda sudah absen masuk hari ini."))
	if doc.log_type == "OUT":
		if "IN" not in day_logs:
			frappe.throw(_("Absen masuk dulu sebelum absen pulang."))
		if "OUT" in day_logs:
			frappe.throw(_("Anda sudah absen pulang hari ini."))


def boot_session(bootinfo):
	bootinfo.needs_checkin = False

	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		return

	employee = frappe.db.get_value(
		"Employee",
		{"user_id": user, "status": "Active", "wajib_absen_sebelum_masuk": 1},
		"name",
	)
	if not employee:
		# bukan karyawan, belum ditautkan ke akun ini, atau toggle "Wajib Absen
		# Sebelum Masuk" di form Employee belum dicentang -> jangan di-gate
		return

	already_checked_in = frappe.db.exists(
		"Employee Checkin",
		{
			"employee": employee,
			"log_type": "IN",
			"time": [">=", f"{today()} 00:00:00"],
		},
	)

	bootinfo.needs_checkin = not bool(already_checked_in)
