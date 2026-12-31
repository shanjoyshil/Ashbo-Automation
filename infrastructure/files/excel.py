"""
Excel Exporter Module for Credit Limit Processing System V1.

Exports MSISDN extraction results to Excel with formatting.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.config import (
    EXCEL_COLUMNS,
    EXCEL_DEFAULT_FILENAME,
    EXCEL_SHEET_NAME,
    LOGS_DIR,
)
from core.exceptions import ExcelExportError
from core.models import MsisdnRow
from core.logging import get_logger

logger = get_logger(__name__)


class ExcelExporter:
    """Exports MSISDN extraction results to Excel."""

    def __init__(self, output_path: Optional[Path] = None) -> None:
        """
        Initialize the Excel exporter.

        Args:
            output_path: Optional custom output path. Defaults to project root with default filename.
        """
        if output_path:
            self.output_path = Path(output_path)
        else:
            self.output_path = Path.cwd() / EXCEL_DEFAULT_FILENAME

    def export(self, rows: List[MsisdnRow]) -> Path:
        """
        Export MSISDN rows to Excel file.

        Creates file if it doesn't exist, overwrites if it does.
        Applies formatting: header style, auto-width, freeze header.

        Args:
            rows: List of MsisdnRow objects to export.

        Returns:
            Path to the created Excel file.

        Raises:
            ExcelExportError: If export fails.
        """
        if not rows:
            logger.warning("No rows to export")
            # Create empty file with headers
            df = pd.DataFrame(columns=EXCEL_COLUMNS)
        else:
            data = [row.to_dict() for row in rows]
            df = pd.DataFrame(data, columns=EXCEL_COLUMNS)
            # Ensure MSISDN is stored as string to preserve leading zeros
            df["MSISDN"] = df["MSISDN"].astype(str)

        try:
            with pd.ExcelWriter(
                self.output_path,
                engine="openpyxl",
                mode="w",
            ) as writer:
                df.to_excel(writer, sheet_name=EXCEL_SHEET_NAME, index=False)

                # Apply formatting
                workbook = writer.book
                worksheet = writer.sheets[EXCEL_SHEET_NAME]

                self._format_header(worksheet)
                self._auto_width(worksheet)
                self._freeze_header(worksheet)

            logger.info(f"Exported {len(rows)} rows to {self.output_path}")
            return self.output_path

        except PermissionError as e:
            # Try with timestamped fallback filename
            fallback = self._get_fallback_path()
            logger.warning(f"Permission denied for {self.output_path}, trying {fallback}")
            return self._export_with_path(rows, fallback)

        except Exception as e:
            raise ExcelExportError(f"Failed to export Excel: {e}", details={"path": str(self.output_path)}) from e

    def _export_with_path(self, rows: List[MsisdnRow], path: Path) -> Path:
        """
        Export to a specific path.

        Args:
            rows: List of MsisdnRow objects.
            path: Target file path.

        Returns:
            Path to the created file.

        Raises:
            ExcelExportError: If export fails.
        """
        try:
            if not rows:
                df = pd.DataFrame(columns=EXCEL_COLUMNS)
            else:
                data = [row.to_dict() for row in rows]
                df = pd.DataFrame(data, columns=EXCEL_COLUMNS)
                # Ensure MSISDN is stored as string to preserve leading zeros
                df["MSISDN"] = df["MSISDN"].astype(str)

            with pd.ExcelWriter(path, engine="openpyxl", mode="w") as writer:
                df.to_excel(writer, sheet_name=EXCEL_SHEET_NAME, index=False)
                workbook = writer.book
                worksheet = writer.sheets[EXCEL_SHEET_NAME]
                self._format_header(worksheet)
                self._format_data_rows(worksheet)
                self._auto_width(worksheet)
                self._freeze_header(worksheet)

            logger.info(f"Exported {len(rows)} rows to {path}")
            return path

        except Exception as e:
            raise ExcelExportError(f"Failed to export Excel: {e}", details={"path": str(path)}) from e

    def _format_header(self, worksheet) -> None:
        """
        Apply formatting to the header row.

        Args:
            worksheet: openpyxl worksheet object.
        """
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
        header_alignment = Alignment(horizontal="center", vertical="center")

        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment

    def _format_data_rows(self, worksheet) -> None:
        """Apply 9pt font formatting to data rows."""
        data_font = Font(name="Calibri", size=9)
        max_row = worksheet.max_row or 1
        max_col = worksheet.max_column or 1
        for row in worksheet.iter_rows(min_row=2, max_row=max_row, min_col=1, max_col=max_col):
            for cell in row:
                cell.font = data_font

    def _auto_width(self, worksheet) -> None:
        """
        Auto-adjust column widths based on content.

        Args:
            worksheet: openpyxl worksheet object.
        """
        for column in worksheet.columns:
            max_length = 0
            column_letter = get_column_letter(column[0].column)

            for cell in column:
                try:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
                except Exception:
                    continue

            # Set width with padding, capped at 50
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column_letter].width = adjusted_width

    def _freeze_header(self, worksheet) -> None:
        """
        Freeze the header row for easy scrolling.

        Args:
            worksheet: openpyxl worksheet object.
        """
        worksheet.freeze_panes = "A2"

    def _get_fallback_path(self) -> Path:
        """
        Generate a fallback filename with timestamp.

        Returns:
            Path with timestamp appended to filename.
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = self.output_path.stem
        suffix = self.output_path.suffix
        parent = self.output_path.parent
        return parent / f"{stem}_{timestamp}{suffix}"


def export_to_excel(rows: List[MsisdnRow], output_path: Optional[Path] = None) -> Path:
    """
    Convenience function to export MSISDN rows to Excel.

    Args:
        rows: List of MsisdnRow objects.
        output_path: Optional custom output path.

    Returns:
        Path to the created Excel file.
    """
    exporter = ExcelExporter(output_path=output_path)
    return exporter.export(rows)

