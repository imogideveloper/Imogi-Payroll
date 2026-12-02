"""API untuk app HRMS mobile (karyawan) Otoexpert.

Semua fungsi bekerja untuk karyawan milik user yang login (Employee.user_id). Tidak ada
parameter employee dari luar, jadi karyawan tidak bisa membaca/mengisi data orang lain.
Lihat plan-hrms-mobile-ui.md.
"""

import frappe
from frappe import _
from frappe.utils import add_months, flt, get_datetime, getdate, now_datetime, today

from imogi_payroll.checkin_gate import get_branch_geofence

OVERTIME_DOCTYPE = "Overtime"
ALLOWED_LANGUAGES = ("id", "en")
PERIOD_START_DAY = 21  # masa gaji 21 s/d 20


def _current_employee() -> str:
	employee = frappe.db.get_value(
		"Employee", {"user_id": frappe.session.user, "status": "Active"}, "name"
	)
	if not employee:
		frappe.throw(_("Akun Anda belum terhubung ke data karyawan aktif."), frappe.PermissionError)
	return employee


def _period(date=None):
	"""Masa gaji yang memuat tanggal: 21 bulan lalu s/d 20 bulan ini (atau 21 ini s/d 20 depan)."""
	d = getdate(date or today())
	start = d.replace(day=PERIOD_START_DAY) if d.day >= PERIOD_START_DAY else add_months(d, -1).replace(day=PERIOD_START_DAY)
	end = add_months(start, 1).replace(day=PERIOD_START_DAY - 1)
	return getdate(start), getdate(end)


@frappe.whitelist(methods=["POST"])
def set_my_language(lang: str) -> str:
	if lang not in ALLOWED_LANGUAGES:
		frappe.throw(_("Bahasa tidak dikenal: {0}").format(lang))
	frappe.db.set_value("User", frappe.session.user, "language", lang)
	frappe.clear_cache(user=frappe.session.user)
	return lang


def _shift_for_today(employee):
	"""(jam mulai, jam selesai) shift hari ini sebagai datetime, atau (None, None)."""
	try:
		from hrms.hr.doctype.shift_assignment.shift_assignment import get_employee_shift

		shift = get_employee_shift(employee, get_datetime(today()), consider_default_shift=True)
		if shift and shift.get("start_datetime"):
			return shift.start_datetime, shift.end_datetime
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Imogi mobile: gagal membaca shift karyawan")

	# Otoexpert hanya punya satu jadwal kerja; bila karyawan belum diberi shift, pakai itu.
	shift_types = frappe.get_all("Shift Type", fields=["start_time", "end_time"], limit=2)
	if len(shift_types) == 1:
		base = get_datetime(today())
		return base + shift_types[0].start_time, base + shift_types[0].end_time
	return None, None


ANNUAL_LEAVE_TYPE = "Cuti Reguler"


def _leave_balance(employee):
	try:
		from hrms.hr.doctype.leave_application.leave_application import get_leave_details

		allocation = get_leave_details(employee, getdate())["leave_allocation"]
		# Hanya cuti tahunan (Cuti Reguler). Cuti khusus (menikah, baptis, kedukaan, dll.) tidak dijumlahkan:
		# itu jatah per peristiwa, bukan sisa cuti yang bisa dipakai bebas (permintaan User 2026-12-02).
		annual = allocation.get(ANNUAL_LEAVE_TYPE) if allocation else None
		if not annual:
			return None  # belum ada jatah cuti: app menampilkan "Belum ada jatah cuti", bukan 0
		return flt(annual.get("remaining_leaves"), 1)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Imogi mobile: gagal membaca sisa cuti")
		return None


def _holiday_dates(employee, from_date, to_date) -> dict:
	"""{tanggal: weekly_off} dari Holiday List karyawan dalam rentang."""
	try:
		from hrms.utils.holiday_list import get_holiday_list_for_employee

		holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
	except Exception:
		holiday_list = None
	if not holiday_list:
		return {}
	rows = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "holiday_date": ["between", [from_date, to_date]]},
		fields=["holiday_date", "weekly_off"],
	)
	return {getdate(r.holiday_date): r.weekly_off for r in rows}


