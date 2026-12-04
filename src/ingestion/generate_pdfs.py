"""Generate synthetic, approved sample policy PDFs (no real or sensitive data).

Each PDF has several pages; every page is a distinct topic so page-level
citations are meaningful. Paths mimic a SharePoint library layout.
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).parent / "sample-data"

# audience "staff" = indexed; "restricted" = generated but never indexed
POLICIES = [
    {
        "path": "Policies/HR/Leave-Policy.pdf",
        "title": "Leave Policy",
        "audience": "staff",
        "pages": [
            ("Annual leave", "Full-time staff accrue 25 days of annual leave per calendar year, plus public holidays. Up to 5 unused days may be carried over to the next year and must be used by 31 March. Leave requests should be submitted at least 10 working days ahead of the planned absence and approved by the line manager."),
            ("Sick leave", "Staff receive up to 10 paid sick days per year. A medical certificate is required after 3 consecutive days of absence. Staff must notify their manager before the start of their working day on the first day of sickness."),
            ("Parental leave", "Primary carers are entitled to 26 weeks of fully paid parental leave. Secondary carers are entitled to 6 weeks of fully paid leave. Leave may be taken in one block or two blocks within the first 12 months after birth or adoption."),
        ],
    },
    {
        "path": "Policies/Finance/Expenses-Policy.pdf",
        "title": "Expenses Policy",
        "audience": "staff",
        "pages": [
            ("Eligible expenses", "Reasonable business expenses are reimbursed when supported by an itemised receipt. Alcohol, personal entertainment and fines are not reimbursable. Expense claims must be submitted within 30 days of the expense date."),
            ("Meals and subsistence", "The daily meal allowance while travelling is 60 USD in total. Client entertainment requires prior approval from a director and a list of attendees. Receipts are mandatory for any single meal above 25 USD."),
            ("Approval limits", "Managers may approve claims up to 1,000 USD. Claims between 1,000 and 5,000 USD require director approval. Claims above 5,000 USD require Finance Controller approval."),
        ],
    },
    {
        "path": "Policies/HR/Remote-Work-Policy.pdf",
        "title": "Remote Work Policy",
        "audience": "staff",
        "pages": [
            ("Eligibility and schedule", "Staff may work remotely up to 3 days per week with line manager agreement. Core collaboration hours are 10:00 to 15:00 local time. Teams may agree on-site anchor days for workshops and planning."),
            ("Equipment and home office", "The company provides a laptop and a one-time 400 USD home office allowance. Staff must keep equipment secure and report loss or theft to IT within 24 hours."),
            ("Working from abroad", "Working from another country is permitted for up to 20 working days per year with prior HR approval, because of tax and legal implications. Staff must not work from sanctioned countries."),
        ],
    },
    {
        "path": "Policies/Security/Information-Security-Policy.pdf",
        "title": "Information Security Policy",
        "audience": "staff",
        "pages": [
            ("Passwords and MFA", "All staff accounts must use multi-factor authentication. Passwords must be at least 14 characters. Password sharing is prohibited. Use the approved password manager for storing credentials."),
            ("Data classification", "Data is classed as Public, Internal, Confidential or Restricted. Confidential and Restricted data must not be stored on personal devices or sent to personal email accounts."),
            ("Incident reporting", "Suspected security incidents, including phishing, must be reported to the security team within 1 hour via the security hotline or the report-phishing button."),
        ],
    },
    {
        "path": "Policies/Legal/Code-of-Conduct.pdf",
        "title": "Code of Conduct",
        "audience": "staff",
        "pages": [
            ("Gifts and hospitality", "Staff must not accept gifts worth more than 50 USD from suppliers or customers. All gifts above 25 USD must be recorded in the gifts register within 5 working days."),
            ("Conflicts of interest", "Staff must declare any actual or potential conflict of interest to their manager and Compliance. Outside employment requires written approval."),
            ("Raising concerns", "Concerns about misconduct can be raised confidentially through the Ethics hotline. Retaliation against anyone raising a concern in good faith is prohibited."),
        ],
    },
    {
        "path": "Policies/Travel/Travel-Policy.pdf",
        "title": "Travel Policy",
        "audience": "staff",
        "pages": [
            ("Booking travel", "All travel must be booked through the corporate travel portal at least 14 days in advance where possible. Economy class is required for flights under 6 hours."),
            ("Hotels", "Hotel stays are capped at 180 USD per night in major cities and 130 USD elsewhere. Staff should choose hotels from the preferred list."),
            ("Travel insurance and safety", "Corporate travel insurance covers all approved business trips. Staff must register trips in the travel portal so they can be located in an emergency."),
        ],
    },
    {
        "path": "Restricted/HR/Executive-Compensation-Policy.pdf",
        "title": "Executive Compensation Policy (Restricted)",
        "audience": "restricted",
        "pages": [
            ("Executive bonus scheme", "SYNTHETIC RESTRICTED CONTENT. Executive annual bonus targets are 40 percent of base salary for the leadership team. This document is restricted to the Remuneration Committee and must not be disclosed to general staff."),
        ],
    },
]


def build(policy: dict) -> Path:
    target = OUT / policy["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    story = []
    for i, (heading, body) in enumerate(policy["pages"]):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(policy["title"], styles["Title"]))
        story.append(Spacer(1, 12))
        story.append(Paragraph(heading, styles["Heading2"]))
        story.append(Paragraph(body, styles["BodyText"]))
    SimpleDocTemplate(str(target), pagesize=A4, title=policy["title"]).build(story)
    return target


if __name__ == "__main__":
    for p in POLICIES:
        print("generated", build(p))
