"""Controlled measurement of the openpyxl 'style-object-in-loop' anti-pattern
(throwaway). Mirrors the real pattern found across PowerZ/fundraise: creating
Font/Alignment/PatternFill per cell vs once. Also compares xlsxwriter cached
vs uncached add_format. Quantifies what the Excel advisory would be worth."""
import sys, time, tempfile, os

R = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
C = int(sys.argv[2]) if len(sys.argv) > 2 else 12
print(f"grid: {R} rows x {C} cols = {R*C:,} cells")


def t(fn):
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


def openpyxl_per_cell():
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill
    wb = Workbook(); ws = wb.active
    for r in range(1, R + 1):
        for c in range(1, C + 1):
            cell = ws.cell(r, c, value=r * c)
            cell.font = Font(bold=True, size=9, color="FF000000")       # new each cell
            cell.alignment = Alignment(horizontal="center")             # new each cell
            cell.fill = PatternFill(start_color="FFE3F2FD",
                                    end_color="FFE3F2FD", fill_type="solid")
    f = os.path.join(tmp, "per_cell.xlsx"); wb.save(f)


def openpyxl_shared():
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill
    wb = Workbook(); ws = wb.active
    FONT = Font(bold=True, size=9, color="FF000000")                    # once
    CENTER = Alignment(horizontal="center")
    FILL = PatternFill(start_color="FFE3F2FD", end_color="FFE3F2FD", fill_type="solid")
    for r in range(1, R + 1):
        for c in range(1, C + 1):
            cell = ws.cell(r, c, value=r * c)
            cell.font = FONT; cell.alignment = CENTER; cell.fill = FILL
    f = os.path.join(tmp, "shared.xlsx"); wb.save(f)


def xlsxwriter_uncached():
    import xlsxwriter
    f = os.path.join(tmp, "xw_uncached.xlsx")
    wb = xlsxwriter.Workbook(f); ws = wb.add_worksheet()
    for r in range(R):
        for c in range(C):
            fmt = wb.add_format({"bold": True, "font_size": 9,
                                 "align": "center", "bg_color": "#E3F2FD"})  # new each cell
            ws.write(r, c, r * c, fmt)
    wb.close()


def xlsxwriter_cached():
    import xlsxwriter
    f = os.path.join(tmp, "xw_cached.xlsx")
    wb = xlsxwriter.Workbook(f); ws = wb.add_worksheet()
    fmt = wb.add_format({"bold": True, "font_size": 9,
                         "align": "center", "bg_color": "#E3F2FD"})          # once
    for r in range(R):
        for c in range(C):
            ws.write(r, c, r * c, fmt)
    wb.close()


tmp = tempfile.mkdtemp(prefix="xlsx_bench_")
results = {}
for name, fn in [("openpyxl per-cell styles", openpyxl_per_cell),
                 ("openpyxl shared styles", openpyxl_shared),
                 ("xlsxwriter uncached add_format", xlsxwriter_uncached),
                 ("xlsxwriter cached add_format", xlsxwriter_cached)]:
    try:
        results[name] = t(fn)
        print(f"  {results[name]:7.2f}s  {name}")
    except ImportError as e:
        print(f"  (skip {name}: {e})")

if "openpyxl per-cell styles" in results and "openpyxl shared styles" in results:
    a, b = results["openpyxl per-cell styles"], results["openpyxl shared styles"]
    print(f"\nopenpyxl: sharing styles = {a/b:.2f}x faster ({(1-b/a)*100:.0f}% less time)")
if "xlsxwriter uncached add_format" in results and "xlsxwriter cached add_format" in results:
    a, b = results["xlsxwriter uncached add_format"], results["xlsxwriter cached add_format"]
    print(f"xlsxwriter: caching format = {a/b:.2f}x faster ({(1-b/a)*100:.0f}% less time)")
if "openpyxl per-cell styles" in results and "xlsxwriter cached add_format" in results:
    a, b = results["openpyxl per-cell styles"], results["xlsxwriter cached add_format"]
    print(f"worst openpyxl -> best xlsxwriter = {a/b:.2f}x faster")
