"""Regenerates the two fictional business documents in sample_data/documents (needs requirements-dev.txt)."""
from pathlib import Path

import docx
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parents[1] / "sample_data" / "documents"

HANDBOOK = [
    ("Meridian Trading: Operations Handbook", None),
    ("About this handbook", ["This handbook applies to all Meridian Trading staff from 1 January 2026. Meridian Trading "
     "is a fictional company created for demonstration."]),
    ("Regional management", ["Each sales region has one regional manager who approves discounts and handles escalations.",
     "Priya Nair manages the North region from the Leeds hub.", "Daniel Okafor manages the South region from the "
     "Southampton hub.", "Mei Lin Zhao manages the East region from the Norwich hub.", "Tomas Herrera manages the West "
     "region from the Bristol hub."]),
    ("Returns", ["Electronics can be returned within 14 days of delivery if the packaging is sealed or the item is faulty.",
     "Furniture can be returned within 30 days of delivery. Assembled furniture carries a 15 percent restocking fee.",
     "Stationery can be returned within 7 days of delivery if unopened.",
     "Refunds are paid to the original payment method within 5 working days of the item reaching a hub."]),
    ("Discount approval", ["Sales staff may approve discounts of up to 5 percent. Regional managers may approve discounts "
     "of up to 15 percent. Any larger discount needs written approval from the finance director, Helena Brandt."]),
    ("Shipping", ["Orders placed before 14:00 on a working day ship the same day. Later orders ship on the next working day.",
     "Standard delivery takes 2 to 4 working days. Furniture is delivered by appointment and takes 7 to 10 working days."]),
    ("Data handling", ["Customer records are kept for six years after the last order and then deleted. Exports of customer "
     "data must be encrypted and logged."]),
]


def handbook() -> None:
    d = docx.Document()
    for i, (title, paragraphs) in enumerate(HANDBOOK):
        d.add_heading(title, level=0 if i == 0 else 1)
        for p in paragraphs or []:
            d.add_paragraph(p)
    d.save(OUT / "operations_handbook.docx")


def review() -> None:
    s = getSampleStyleSheet()
    h, b = s["Heading2"], s["BodyText"]

    def para(*texts):
        return [x for t in texts for x in (Paragraph(t, b), Spacer(1, 6))]

    grid = Table([["region", "on_time_rate", "average_delivery_days", "complaints"], ["North", "96%", "2.6", "4"],
                  ["South", "91%", "3.4", "9"], ["East", "88%", "3.9", "13"], ["West", "94%", "2.9", "6"]])
    grid.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "#888888")]))
    story = [
        Paragraph("Meridian Trading: Q1 2026 Operations Review", s["Title"]), Paragraph("Summary", h),
        *para("This review covers January to March 2026. Order volume grew in every category, but delivery performance "
              "differed between regions. The company is fictional and the figures are for demonstration.",
              "The two largest problems were a supply delay at Norvik Interiors and a shortage of drivers at the "
              "Norwich hub."),
        PageBreak(), Paragraph("Delivery performance", h), grid, Spacer(1, 10),
        *para("The East region had the lowest on-time rate. The cause was a shortage of drivers at the Norwich hub between "
              "2 February and 6 March. Two additional drivers started on 9 March.",
              "The North region had the highest on-time rate for the third quarter in a row."),
        PageBreak(), Paragraph("Supply", h),
        *para("Norvik Interiors stopped production for 12 days in February after a fire at its Aarhus plant. Orders for "
              "office chairs, desks and bookshelves were delayed by an average of 9 days.",
              "Helix Computing met all agreed delivery dates.",
              "Sonora Audio recalled 38 smartwatches because of a battery fault. All affected units were replaced under "
              "warranty."),
        Paragraph("Plans for Q2", h),
        *para("Meridian Trading will qualify a second furniture supplier by 30 June 2026 to reduce its dependence on "
              "Norvik Interiors.", "The operations budget for Q2 is 184,000 dollars, of which 46,000 dollars is reserved "
              "for a new warehouse management system."),
    ]
    SimpleDocTemplate(str(OUT / "q1_2026_operations_review.pdf"), pagesize=A4, invariant=1,
                      title="Q1 2026 Operations Review").build(story)


if __name__ == "__main__":
    handbook()
    review()
