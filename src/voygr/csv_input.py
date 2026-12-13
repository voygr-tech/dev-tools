"""Read a CSV of places into job rows. Every problem names its line; the header is line 1."""
import csv
import os
from collections.abc import Callable

from voygr.client import MAX_JOB_ROWS


class CSVInputError(ValueError):
    """The file cannot be sent as a job. The message starts with `line N:`."""


# Column -> longest value the API accepts.
_MAX_LENGTH = {"name": 200, "address": 500, "id": 100}
NOT_UTF8 = "the file is not UTF-8; save it as CSV UTF-8"
UNCLOSED = "a quote in the record that starts here is never closed"
TOO_LONG = "a field here is too long for a CSV; check for a quote that is never closed"
_COLUMNS = ("name", "address", "country", "latitude", "longitude", "id")


def _cell(row: dict, column: str) -> str:
    return (row.get(column) or "").strip()


def _coordinate(row: dict, column: str, limit: int, reasons: list[str]) -> float | None:
    text = _cell(row, column)
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        reasons.append(f"{column} {text!r} is not a number")
        return None
    if not -limit <= value <= limit:  # also rejects nan
        reasons.append(f"{column} {text} is outside -{limit} to {limit}")
        return None
    return value


def _place(row: dict) -> tuple[dict, list[str]]:
    """The job row and every reason it cannot be sent; the row counts only when there are none."""
    reasons = []
    for column, longest in _MAX_LENGTH.items():
        length = len(_cell(row, column))
        if length > longest:
            reasons.append(f"{column} is {length} characters; the limit is {longest}")
    if not _cell(row, "name"):
        reasons.append("name is empty")
    place = {"poi_name": _cell(row, "name")}
    for column in ("address", "id"):
        if _cell(row, column):
            place[column] = _cell(row, column)
    if _cell(row, "country"):
        place["country"] = _cell(row, "country").upper()

    latitude = _coordinate(row, "latitude", 90, reasons)
    longitude = _coordinate(row, "longitude", 180, reasons)
    if bool(_cell(row, "latitude")) != bool(_cell(row, "longitude")):
        reasons.append("latitude and longitude go together; fill in both or neither")
    if latitude is not None and longitude is not None:
        place["latitude"], place["longitude"] = latitude, longitude
    return place, reasons


def _line_breaks(text: str) -> int:
    return text.count("\n") + text.count("\r") - text.count("\r\n")


def _bad_byte_line(start: int, cells: list[str]) -> int | None:
    """The line of the record's first byte that is not UTF-8 (read as a lone surrogate), or None.

    Only quoted cells hold line breaks, so the breaks are counted cell by cell: a CR ending one cell and
    an LF starting the next are two lines.
    """
    line = start
    for cell in cells:
        try:
            cell.encode("utf-8")
        except UnicodeEncodeError as e:
            return line + _line_breaks(cell[:e.start])
        line += _line_breaks(cell)
    return None


def _row(fieldnames: list[str], cells: list[str]) -> dict:
    """The row as csv.DictReader maps it: a repeated column keeps its last cell, a missing cell is empty
    and extra cells are dropped."""
    row = dict(zip(fieldnames, cells))
    row.update(dict.fromkeys(fieldnames[len(cells):], ""))
    return row


def _csv_error(e: csv.Error) -> str:
    if "field larger than field limit" in str(e):
        return TOO_LONG
    if "line contains NUL" in str(e):  # Python 3.10 says this for a UTF-16 file
        return NOT_UTF8
    return UNCLOSED if str(e) == "unexpected end of data" else str(e)


def _scan(path, report: Callable[[int, str], None], places: list | None = None, strict: bool = False) -> int:
    """Read the file, calling `report(line, message)` per problem; `report` may raise to stop.

    Appends each valid place to `places` when given. `strict` also refuses malformed quoting, which a
    normal run reads leniently, as it always has. Returns the number of non-blank records examined.
    """
    examined = 0
    with open(path, newline="", encoding="utf-8-sig", errors="surrogateescape") as f:
        reader = csv.reader(f, strict=strict)
        try:
            fieldnames = next(reader)
        except StopIteration:
            report(1, "the file is empty; it needs a header row with a name column")
            return examined
        except csv.Error as e:
            report(1, _csv_error(e))
            return examined
        bad_line = _bad_byte_line(1, fieldnames)
        if bad_line:
            report(bad_line, NOT_UTF8)
            return examined
        fieldnames = [column.strip().lower() for column in fieldnames]
        repeated = sorted({c for c in fieldnames if c in _COLUMNS and fieldnames.count(c) > 1})
        if repeated:  # dict() would keep only the last one, so a row could be checked at the wrong place
            report(1, f"the header has more than one {', '.join(repeated)} column")
            return examined
        if "name" not in fieldnames:
            report(1, "the header needs a name column")
            return examined
        while True:
            start = reader.line_num + 1  # the line the next record starts on
            try:
                cells = next(reader)
            except StopIteration:
                break
            except csv.Error as e:
                report(start, _csv_error(e))
                return examined
            if not cells:  # an empty line
                continue
            bad_line = _bad_byte_line(start, cells)
            if bad_line:
                report(bad_line, NOT_UTF8)
                return examined
            row = _row(fieldnames, cells)
            if not any(value.strip() for value in row.values()):
                continue
            end = reader.line_num  # row problems sit on the record's last line
            examined += 1
            if examined == MAX_JOB_ROWS + 1:
                report(end, f"a job takes at most {MAX_JOB_ROWS:,} places")
            place, reasons = _place(row)
            for reason in reasons:
                report(end, reason)
            if not reasons and places is not None:
                places.append(place)
    if not examined:
        report(1, "the file has a header but no places")
    return examined


def check_places(path: str | os.PathLike) -> tuple[int, list[dict]]:
    """`(places examined, problems)`: every problem as `{"line", "message"}`, in file order."""
    problems = []
    examined = _scan(path, lambda line, message: problems.append({"line": line, "message": message}), strict=True)
    return examined, problems


def read_places(path: str | os.PathLike) -> list[dict]:
    """The file's places as job rows: `poi_name` plus any address, country, latitude, longitude and id.

    Columns match after strip and lower-case; unknown columns are ignored and fully blank rows skipped.
    Raises `CSVInputError` at the first problem.
    """
    def stop(line: int, message: str):
        raise CSVInputError(f"line {line}: {message}")

    places = []
    _scan(path, stop, places)
    return places