def _attendance_overview(employee, shift_start, period_start):
	"""Strip 7 hari (Senin-Minggu minggu ini) + rekap masa gaji, dihitung dari Employee Checkin
	(jam masuk pertama per hari) dan Holiday List. Terlambat = masuk setelah jam mulai shift.
	Tidak hadir = hari kerja yang sudah lewat (sebelum hari ini) tanpa absen masuk."""
	from datetime import timedelta

	today_date = getdate()
	week_start = today_date - timedelta(days=today_date.weekday())
	week_end = week_start + timedelta(days=6)
	range_start = min(getdate(period_start), week_start)
	range_end = max(today_date, week_end)

	day_info = _day_info_builder(employee, range_start, range_end, shift_start)

	week = []
	for i in range(7):
		day = week_start + timedelta(days=i)
		week.append({"date": day, "is_today": day == today_date, **day_info(day)})

	recap = {"present": 0, "late": 0, "absent": 0}
	day = getdate(period_start)
	while day <= today_date:
		status = day_info(day)["status"]
		if status == "late":
			recap["present"] += 1
			recap["late"] += 1
		elif status == "present":
			recap["present"] += 1
		elif status == "absent":
			recap["absent"] += 1
		day += timedelta(days=1)
	return week, recap


def _day_info_builder(employee, range_start, range_end, shift_start):
	"""Kembalikan fungsi day_info(tanggal) -> {status, time, out} untuk rentang tanggal.
	Status: present / late / absent / leave / holiday / upcoming. Dipakai beranda dan tab Absensi
	supaya keduanya selalu sama."""
	from datetime import timedelta

	today_date = getdate()
	range_start, range_end = getdate(range_start), getdate(range_end)

	first_in, last_out = {}, {}
	for row in frappe.get_all(
		"Employee Checkin",
		filters={
			"employee": employee,
			"time": ["between", [f"{range_start} 00:00:00", f"{range_end} 23:59:59"]],
		},
		fields=["time", "log_type"],
		order_by="time asc",
	):
		day = getdate(row.time)
		if row.log_type == "IN":
			first_in.setdefault(day, get_datetime(row.time))
		elif row.log_type == "OUT":
			last_out[day] = get_datetime(row.time)

	holidays = _holiday_dates(employee, range_start, range_end)
	start_time = get_datetime(shift_start).time() if shift_start else None

	# Hari cuti yang disetujui dan hari sebelum tanggal masuk tidak dihitung "tidak hadir"
	leave_days = set()
	for leave in frappe.get_all(
		"Leave Application",
		filters={
			"employee": employee,
			"docstatus": 1,
			"status": "Approved",
			"from_date": ["<=", range_end],
			"to_date": [">=", range_start],
		},
		fields=["from_date", "to_date"],
	):
		d = getdate(leave.from_date)
		while d <= getdate(leave.to_date):
			leave_days.add(d)
			d += timedelta(days=1)
	joining = frappe.db.get_value("Employee", employee, "date_of_joining")
	joining = getdate(joining) if joining else None

	def day_info(day):
		checkin = first_in.get(day)
		checkout = last_out.get(day)
		out = checkout.strftime("%H.%M") if checkout else None
		if checkin:
			late = bool(start_time and checkin.time() > start_time)
			return {"status": "late" if late else "present", "time": checkin.strftime("%H.%M"), "out": out}
		if day in holidays:
			return {"status": "holiday", "time": None, "out": out}
		if day in leave_days:
			return {"status": "leave", "time": None, "out": out}
		if joining and day < joining:
			return {"status": "upcoming", "time": None, "out": out}
		if day < today_date:
			return {"status": "absent", "time": None, "out": out}
		return {"status": "upcoming", "time": None, "out": out}

	return day_info


