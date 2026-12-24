"""CSV that a spreadsheet can't run. A cell that starts with = + - @ (or a tab or line break) is a
formula to Excel, Sheets and LibreOffice, and names and titles in an export are whatever people
typed. Such a cell gets a leading apostrophe; plain numbers and E.164 phones stay as they are."""
import csv
import io
import re

HARMLESS = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")


def cell(v):
    if isinstance(v, str) and v[:1] in "=+-@\t\r\n" and v and not HARMLESS.fullmatch(v):
        return "'" + v
    return v


def dump(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([cell(v) for v in r] for r in rows)
    return buf.getvalue()
