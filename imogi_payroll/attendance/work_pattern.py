"""Pola kerja "6 hari/minggu, libur fleksibel" (mekanik bengkel; permintaan User 2026-11-30).

Aturan bengkel Otoexpert: yang penting masuk 6 hari dalam seminggu, hari liburnya bebas (Minggu pun bisa
masuk). Karyawan yang dicentang Employee.libur_fleksibel memakai aturan ini:

  * tanggal merah (Holiday dengan weekly_off = 0 di Holiday List karyawan/Company) -> "Public Holiday (6)";
  * hari ke-7 masuk dalam satu minggu Senin-Minggu (sudah 6 hari masuk sebelumnya) -> "Offday (6)";
  * selain itu, termasuk hari Minggu -> "Workday".

Hari libur mingguan (weekly_off = 1, mis. Minggu) di Holiday List diabaikan untuk karyawan ini. Holiday List
sendiri tidak diubah, jadi perhitungan gaji (hari kerja/payment days) tetap seperti sebelumnya.
"""

import frappe
from frappe.utils import add_days, cint, getdate

FIELD = "libur_fleksibel"
WORKDAYS_PER_WEEK = 6
WORKED_STATUSES = ("Present", "Half Day", "Work From Home")


def is_flexible(employee) -> bool:
	if not employee or not frappe.db.has_column("Employee", FIELD):
		return False
	return bool(cint(frappe.db.get_value("Employee", employee, FIELD)))


def flexible_employees() -> set:
	if not frappe.db.has_column("Employee", FIELD):
		return set()
	return set(frappe.get_all("Employee", filters={FIELD: 1}, pluck="name"))


def _public_holidays(employee, from_date, to_date) -> set:
	"""Tanggal merah (bukan libur mingguan) di Holiday List karyawan antara from_date..to_date."""
	from hrms.utils.holiday_list import get_holiday_list_for_employee

	hl = get_holiday_list_for_employee(employee, raise_exception=False, as_on=to_date)
	if not hl:
		return set()
	return {
		getdate(d)
		for d in frappe.get_all(
			"Holiday",
			filters={"parent": hl, "weekly_off": 0, "holiday_date": ["between", [from_date, to_date]]},
			pluck="holiday_date",
		)
	}


def _worked_dates(employee, from_date, to_date) -> set:
	"""Tanggal karyawan masuk: Attendance (Present/Half Day/WFH) atau ada Employee Checkin."""
	dates = {
		getdate(d)
		for d in frappe.get_all(
			"Attendance",
			filters={
				"employee": employee,
				"docstatus": 1,
				"status": ["in", WORKED_STATUSES],
				"attendance_date": ["between", [from_date, to_date]],
			},
			pluck="attendance_date",
		)
	}
	for t in frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee, "time": ["between", [f"{from_date} 00:00:00", f"{to_date} 23:59:59"]]},
		pluck="time",
	):
		dates.add(getdate(t))
	return dates


def flexible_day_type(employee, on_date) -> str:
	on_date = getdate(on_date)
	monday = add_days(on_date, -on_date.weekday())
	holidays = _public_holidays(employee, monday, on_date)
	if on_date in holidays:
		return "Public Holiday (6)"
	if on_date > monday:
		before = {d for d in _worked_dates(employee, monday, add_days(on_date, -1)) if d not in holidays}
		if len(before) >= WORKDAYS_PER_WEEK:
			return "Offday (6)"
	return "Workday"
