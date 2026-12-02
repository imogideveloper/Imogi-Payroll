"""Workflow persetujuan cuti 2 tingkat seperti Odoo (plan-hrms-mobile-ui.md, "Workflow cuti").

Odoo (hr.leave.type.leave_validation_type, dicek 2026-12-02):
- "both" (approver karyawan lalu Time Off Officer): Cuti Reguler, kedukaan, anak menikah, baptis, dll.
- "hr" (Time Off Officer saja): Cuti Menikah, Sick Time Off.

Alur di ERPNext:
  Pending Atasan --Setujui Atasan (leave_approver)--> Pending HR --Setujui HR (HR Manager)--> Approved
  Pending Atasan / Pending HR --Tolak--> Rejected
Jenis "HR saja" dipindah ke Pending HR sesaat setelah diajukan (imogi_payroll.leave_workflow.after_insert),
karena workflow Frappe tidak bisa membuat dokumen baru langsung di tahap kedua.

Cuti yang sudah ada diberi workflow_state sesuai status/docstatus-nya. Idempoten.
"""

import frappe

from imogi_payroll.leave_workflow import WORKFLOW_NAME

STATES = [
	# state, docstatus, allow_edit, status Leave Application
	("Pending Atasan", 0, "Employee", "Open"),
	("Pending HR", 0, "HR Manager", "Open"),
	("Approved", 1, "HR Manager", "Approved"),
	("Rejected", 1, "HR Manager", "Rejected"),
]

ATASAN = "doc.leave_approver == frappe.session.user"
TANPA_ATASAN = "not doc.leave_approver"

TRANSITIONS = [
	# state, action, next_state, role, condition, allow_self_approval
	("Pending Atasan", "Setujui Atasan", "Pending HR", "Leave Approver", ATASAN, 0),
	("Pending Atasan", "Tolak", "Rejected", "Leave Approver", ATASAN, 0),
	# tanpa atasan penyetuju: HR boleh meloloskan tahap atasan (sama seperti workflow lembur)
	("Pending Atasan", "Setujui Atasan", "Pending HR", "HR Manager", TANPA_ATASAN, 1),
	("Pending Atasan", "Tolak", "Rejected", "HR Manager", TANPA_ATASAN, 1),
	("Pending HR", "Setujui HR", "Approved", "HR Manager", None, 0),
	("Pending HR", "Tolak", "Rejected", "HR Manager", None, 1),
]


def execute():
	for state, *_ in STATES:
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(
				ignore_permissions=True
			)
	for action in {t[1] for t in TRANSITIONS}:
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)

	if frappe.db.exists("Workflow", WORKFLOW_NAME):
		wf = frappe.get_doc("Workflow", WORKFLOW_NAME)
		wf.states = []
		wf.transitions = []
	else:
		wf = frappe.new_doc("Workflow")
		wf.workflow_name = WORKFLOW_NAME
	wf.document_type = "Leave Application"
	wf.workflow_state_field = "workflow_state"
	wf.is_active = 1
	wf.send_email_alert = 0  # notifikasi lewat lonceng app (leave_workflow.py) dan email bawaan HRMS
	for state, docstatus, allow_edit, status in STATES:
		wf.append(
			"states",
			{
				"state": state,
				"doc_status": str(docstatus),
				"allow_edit": allow_edit,
				"update_field": "status",
				"update_value": status,
			},
		)
	for state, action, next_state, role, condition, self_approval in TRANSITIONS:
		wf.append(
			"transitions",
			{
				"state": state,
				"action": action,
				"next_state": next_state,
				"allowed": role,
				"condition": condition,
				"allow_self_approval": self_approval,
			},
		)
	wf.save(ignore_permissions=True)  # membuat custom field Leave Application.workflow_state bila belum ada

	# Cuti yang sudah ada
	frappe.db.sql(
		"""update `tabLeave Application` set workflow_state = case
			when docstatus = 1 and status = 'Approved' then 'Approved'
			when docstatus = 1 and status = 'Rejected' then 'Rejected'
			when docstatus = 0 then 'Pending Atasan'
			else workflow_state end
		where ifnull(workflow_state, '') = ''"""
	)
	frappe.db.commit()
	frappe.clear_cache(doctype="Leave Application")
