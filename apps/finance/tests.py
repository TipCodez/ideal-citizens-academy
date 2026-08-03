import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassRoom, EducationLevel, Term
from apps.accounts.models import User
from apps.organisations.models import Campus, School
from apps.students.models import Enrollment, Guardian, Student, StudentGuardian

from .models import FeeStructure, Invoice, Payment
from .services import generate_invoices, record_payment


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