@frappe.whitelist()
def get_my_attendance_month(month: str | None = None) -> dict:
	"""Kalender absensi satu bulan (month = 'YYYY-MM', default bulan ini) untuk tab Absensi."""
	from datetime import timedelta

	employee = _current_employee()
	first = getdate(f"{month}-01") if month else getdate().replace(day=1)
	last = add_months(first, 1) - timedelta(days=1)
	shift_start, _shift_end = _shift_for_today(employee)
	day_info = _day_info_builder(employee, first, last, shift_start)

	days, recap = [], {"present": 0, "late": 0, "absent": 0, "leave": 0}
	day = first
	while day <= last:
		info = day_info(day)
		days.append({"date": day, "is_today": day == getdate(), **info})
		if info["status"] in ("present", "late"):
			recap["present"] += 1
		if info["status"] in recap and info["status"] != "present":
			recap[info["status"]] += 1
		day += timedelta(days=1)
	return {"month": first.strftime("%Y-%m"), "days": days, "recap": recap}


def _is_hr_manager(user=None) -> bool:
	roles = set(frappe.get_roles(user or frappe.session.user))
	return bool({"HR Manager", "System Manager"} & roles)


@frappe.whitelist()
def get_team_overtime() -> list[dict]:
	"""Lembur yang menunggu persetujuan user ini: sebagai atasan (Pending Atasan, overtime_approver =
	user) dan, bila HR Manager, juga yang Pending HR."""
	user = frappe.session.user
	conditions = [{"workflow_state": "Pending Atasan", "overtime_approver": user}]
	if _is_hr_manager(user):
		conditions.append({"workflow_state": "Pending HR"})
	rows, seen = [], set()
	for filters in conditions:
		for row in frappe.get_all(
			OVERTIME_DOCTYPE,
			filters={**filters, "docstatus": 0},
			fields=[
				"name", "employee", "employee_name", "branch", "overtime_date", "day_type",
				"ot1_from", "ot1_to", "ot2_from", "ot2_to", "total_hours", "workflow_state", "note", "creation",
			],
			order_by="overtime_date asc",
			ignore_permissions=True,  # dibatasi filter di atas
		):
			if row.name not in seen:
				seen.add(row.name)
				rows.append(row)
	return rows


@frappe.whitelist(methods=["POST"])
def act_on_overtime(name: str, action: str) -> dict:
	"""Setujui/tolak lembur lewat workflow yang sudah ada. Izin dan transisi diperiksa oleh
	frappe.model.workflow.apply_workflow (tidak di-bypass)."""
	from frappe.model.workflow import apply_workflow

	if action not in ("Setujui Atasan", "Setujui HR", "Tolak"):
		frappe.throw(_("Aksi tidak dikenal: {0}").format(action))
	doc = apply_workflow(frappe.get_doc(OVERTIME_DOCTYPE, name), action)
	return {"name": doc.name, "workflow_state": doc.workflow_state}


@frappe.whitelist(methods=["POST"])
def act_on_leave(name: str, action: str) -> dict:
	"""Atasan menyetujui/menolak cuti dengan satu tombol di app (plan-hrms-mobile-ui.md).

	Sama dengan alur Desk: status diubah ke Approved/Rejected lalu dokumen di-submit.
	Hanya leave_approver dokumen itu (atau HR Manager) yang boleh; izin submit tetap diperiksa
	Frappe (role Leave Approver), tidak di-bypass.
	"""
	if action not in ("approve", "reject"):
		frappe.throw(_("Aksi tidak dikenal: {0}").format(action))
	doc = frappe.get_doc("Leave Application", name)
	if doc.docstatus != 0 or doc.status != "Open":
		frappe.throw(_("Cuti ini sudah diproses ({0}).").format(_(doc.status)))

	# Workflow 2 tingkat (atasan -> HR, leave_workflow.py): tahap & izin diperiksa apply_workflow
	from imogi_payroll.leave_workflow import WORKFLOW_NAME

	if frappe.db.get_value("Workflow", WORKFLOW_NAME, "is_active"):
		from frappe.model.workflow import apply_workflow, get_transitions

		actions = {t.action for t in get_transitions(doc)}
		wanted = "Tolak" if action == "reject" else next((a for a in actions if a.startswith("Setujui")), None)
		if not wanted or wanted not in actions:
			frappe.throw(_("Anda tidak berhak memproses cuti ini pada tahap {0}.").format(doc.workflow_state))
		doc = apply_workflow(doc, wanted)
		return {"name": doc.name, "status": doc.status, "workflow_state": doc.workflow_state}

	# Tanpa workflow (alur lama 1 tingkat)
	if doc.leave_approver != frappe.session.user and not _is_hr_manager():
		frappe.throw(_("Anda bukan penyetuju cuti ini."), frappe.PermissionError)
	doc.status = "Approved" if action == "approve" else "Rejected"
	doc.save()
	doc.submit()
	return {"name": doc.name, "status": doc.status}


