import csv
import re
from collections.abc import Iterable, Sequence
from io import StringIO

from fastapi.responses import Response

_FORMULA_START = re.compile(r"^[\s\u200b\ufeff]*[=+\-@＝＋－＠]")


class CSVResponse(Response):
    media_type = "text/csv"


def _spreadsheet_cell(value: str | int | None) -> str | int | None:
    if isinstance(value, str) and (value.startswith(("'", "\t", "\r", "\n")) or _FORMULA_START.match(value)):
        # Prefix potential formulas, and double a literal starting apostrophe so the escape is reversible.
        return "'" + value
    return value


def csv_attachment(
    filename: str,
    headings: Sequence[str],
    rows: Iterable[Sequence[str | int | None]],
) -> CSVResponse:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headings)
    for row in rows:
        writer.writerow(_spreadsheet_cell(value) for value in row)
    return CSVResponse(output.getvalue(), headers={"Content-Disposition": f'attachment; filename="{filename}"'})
