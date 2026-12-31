import datetime
from decimal import Decimal

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Term
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Guardian, Student, StudentGuardian

from .models import Expense, ExpenseCategory, FeeStructure, Invoice, Payment
from .services import (
    create_expense,
    generate_invoices,
    mark_expense_paid,
    record_payment,
    review_expense,
    submit_expense,
)


class FinanceWorkflowTests(TestCase):
    def setUp(self):
        self.school = School.objects.create(name="Ideal Citizens Academy", code="ICA", currency="GHS")
        self.campus = Campus.objects.create(school=self.school, name="Main", code="MAIN")
        self.level = EducationLevel.objects.create(school=self.school, name="Primary", order=1)
        self.year = AcademicYear.objects.create(
            school=self.school,
            name="2026/2027",
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2027, 7, 31),
            status="active",
        )
        self.term = Term.objects.create(
            academic_year=self.year,
            name="Term 1",
            sequence=1,
            start_date=datetime.date(2026, 8, 1),
            end_date=datetime.date(2026, 12, 15),
            status="active",
        )
        self.classroom = ClassRoom.objects.create(
            school=self.school, campus=self.campus, level=self.level, name="Basic 4A"
        )
        self.accountant = User.objects.create_user(
            username="accounts", password="test-password", role="accountant", school=self.school, campus=self.campus
        )
        self.admin_user = User.objects.create_user(
            username="school-admin", password="test-password", role="admin", school=self.school, campus=self.campus
        )
        self.auditor = User.objects.create_user(
            username="auditor", password="test-password", role="auditor", school=self.school, campus=self.campus
        )
        self.teacher = User.objects.create_user(
            username="teacher", password="test-password", role="teacher", school=self.school, campus=self.campus
        )
        self.parent_user = User.objects.create_user(
            username="parent", password="test-password", role="parent", school=self.school, campus=self.campus
        )
        self.student = self._student("ICA-001", "Ama", "Mensah")
        self.second_student = self._student("ICA-002", "Kojo", "Asare")
        guardian = Guardian.objects.create(
            school=self.school, first_name="Esi", last_name="Mensah", phone="0200000000", user=self.parent_user
        )
        StudentGuardian.objects.create(
            student=self.student,
            guardian=guardian,
            relationship="mother",
            receives_financial_updates=True,
        )
        self.school_fee = FeeStructure.objects.create(
            school=self.school,
            term=self.term,
            name="Term tuition",
            category="tuition",
            amount=Decimal("500.00"),
            due_date=datetime.date(2026, 9, 1),
            description="Core term charge",
        )
        self.class_fee = FeeStructure.objects.create(
            school=self.school,
            term=self.term,
            classroom=self.classroom,
            name="Learning materials",
            category="books",
            amount=Decimal("75.00"),
            due_date=datetime.date(2026, 8, 25),
            description="Exercise books and worksheets",
        )
        self.expense_category = ExpenseCategory.objects.create(school=self.school, name="Utilities")

    def _student(self, number, first_name, last_name):
        student = Student.objects.create(
            school=self.school,
            campus=self.campus,
            admission_number=number,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=datetime.date(2016, 5, 2),
            gender="female",
            admission_date=datetime.date(2026, 8, 1),
        )
        Enrollment.objects.create(
            student=student,
            academic_year=self.year,
            classroom=self.classroom,
            enrolled_on=datetime.date(2026, 8, 1),
        )
        return student

    def _generate(self):
        return generate_invoices(term=self.term, classroom=self.classroom, actor=self.accountant)

    def _expense(self, amount="125.00", vendor="Power Company"):
        return create_expense(
            school=self.school,
            category=self.expense_category,
            vendor=vendor,
            description="Monthly electricity bill",
            amount=Decimal(amount),
            expense_date=datetime.date(2026, 8, 12),
            actor=self.accountant,
        )

    def _approved_expense(self, amount="125.00", vendor="Power Company"):
        expense = self._expense(amount=amount, vendor=vendor)
        submit_expense(expense=expense, actor=self.accountant)
        return review_expense(expense=expense, approved=True, note="Budget confirmed", actor=self.admin_user)

    def test_schoolwide_fee_names_are_unique_with_null_classroom(self):
        duplicate = FeeStructure(
            school=self.school,
            term=self.term,
            name=self.school_fee.name,
            category="tuition",
            amount=Decimal("600.00"),
            due_date=datetime.date(2026, 9, 1),
        )
        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_invoice_generation_combines_fees_and_skips_duplicates(self):
        self.assertEqual(self._generate(), (2, 0))
        invoices = Invoice.objects.order_by("invoice_number")
        self.assertEqual(invoices.count(), 2)
        self.assertNotEqual(invoices[0].invoice_number, invoices[1].invoice_number)
        self.assertEqual(invoices[0].lines.count(), 2)
        self.assertEqual(invoices[0].total_amount, Decimal("575.00"))
        self.assertEqual(invoices[0].due_date, datetime.date(2026, 8, 25))
        self.assertEqual(self._generate(), (0, 2))

    def test_existing_invoice_lines_are_snapshots(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        self.school_fee.amount = Decimal("650.00")
        self.school_fee.description = "Changed after invoicing"
        self.school_fee.save(update_fields=["amount", "description"])
        self.assertEqual(invoice.total_amount, Decimal("575.00"))
        tuition_line = invoice.lines.get(description="Term tuition")
        self.assertEqual(tuition_line.detail, "Core term charge")

    @override_settings(PUBLIC_BASE_URL="https://school.example.org")
    def test_fee_mail_checks_permissions_even_after_recording(self):
        self.parent_user.email = "payer@example.org"
        self.parent_user.save()
        with self.captureOnCommitCallbacks(execute=True):
            self._generate()
            self._generate()
            invoice = Invoice.objects.get(student=self.student)
            payment = record_payment(
                invoice=invoice, amount=Decimal("200.00"), method=Payment.Method.CASH,
                paid_on=datetime.date(2026, 8, 10), reference="", note="private", actor=self.accountant,
            )
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("575.00", mail.outbox[0].body)
        receipt = mail.outbox[1]
        self.assertEqual(receipt.to, [self.parent_user.email])
        self.assertIn(payment.receipt_number, receipt.body)
        self.assertIn("375.00", receipt.body)
        self.assertNotIn("private", receipt.body)
        with self.captureOnCommitCallbacks(execute=True):
            record_payment(invoice=invoice, amount=Decimal("10.00"), method=Payment.Method.CASH,
                           paid_on=datetime.date(2026, 8, 11), reference="", note="", actor=self.accountant)
            StudentGuardian.objects.update(receives_financial_updates=False)
        self.assertEqual(len(mail.outbox), 2)

    def test_student_statement_is_private_and_excludes_void_invoices(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        other = Invoice.objects.get(student=self.second_student)
        payment = record_payment(
            invoice=invoice, amount=Decimal("200.00"), method=Payment.Method.CASH,
            paid_on=datetime.date(2026, 8, 10), reference="SECRET-REFERENCE",
            note="staff only", actor=self.accountant,
        )
        self.student.user = User.objects.create_user("learner", role="student", school=self.school)
        self.student.save()
        self.client.force_login(self.student.user)
        url = reverse("dashboard:statement")
        page = self.client.get(url, {"student_id": self.second_student.pk})
        for value in [invoice.invoice_number, payment.receipt_number, "575.00", "200.00", "375.00"]:
            self.assertContains(page, value)
        for hidden in [other.invoice_number, "SECRET-REFERENCE", "staff only"]:
            self.assertNotContains(page, hidden)
        receipt_url = reverse("dashboard:receipt_pdf", args=[payment.pk])
        for pdf_url in [receipt_url, reverse("dashboard:statement_pdf")]:
            doc = self.client.get(pdf_url, {"term": invoice.term_id})
            self.assertEqual(doc["Content-Type"], "application/pdf")
            self.assertTrue(b"".join(doc.streaming_content).startswith(b"%PDF"))
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.get(receipt_url).status_code, 404)
        self.client.force_login(self.student.user)
        Invoice.objects.filter(pk=invoice.pk).update(status="void")
        self.assertEqual(self.client.get(receipt_url).status_code, 404)
        self.assertNotContains(self.client.get(url), invoice.invoice_number)
        self.student.portal_link_blocked = True
        self.student.save()
        Invoice.objects.filter(pk=invoice.pk).update(status="issued")
        blocked = self.client.get(url)
        self.assertContains(blocked, "Check access")
        self.assertNotContains(blocked, invoice.invoice_number)
        self.assertNotContains(blocked, payment.receipt_number)
        self.assertNotIn("invoices", blocked.context)
        self.assertEqual(self.client.get(receipt_url).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:statement_pdf")).status_code, 404)

    def test_partial_and_final_payments_update_balance_and_status(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        first = record_payment(
            invoice=invoice,
            amount=Decimal("200.00"),
            method=Payment.Method.MOBILE_MONEY,
            paid_on=datetime.date(2026, 8, 10),
            reference="MOMO-001",
            note="First instalment",
            actor=self.accountant,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PART_PAID)
        self.assertEqual(first.balance_after, Decimal("375.00"))

        second = record_payment(
            invoice=invoice,
            amount=Decimal("375.00"),
            method=Payment.Method.CASH,
            paid_on=datetime.date(2026, 8, 20),
            reference="",
            note="Final payment",
            actor=self.accountant,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.Status.PAID)
        self.assertEqual(second.balance_after, Decimal("0.00"))
        self.assertNotEqual(first.receipt_number, second.receipt_number)

    def test_overpayment_is_rejected(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        with self.assertRaisesMessage(ValidationError, "cannot exceed"):
            record_payment(
                invoice=invoice,
                amount=Decimal("575.01"),
                method=Payment.Method.CASH,
                paid_on=datetime.date(2026, 8, 10),
                reference="",
                note="",
                actor=self.accountant,
            )
        self.assertFalse(Payment.objects.exists())

    def test_nonblank_payment_reference_cannot_be_reused(self):
        self._generate()
        first_invoice = Invoice.objects.get(student=self.student)
        second_invoice = Invoice.objects.get(student=self.second_student)
        values = {
            "amount": Decimal("50.00"),
            "method": Payment.Method.BANK_TRANSFER,
            "paid_on": datetime.date(2026, 8, 10),
            "reference": "BANK-TRANSFER-001",
            "note": "",
            "actor": self.accountant,
        }
        record_payment(invoice=first_invoice, **values)
        with self.assertRaises(ValidationError):
            record_payment(invoice=second_invoice, **values)
        self.assertEqual(Payment.objects.count(), 1)

    def test_invoice_with_payment_cannot_be_voided(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        record_payment(
            invoice=invoice,
            amount=Decimal("50.00"),
            method=Payment.Method.CASH,
            paid_on=datetime.date(2026, 8, 10),
            reference="",
            note="",
            actor=self.accountant,
        )
        self.client.force_login(self.accountant)
        response = self.client.post(reverse("finance:invoice_void", args=[invoice.pk]), follow=True)
        invoice.refresh_from_db()
        self.assertNotEqual(invoice.status, Invoice.Status.VOID)
        self.assertContains(response, "cannot be voided")

    def test_parent_only_sees_financially_authorised_child(self):
        self._generate()
        linked = Invoice.objects.get(student=self.student)
        hidden = Invoice.objects.get(student=self.second_student)
        payment = record_payment(
            invoice=linked,
            amount=Decimal("100.00"),
            method=Payment.Method.CASH,
            paid_on=datetime.date(2026, 8, 10),
            reference="",
            note="",
            actor=self.accountant,
        )
        self.client.force_login(self.parent_user)
        response = self.client.get(reverse("finance:invoice_list"))
        self.assertContains(response, self.student.full_name)
        self.assertNotContains(response, self.second_student.full_name)
        self.assertEqual(self.client.get(reverse("finance:invoice_detail", args=[linked.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("finance:invoice_detail", args=[hidden.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("finance:receipt_detail", args=[payment.pk])).status_code, 200)

    def test_teacher_is_forbidden_and_accountant_has_finance_workspace(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("finance:invoice_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance:fee_list")).status_code, 403)

        self.client.force_login(self.accountant)
        dashboard = self.client.get(reverse("dashboard:home"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Finance workspace")
        self.assertContains(dashboard, "Generate invoices")

    def test_expense_categories_are_unique_and_tenant_scoped(self):
        duplicate = ExpenseCategory(school=self.school, name="Utilities")
        with self.assertRaises(ValidationError):
            duplicate.full_clean()
        other_school = School.objects.create(name="Other Academy", code="OTHER")
        wrong_category = ExpenseCategory.objects.create(school=other_school, name="Supplies")
        invalid = Expense(
            school=self.school,
            category=wrong_category,
            expense_number="EXP-2026-99999",
            vendor="Vendor",
            description="Invalid cross-tenant expense",
            amount=Decimal("10.00"),
            expense_date=datetime.date(2026, 8, 12),
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()

    def test_accountant_creates_numbered_draft_from_expense_form(self):
        self.client.force_login(self.accountant)
        response = self.client.post(reverse("finance:expense_create"), {
            "school": self.school.pk,
            "category": self.expense_category.pk,
            "vendor": "Stationery Shop",
            "description": "Printer paper",
            "amount": "240.50",
            "expense_date": "2026-08-13",
        })
        expense = Expense.objects.get(vendor="Stationery Shop")
        self.assertRedirects(response, reverse("finance:expense_detail", args=[expense.pk]))
        self.assertEqual(expense.status, Expense.Status.DRAFT)
        self.assertTrue(expense.expense_number.startswith("EXP-2026-"))
        self.assertEqual(expense.created_by, self.accountant)

    def test_accountant_submits_but_only_admin_can_approve(self):
        expense = self._expense()
        submitted = submit_expense(expense=expense, actor=self.accountant)
        self.assertEqual(submitted.status, Expense.Status.SUBMITTED)
        with self.assertRaisesMessage(ValidationError, "Only an administrator"):
            review_expense(expense=submitted, approved=True, note="", actor=self.accountant)
        approved = review_expense(expense=submitted, approved=True, note="Within budget", actor=self.admin_user)
        self.assertEqual(approved.status, Expense.Status.APPROVED)
        self.assertEqual(approved.reviewed_by, self.admin_user)

    def test_expense_preparer_cannot_approve_their_own_submission(self):
        expense = create_expense(
            school=self.school,
            category=self.expense_category,
            vendor="Administrator Vendor",
            description="Administrator-prepared request",
            amount=Decimal("80.00"),
            expense_date=datetime.date(2026, 8, 12),
            actor=self.admin_user,
        )
        submit_expense(expense=expense, actor=self.admin_user)
        with self.assertRaisesMessage(ValidationError, "prepared"):
            review_expense(expense=expense, approved=True, note="", actor=self.admin_user)

    def test_rejection_requires_reason_and_can_be_resubmitted(self):
        expense = self._expense()
        submit_expense(expense=expense, actor=self.accountant)
        with self.assertRaisesMessage(ValidationError, "reason"):
            review_expense(expense=expense, approved=False, note="", actor=self.admin_user)
        rejected = review_expense(expense=expense, approved=False, note="Attach supplier quotation", actor=self.admin_user)
        self.assertEqual(rejected.status, Expense.Status.REJECTED)
        resubmitted = submit_expense(expense=rejected, actor=self.accountant)
        self.assertEqual(resubmitted.status, Expense.Status.SUBMITTED)
        self.assertEqual(resubmitted.review_note, "")
        self.assertIsNone(resubmitted.reviewed_by)

    def test_only_approved_expense_can_be_paid_and_reference_is_unique(self):
        draft = self._expense(vendor="Draft Vendor")
        with self.assertRaisesMessage(ValidationError, "Only approved"):
            mark_expense_paid(
                expense=draft,
                actor=self.accountant,
                paid_on=datetime.date(2026, 8, 14),
                payment_method=Payment.Method.BANK_TRANSFER,
                payment_reference="EXP-BANK-001",
                payment_note="",
            )
        first = self._approved_expense(vendor="Approved Vendor")
        paid = mark_expense_paid(
            expense=first,
            actor=self.accountant,
            paid_on=datetime.date(2026, 8, 14),
            payment_method=Payment.Method.BANK_TRANSFER,
            payment_reference="EXP-BANK-001",
            payment_note="Paid from operations account",
        )
        self.assertEqual(paid.status, Expense.Status.PAID)
        self.assertEqual(paid.paid_by, self.accountant)
        second = self._approved_expense(vendor="Second Approved Vendor")
        with self.assertRaises(ValidationError):
            mark_expense_paid(
                expense=second,
                actor=self.accountant,
                paid_on=datetime.date(2026, 8, 15),
                payment_method=Payment.Method.BANK_TRANSFER,
                payment_reference="EXP-BANK-001",
                payment_note="",
            )

    def test_paid_expense_cannot_be_edited_from_application(self):
        expense = self._approved_expense()
        paid = mark_expense_paid(
            expense=expense,
            actor=self.accountant,
            paid_on=datetime.date(2026, 8, 14),
            payment_method=Payment.Method.CASH,
            payment_reference="",
            payment_note="",
        )
        self.client.force_login(self.accountant)
        response = self.client.get(reverse("finance:expense_edit", args=[paid.pk]), follow=True)
        self.assertRedirects(response, reverse("finance:expense_detail", args=[paid.pk]))
        self.assertContains(response, "Only draft or rejected expenses can be edited")

    def test_auditor_is_read_only_and_teacher_is_forbidden(self):
        expense = self._expense()
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("finance:expense_list")).status_code, 200)
        detail = self.client.get(reverse("finance:expense_detail", args=[expense.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, "Submit for approval")
        self.assertEqual(self.client.get(reverse("finance:expense_create")).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("finance:expense_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance:finance_summary")).status_code, 403)

    def test_cash_summary_uses_collected_payments_and_paid_expenses(self):
        self._generate()
        invoice = Invoice.objects.get(student=self.student)
        record_payment(
            invoice=invoice,
            amount=Decimal("300.00"),
            method=Payment.Method.CASH,
            paid_on=datetime.date(2026, 8, 14),
            reference="SUMMARY-INCOME",
            note="",
            actor=self.accountant,
        )
        expense = self._approved_expense(amount="125.00")
        mark_expense_paid(
            expense=expense,
            actor=self.accountant,
            paid_on=datetime.date(2026, 8, 14),
            payment_method=Payment.Method.CASH,
            payment_reference="",
            payment_note="",
        )
        self.client.force_login(self.accountant)
        response = self.client.get(reverse("finance:finance_summary"), {
            "school": self.school.pk,
            "start_date": "2026-08-01",
            "end_date": "2026-08-31",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["collected"], Decimal("300.00"))
        self.assertEqual(response.context["spent"], Decimal("125.00"))
        self.assertEqual(response.context["net"], Decimal("175.00"))
        self.assertContains(response, "cash movement summary")