@frappe.whitelist()
def get_team_leaves() -> list[dict]:
	"""Cuti yang menunggu persetujuan user ini: sebagai atasan (Pending Atasan, leave_approver = user),
	dan untuk HR Manager semua cuti Pending HR. Bentuk baris sama dengan hrms.api.get_leave_applications."""
	user = frappe.session.user
	conditions = [{"workflow_state": "Pending Atasan", "leave_approver": user}]
	if _is_hr_manager():
		conditions.append({"workflow_state": "Pending HR"})
	fields = [
		"name", "posting_date", "employee", "employee_name", "leave_type", "status", "workflow_state",
		"from_date", "to_date", "half_day", "half_day_date", "description", "total_leave_days",
		"leave_balance", "leave_approver", "creation",
	]
	rows = {}
	for filters in conditions:
		for row in frappe.get_all(
			"Leave Application",
			filters={**filters, "docstatus": 0, "employee": ["!=", _current_employee() or ""]},
			fields=fields,
			order_by="posting_date desc",
		):
			rows[row.name] = row
	return sorted(rows.values(), key=lambda r: str(r.posting_date), reverse=True)


def _last_salary_slip(employee):
	slip = frappe.get_all(
		"Salary Slip",
		filters={"employee": employee, "docstatus": 1},
		fields=["name", "start_date", "end_date", "net_pay", "currency"],
		order_by="end_date desc",
		limit=1,
	)
	return slip[0] if slip else None


def _next_holiday(employee):
	"""Libur nasional/cuti bersama berikutnya (bukan libur mingguan)."""
	try:
		from hrms.utils.holiday_list import get_holiday_list_for_employee

		holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
	except Exception:
		holiday_list = None
	if not holiday_list:
		return None
	row = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "holiday_date": [">=", today()], "weekly_off": 0},
		fields=["holiday_date", "description"],
		order_by="holiday_date asc",
		limit=1,
	)
	if not row:
		return None
	description = frappe.utils.strip_html(row[0].description or "").strip()
	return {
		"date": row[0].holiday_date,
		"description": description,
		"days_left": (getdate(row[0].holiday_date) - getdate()).days,
	}


@frappe.whitelist()
def get_my_holidays() -> list[dict]:
	"""Libur nasional/cuti bersama dari Holiday List karyawan yang login (bukan libur mingguan).
	Pengganti hrms.api.get_holidays_for_employee untuk app: role Employee tidak punya izin baca
	Holiday List, sehingga API bawaan gagal (PermissionError) dan app menampilkan "tidak ada libur"."""
	employee = _current_employee()
	try:
		from hrms.utils.holiday_list import get_holiday_list_for_employee

		holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
	except Exception:
		holiday_list = None
	if not holiday_list:
		return []
	rows = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "weekly_off": 0},
		fields=["name", "holiday_date", "description"],
		order_by="holiday_date asc",
	)
	for row in rows:
		row["description"] = frappe.utils.strip_html(row.description or "").strip()
	return rows


