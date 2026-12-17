"""Synthetic documents so tests exercise layouts the demo fixtures do not contain."""
import pymupdf


def make_invoice_pdf(*, vendor="Zenith Traders", number="ZT-9001", date="05 Jan 2026", currency="INR",
                     rows=(("Widget A", "2", "100.00", "200.00"), ("Widget B", "3", "50.00", "150.00")),
                     subtotal="350.00", tax_label="GST 18%", tax="63.00", total="413.00", buyer="Kestrel Works") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    put = lambda x, y, t, size=10: page.insert_text((x, y), t, fontsize=size)
    put(50, 50, f"Invoice {number}", 14)
    put(50, 80, vendor); put(260, 80, date); put(400, 80, f"Currency: {currency}")
    put(50, 110, "SUPPLIER"); put(300, 110, "BILL TO")
    put(50, 128, vendor); put(300, 128, buyer)
    y = 200
    for x, h in ((50, "Description"), (300, "Qty"), (360, "Unit price"), (470, "Amount")):
        put(x, y, h)
    for desc, qty, price, amt in rows:
        y += 22
        if desc is not None:
            put(50, y, desc)
        if qty is not None:
            put(300, y, qty)
        if price is not None:
            put(360, y, price)
        if amt is not None:
            put(470, y, amt)
    y += 40
    if subtotal is not None:
        put(350, y, f"Subtotal: {currency} {subtotal}"); y += 20
    if tax is not None:
        put(350, y, f"{tax_label}: {currency} {tax}"); y += 20
    if total is not None:
        put(350, y, f"Amount due: {currency} {total}")
    out = doc.tobytes()
    doc.close()
    return out
