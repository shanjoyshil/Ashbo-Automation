import openpyxl

p = r"D:\New folder\M_IR Status.xlsx"
wb = openpyxl.load_workbook(p)
print("sheets:", wb.sheetnames)
for ws in wb.worksheets:
    print("=" * 80)
    print("SHEET", ws.title, "dims", ws.dimensions, "max_row", ws.max_row, "max_col", ws.max_column)
    print("merged:", [str(r) for r in ws.merged_cells.ranges])
    print("freeze:", ws.freeze_panes)
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 60)):
        vals = [(c.coordinate, c.value) for c in row if c.value is not None]
        if vals:
            print("  ROW", row[0].row, vals)
    print("column widths:", {k: v.width for k, v in ws.column_dimensions.items()})
    print("row heights:", {k: v.height for k, v in ws.row_dimensions.items() if v.height})
    print("data_validations:", [(dv.type, dv.formula1, str(dv.sqref)) for dv in ws.data_validations.dataValidation])
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 80)):
        for c in row:
            if c.value is not None:
                fill = None
                try:
                    fill = c.fill.fgColor.rgb if c.fill and c.fill.fill_type else None
                except Exception:
                    pass
                print(
                    "  cell", c.coordinate, repr(c.value),
                    "bold", c.font.bold if c.font else None,
                    "size", c.font.size if c.font else None,
                    "color", (c.font.color.rgb if c.font and c.font.color and c.font.color.type == "rgb" else None),
                    "fill", fill,
                    "align", c.alignment.horizontal if c.alignment else None,
                    "numfmt", c.number_format,
                    "border", bool(c.border and c.border.left and c.border.left.style),
                )