@frappe.whitelist()
def get_home_summary() -> dict:
	employee = _current_employee()
	emp = frappe.db.get_value("Employee", employee, ["branch"], as_dict=True)

	shift_start, shift_end = _shift_for_today(employee)
	logs = frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee, "time": ["between", [today() + " 00:00:00", today() + " 23:59:59"]]},
		fields=["log_type", "time"],
		order_by="time asc",
	)
	first_in = next((l.time for l in logs if l.log_type == "IN"), None)
	last_out = next((l.time for l in reversed(logs) if l.log_type == "OUT"), None)

	start, end = _period()
	overtime_hours = frappe.db.sql(
		f"""select coalesce(sum(total_hours), 0) from `tab{OVERTIME_DOCTYPE}`
		where employee=%s and overtime_date between %s and %s and docstatus < 2
		and ifnull(workflow_state, '') != 'Rejected'""",
		(employee, start, end),
	)[0][0]

	week, recap = _attendance_overview(employee, shift_start, start)

	return {
		"week": week,
		"recap": recap,
		"last_salary_slip": _last_salary_slip(employee),
		"next_holiday": _next_holiday(employee),
		"employee": employee,
		"branch": emp.branch,
		"shift_start": shift_start,
		"shift_end": shift_end,
		"first_in": first_in,
		"last_out": last_out,
		"is_late": bool(first_in and shift_start and get_datetime(first_in) > get_datetime(shift_start)),
		"leave_balance": _leave_balance(employee),
		"overtime_hours": flt(overtime_hours, 2),
		"period_start": start,
		"period_end": end,
		# Geofence cabang (None = bebas lokasi); app memakainya untuk ambil GPS & tampilkan jarak
		"geofence": get_branch_geofence(employee),
	}


@frappe.whitelist()
def get_my_overtime(limit: int = 50) -> list[dict]:
	employee = _current_employee()
	return frappe.get_all(
		OVERTIME_DOCTYPE,
		filters={"employee": employee},
		fields=[
			"name", "overtime_date", "day_type", "ot1_from", "ot1_to", "ot2_from", "ot2_to",
			"total_hours", "workflow_state", "docstatus", "note", "creation",
		],
		order_by="overtime_date desc, creation desc",
		limit=min(int(limit or 50), 200),
		ignore_permissions=True,  # dibatasi filter employee milik user login
	)


@frappe.whitelist(methods=["POST"])
def submit_my_overtime(
	overtime_date: str,
	ot1_from: str,
	ot1_to: str,
	ot2_from: str | None = None,
	ot2_to: str | None = None,
	note: str | None = None,
) -> dict:
	employee = _current_employee()
	if getdate(overtime_date) > getdate():
		frappe.throw(_("Tanggal lembur tidak boleh di masa depan."))
	# Keterangan wajib untuk pengajuan dari app (permintaan User 2026-11-18); input HR di Desk tidak diubah
	if not (note or "").strip():
		frappe.throw(_("Keterangan lembur wajib diisi."))

	doc = frappe.get_doc(
		{
			"doctype": OVERTIME_DOCTYPE,
			"employee": employee,
			"overtime_date": overtime_date,
			"ot1_from": ot1_from or None,
			"ot1_to": ot1_to or None,
			"ot2_from": ot2_from or None,
			"ot2_to": ot2_to or None,
			"note": note,
		}
	)
	# Izin DocType sengaja tidak dibuka untuk karyawan; validasi DocType tetap berjalan.
	doc.insert(ignore_permissions=True)
	# Langsung masuk antrean atasan (setara aksi workflow "Ajukan" oleh HR). Bila atasan belum
	# punya akun (overtime_approver kosong), HR Manager tetap bisa menyetujui di tahap ini.
	doc.db_set("workflow_state", "Pending Atasan")
	doc.add_comment("Comment", _("Diajukan karyawan lewat app mobile."))
	# db_set tidak memicu hook dokumen, jadi notifikasi atasan dikirim langsung
	from imogi_payroll.overtime_notifications import notify

	notify(doc)
	return {
		"name": doc.name,
		"total_hours": doc.total_hours,
		"workflow_state": "Pending Atasan",
		"no_approver": not doc.overtime_approver,
	}
