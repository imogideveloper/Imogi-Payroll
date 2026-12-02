"""Workflow cuti 2 tingkat (atasan lalu HR), seperti Odoo. Lihat patches/workflow_cuti_dua_tingkat.py
dan plan-hrms-mobile-ui.md ("Workflow cuti").

- after_insert: jenis cuti "HR saja" (Cuti Menikah, Sakit) langsung dipindah ke Pending HR.
- on_update: notifikasi lonceng app saat masuk Pending HR (ke semua HR Manager).
  Notifikasi ke atasan (pengajuan baru) dan ke karyawan (Approved/Rejected) sudah dikirim HRMS sendiri.
Kegagalan notifikasi tidak menggagalkan penyimpanan cuti.
"""

import frappe
from frappe import bold
from frappe.utils import flt, formatdate

WORKFLOW_NAME = "Imogi Leave Approval"
PENDING_HR = "Pending HR"

# Odoo leave_validation_type = "hr": hanya Time Off Officer (HR), tanpa atasan
HR_ONLY_LEAVE_TYPES = ("Cuti Menikah", "Sick Time Off")


def _workflow_active():
	return frappe.db.get_value("Workflow", WORKFLOW_NAME, "is_active")


def after_insert(doc, method=None):
	if not _workflow_active() or doc.leave_type not in HR_ONLY_LEAVE_TYPES or doc.docstatus != 0:
		return
	# db_set: lompat tahap atasan tanpa melewati validasi transisi workflow (sama seperti lembur)
	doc.db_set("workflow_state", PENDING_HR, update_modified=False)
	doc.add_comment("Info", f"Jenis {doc.leave_type} langsung ke persetujuan HR (tanpa atasan).")
	# Notifikasi bawaan HRMS "pengajuan baru" ke atasan tidak relevan: atasan tidak ikut menyetujui
	if doc.leave_approver:
		frappe.db.delete(
			"PWA Notification",
			{
				"reference_document_type": doc.doctype,
				"reference_document_name": doc.name,
				"to_user": doc.leave_approver,
			},
		)
	notify_pending_hr(doc)


def on_update(doc, method=None):
	if doc.get("workflow_state") == PENDING_HR and doc.has_value_changed("workflow_state"):
		notify_pending_hr(doc)


def localize_pwa_notification(notification, method=None):
	"""before_insert PWA Notification: pesan bawaan HRMS untuk cuti berbahasa Inggris
	("... raised a new Leave Application for approval" / "Your Leave Application ... has been Approved by ...").
	Ditulis ulang ke bahasa Indonesia, sama gaya dengan notifikasi lembur. Kode HRMS tidak diubah."""
	if notification.reference_document_type != "Leave Application" or not notification.reference_document_name:
		return
	message = notification.message or ""
	if "raised a new" not in message and "has been" not in message:
		return  # bukan pesan bawaan HRMS (mis. pesan "menunggu persetujuan HR" dari modul ini)
	try:
		leave = frappe.db.get_value(
			"Leave Application",
			notification.reference_document_name,
			["employee_name", "leave_type", "from_date", "to_date", "total_leave_days", "status"],
			as_dict=True,
		)
		if not leave:
			return
		period = formatdate(leave.from_date, "dd-MM-yyyy")
		if leave.to_date and leave.to_date != leave.from_date:
			period += f" s/d {formatdate(leave.to_date, 'dd-MM-yyyy')}"
		summary = f"{bold(leave.leave_type)} {period} ({flt(leave.total_leave_days, 1):g} hari)"
		if "raised a new" in message:
			notification.message = f"{bold(leave.employee_name)} mengajukan {summary}, menunggu persetujuan Anda."
		else:
			result = {"Approved": "disetujui", "Rejected": "ditolak"}.get(leave.status)
			if not result:
				return
			by = frappe.db.get_value("User", notification.from_user, "full_name") or notification.from_user
			notification.message = f"Pengajuan {summary} Anda {bold(result)} oleh {bold(by)}."
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Terjemahan notifikasi cuti gagal")


def notify_pending_hr(doc):
	# Dipanggil dari after_insert dan on_update dalam satu penyimpanan: kirim sekali saja
	if doc.flags.get("leave_notified_pending_hr"):
		return
	doc.flags.leave_notified_pending_hr = True
	try:
		from imogi_payroll.overtime_notifications import _hr_managers

		days = f"{flt(doc.total_leave_days, 1):g} hari"
		period = formatdate(doc.from_date, "dd-MM-yyyy")
		if doc.to_date != doc.from_date:
			period += f" s/d {formatdate(doc.to_date, 'dd-MM-yyyy')}"
		message = (
			f"{bold(doc.leave_type)} {bold(doc.employee_name)} ({period}, {days}) menunggu persetujuan HR."
		)
		for to_user in _hr_managers():
			if to_user == frappe.session.user:
				continue
			notification = frappe.new_doc("PWA Notification")
			notification.from_user = frappe.session.user
			notification.to_user = to_user
			notification.message = message
			notification.reference_document_type = doc.doctype
			notification.reference_document_name = doc.name
			notification.insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Notifikasi cuti gagal: {doc.name}")
