"""Notifikasi lonceng app HRMS (PWA Notification) untuk DocType Overtime (dulu "Imogi Payroll Overtime").

Lihat plan-hrms-mobile-ui.md. Dikirim saat status workflow berubah:
- Pending Atasan -> atasan penyetuju (overtime_approver); bila kosong, ke semua HR Manager.
- Pending HR     -> semua HR Manager.
- Approved / Rejected -> karyawan pemilik lembur.

Dipanggil dari hook dokumen (on_update, on_submit) sehingga berlaku untuk jalur app maupun Desk,
dan dipanggil langsung oleh imogi_payroll.api.mobile.submit_my_overtime karena di sana status
diubah lewat db_set (tidak memicu hook).
Kegagalan notifikasi tidak boleh menggagalkan penyimpanan lembur: semua error hanya dicatat.
"""

import frappe
from frappe import bold
from frappe.utils import flt, formatdate

HR_ROLE = "HR Manager"


def on_state_change(doc, method=None):
	"""Hook dokumen: kirim notifikasi hanya bila workflow_state benar-benar berubah."""
	if not doc.has_value_changed("workflow_state"):
		return
	# Saat submit (Approved) on_update dan on_submit sama-sama berjalan: kirim sekali saja
	state = doc.get("workflow_state")
	if doc.flags.get("overtime_notified_state") == state:
		return
	doc.flags.overtime_notified_state = state
	notify(doc)


def notify(doc, from_user=None):
	try:
		_notify(doc, from_user or frappe.session.user)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Notifikasi lembur gagal: {doc.name}")


def _notify(doc, from_user):
	state = doc.get("workflow_state")
	summary = f"{formatdate(doc.overtime_date, 'dd-MM-yyyy')}, {flt(doc.total_hours, 2):g} jam"
	employee_user = frappe.db.get_value("Employee", doc.employee, "user_id")

	if state == "Pending Atasan":
		recipients = [doc.overtime_approver] if doc.overtime_approver else _hr_managers()
		message = f"{bold(doc.employee_name)} mengajukan lembur {summary}, menunggu persetujuan Anda."
	elif state == "Pending HR":
		recipients = _hr_managers()
		message = f"Lembur {bold(doc.employee_name)} {summary} menunggu persetujuan HR."
	elif state in ("Approved", "Rejected"):
		recipients = [employee_user] if employee_user else []
		result = "disetujui" if state == "Approved" else "ditolak"
		by = frappe.db.get_value("User", from_user, "full_name") or from_user
		message = f"Lembur Anda {summary} {bold(result)} oleh {bold(by)}."
	else:
		return

	for to_user in dict.fromkeys(recipients):  # tanpa duplikat, urutan tetap
		if not to_user or to_user == from_user:
			continue
		notification = frappe.new_doc("PWA Notification")
		notification.from_user = from_user
		notification.to_user = to_user
		notification.message = message
		notification.reference_document_type = doc.doctype
		notification.reference_document_name = doc.name
		notification.insert(ignore_permissions=True)


def _hr_managers() -> list[str]:
	"""User aktif ber-role HR Manager (tanpa Administrator/Guest)."""
	users = frappe.get_all(
		"Has Role",
		filters={"role": HR_ROLE, "parenttype": "User", "parent": ["not in", ["Administrator", "Guest"]]},
		pluck="parent",
		distinct=True,
	)
	if not users:
		return []
	return frappe.get_all("User", filters={"name": ["in", users], "enabled": 1}, pluck="name")
