import csv
import io

import pytest

from voygr import csv_input
from voygr.csv_input import CSVInputError, check_places, read_places


@pytest.fixture
def write_csv(tmp_path):
    """Write `text` (or raw `data`) to a CSV file, byte for byte, and return its path."""
    def write(text="", *, data=None):
        path = tmp_path / "places.csv"
        path.write_bytes(data if data is not None else text.encode("utf-8"))
        return path

    return write


def read_error(path) -> str:
    with pytest.raises(CSVInputError) as exc_info:
        read_places(path)
    return str(exc_info.value)


def test_name_and_address_only(write_csv):
    path = write_csv("name,address\nStarbucks,1390 Market St\n")
    assert read_places(path) == [{"poi_name": "Starbucks", "address": "1390 Market St"}]


def test_all_columns(write_csv):
    path = write_csv(
        "name,address,country,latitude,longitude,id\n"
        "Blue Bottle,66 Mint St,us,37.78,-122.41,p-1\n"
    )
    assert read_places(path) == [{
        "poi_name": "Blue Bottle", "address": "66 Mint St", "country": "US",
        "latitude": 37.78, "longitude": -122.41, "id": "p-1",
    }]


def test_accepts_str_and_path(write_csv):
    path = write_csv("name\nX\n")
    assert read_places(str(path)) == read_places(path) == [{"poi_name": "X"}]


def test_name_only_column(write_csv):
    assert read_places(write_csv("name\nA\nB\n")) == [{"poi_name": "A"}, {"poi_name": "B"}]


def test_excel_style_file(write_csv):
    data = b"\xef\xbb\xbf" + b"Name ,ADDRESS,Notes\r\nCafe Roma,1 Main St,x\r\nBar Uno,,y\r\n,,\r\n\r\n\r\n"
    assert read_places(write_csv(data=data)) == [
        {"poi_name": "Cafe Roma", "address": "1 Main St"},
        {"poi_name": "Bar Uno"},
    ]


def test_header_is_case_and_space_insensitive(write_csv):
    path = write_csv(" NAME ,  Country,LATITUDE , Longitude\nX,gb,51.5,-0.12\n")
    assert read_places(path) == [{"poi_name": "X", "country": "GB", "latitude": 51.5, "longitude": -0.12}]


def test_unknown_columns_ignored(write_csv):
    path = write_csv("rank,name,phone\n1,X,555\n")
    assert read_places(path) == [{"poi_name": "X"}]


def test_values_are_stripped_and_empty_ones_dropped(write_csv):
    path = write_csv("name,address,country,latitude,longitude,id\n  X  ,   ,  ,  ,  ,  \n")
    assert read_places(path) == [{"poi_name": "X"}]


def test_short_and_long_rows(write_csv):
    path = write_csv("name,address\nA\nB,2 Main St,extra,cells\n")
    assert read_places(path) == [{"poi_name": "A"}, {"poi_name": "B", "address": "2 Main St"}]


def test_zero_coordinates_are_kept(write_csv):
    path = write_csv("name,latitude,longitude\nX,0,0\n")
    assert read_places(path) == [{"poi_name": "X", "latitude": 0.0, "longitude": 0.0}]


def test_limits_are_inclusive(write_csv):
    name, address, place_id = "n" * 200, "a" * 500, "i" * 100
    path = write_csv(f"name,address,id,latitude,longitude\n{name},{address},{place_id},90,180\nX,,,-90,-180\n")
    rows = read_places(path)
    assert rows[0] == {
        "poi_name": name, "address": address, "id": place_id, "latitude": 90.0, "longitude": 180.0,
    }
    assert rows[1] == {"poi_name": "X", "latitude": -90.0, "longitude": -180.0}


def test_quoted_commas_and_newlines(write_csv):
    path = write_csv('name,address\n"Smith, Jones & Co","1 Main St\nSuite 2"\n')
    assert read_places(path) == [{"poi_name": "Smith, Jones & Co", "address": "1 Main St\nSuite 2"}]


def test_csv_input_error_is_a_value_error():
    assert issubclass(CSVInputError, ValueError)


def test_missing_name_column(write_csv):
    message = read_error(write_csv("address,country\n1 Main St,US\n"))
    assert message.startswith("line 1:")
    assert "name" in message


def test_empty_file_and_header_only(write_csv):
    assert read_error(write_csv("")).startswith("line 1:")
    assert read_error(write_csv("name,address\n")).startswith("line 1:")
    assert read_error(write_csv("name,address\n\n,\n")).startswith("line 1:")
    assert read_error(write_csv(data=b"\xef\xbb\xbf")).startswith("line 1:")


def test_empty_name_reports_line(write_csv):
    message = read_error(write_csv("name,address\nA,1 Main St\nB,2 Main St\n,3 Main St\nD,4 Main St\n"))
    assert message.startswith("line 4:")
    assert "name" in message


def test_line_numbers_count_skipped_blank_lines(write_csv):
    message = read_error(write_csv("name,address\nA,1\n\n,,\n,5 Main St\n"))
    assert message.startswith("line 5:")


@pytest.mark.parametrize("column,value", [("latitude", "37.78"), ("longitude", "-122.41")])
def test_one_coordinate_column_alone(write_csv, column, value):
    message = read_error(write_csv(f"name,{column}\nA,\nB,{value}\n"))
    assert message.startswith("line 3:")
    assert "latitude" in message and "longitude" in message


def test_lat_without_lng(write_csv):
    message = read_error(write_csv("name,latitude,longitude\nA,37.78,\n"))
    assert message.startswith("line 2:")
    assert "latitude" in message and "longitude" in message


@pytest.mark.parametrize("lat,lng,word", [
    ("north", "1", "latitude"),
    ("1", "east", "longitude"),
    ("nan", "1", "latitude"),
    ("1", "inf", "longitude"),
])
def test_non_numeric_coordinate(write_csv, lat, lng, word):
    message = read_error(write_csv(f"name,latitude,longitude\nA,{lat},{lng}\n"))
    assert message.startswith("line 2:")
    assert word in message


@pytest.mark.parametrize("header,good,bad,word", [
    ("name", "ok", "n" * 201, "name"),
    ("name,id", "ok,1", "X," + "i" * 101, "id"),
    ("name,address", "ok,1", "X," + "a" * 501, "address"),
    ("name,latitude,longitude", "ok,1,1", "X,123,1", "latitude"),
    ("name,latitude,longitude", "ok,1,1", "X,-90.5,1", "latitude"),
    ("name,latitude,longitude", "ok,1,1", "X,1,-181", "longitude"),
    ("name,latitude,longitude", "ok,1,1", "X,1,180.01", "longitude"),
])
def test_field_limits_reported_with_line_number(write_csv, header, good, bad, word):
    message = read_error(write_csv(f"{header}\n{good}\n{bad}\n"))
    assert message.startswith("line 3:")
    assert word in message


def test_row_limit(write_csv):
    body = "name\n" + "".join(f"P{i}\n" for i in range(10_000))
    assert len(read_places(write_csv(body))) == 10_000

    message = read_error(write_csv(body + "one more\n"))
    assert message.startswith("line 10002:")
    assert "10,000" in message


def test_blank_rows_do_not_count_toward_the_row_limit(write_csv):
    body = "name\n" + "".join(f"P{i}\n\n" for i in range(10_000))
    assert len(read_places(write_csv(body))) == 10_000


def test_unicode_preserved(write_csv):
    path = write_csv("name,address\nCafé Zürich,Bahnhofstraße 1\n東京タワー,\n")
    assert read_places(path) == [
        {"poi_name": "Café Zürich", "address": "Bahnhofstraße 1"},
        {"poi_name": "東京タワー"},
    ]


def test_not_utf8_reports_the_bad_line(write_csv):
    data = "name\nA\nB\n".encode() + "Café\n".encode("cp1252") + b"D\n"
    message = read_error(write_csv(data=data))
    assert message.startswith("line 4:")
    assert "UTF-8" in message


def test_csv_syntax_error_reports_line(write_csv):
    # The csv module refuses a single field over 131,072 characters.
    message = read_error(write_csv("name\nA\n" + "x" * 200_000 + "\n"))
    assert message.startswith("line 3:")


def test_duplicate_column_after_normalising_is_refused(write_csv):
    assert read_error(write_csv("name,address,Address\nCafe,1 Main St,2 High St\n")).startswith("line 1:")
    assert "address" in read_error(write_csv("name,address, ADDRESS\nCafe,1 Main St,2 High St\n"))


def test_duplicate_name_column_is_refused(write_csv):
    assert read_error(write_csv("Name,name\nCafe,Bar\n")).startswith("line 1:")


def test_duplicate_unknown_columns_are_ignored(write_csv):
    assert read_places(write_csv("name,notes,Notes\nCafe,a,b\n")) == [{"poi_name": "Cafe"}]


NOT_UTF8 = "the file is not UTF-8; save it as CSV UTF-8"
UNCLOSED = "a quote in the record that starts here is never closed"


def test_check_places_clean_file(write_csv):
    assert check_places(write_csv("name,address\nA,1 Main St\n\nB,\n")) == (2, [])


def test_check_places_reports_every_bad_row(write_csv):
    body = "name,latitude,longitude\nA,1,1\n,1,1\nC,1,1\nD,1,1\nE,1,1\nF,1,1\nG,abc,1\nH,1,1\n"
    assert check_places(write_csv(body)) == (8, [
        {"line": 3, "message": "name is empty"},
        {"line": 8, "message": "latitude 'abc' is not a number"},
    ])


def test_check_places_reports_every_problem_on_a_row(write_csv):
    assert check_places(write_csv("name,latitude,longitude\nA,1,1\n,abc,1\n")) == (2, [
        {"line": 3, "message": "name is empty"},
        {"line": 3, "message": "latitude 'abc' is not a number"},
    ])


def test_check_places_pairing_judged_on_filled_cells(write_csv):
    _, problems = check_places(write_csv("name,latitude,longitude\nA,abc,\n"))
    assert [p["message"] for p in problems] == [
        "latitude 'abc' is not a number",
        "latitude and longitude go together; fill in both or neither",
    ]


@pytest.mark.parametrize("text", ["", "address\n1 Main St\n", "name,Name\nA,B\n", "name\n", "name\n\n,\n"])
def test_check_places_header_problem_alone(write_csv, text):
    places, problems = check_places(write_csv(text))
    assert places == 0
    assert len(problems) == 1 and problems[0]["line"] == 1


def test_check_places_row_limit_counts_invalid_rows(write_csv):
    body = "name,address\n,x\n" + "".join(f"P{i},a\n" for i in range(10_000)) + ",y\n"
    assert check_places(write_csv(body)) == (10_002, [
        {"line": 2, "message": "name is empty"},
        {"line": 10_002, "message": "a job takes at most 10,000 places"},
        {"line": 10_003, "message": "name is empty"},
    ])


def test_check_places_unclosed_quote_keeps_earlier_problems(write_csv):
    assert check_places(write_csv('name,address\n,1 Main\nB,"2 Main\nC,3 Main\n')) == (1, [
        {"line": 2, "message": "name is empty"},
        {"line": 3, "message": UNCLOSED},
    ])


def test_check_places_not_utf8_keeps_earlier_problems(write_csv):
    data = "name,address\nA,1\n,2\n".encode() + "Café,3\n".encode("cp1252") + b"D,4\n"
    assert check_places(write_csv(data=data)) == (2, [
        {"line": 3, "message": "name is empty"},
        {"line": 4, "message": NOT_UTF8},
    ])


def test_check_places_lone_cr_line_endings(write_csv):
    assert check_places(write_csv("name,address\r,x\rB,y\r")) == (2, [{"line": 2, "message": "name is empty"}])


def test_check_places_extra_cells(write_csv):
    assert check_places(write_csv("name\nA,extra,more\n")) == (1, [])
    data = b"name\nA,extra," + "Café".encode("cp1252") + b"\n"
    assert check_places(write_csv(data=data)) == (0, [{"line": 2, "message": NOT_UTF8}])


def test_check_places_line_numbers_after_multiline_field(write_csv):
    path = write_csv('name,address\nA,"1 Main\nSuite 2"\n,x\n')
    assert check_places(path) == (2, [{"line": 4, "message": "name is empty"}])


def test_read_places_raises_first_of_several(write_csv):
    path = write_csv("name,latitude,longitude\nA,1,1\n,abc,1\nD,north,1\n")
    assert read_error(path) == "line 3: name is empty"


def test_read_places_never_validates_a_later_row(write_csv, monkeypatch):
    seen = []
    real = csv_input._place

    def spy(row):
        seen.append(row["name"])
        return real(row)

    monkeypatch.setattr(csv_input, "_place", spy)
    assert read_error(write_csv("name,address\nA,1\n,2\nC,3\n")) == "line 3: name is empty"
    assert seen == ["A", ""]


def test_normal_run_reports_a_bad_row_before_a_later_bad_byte(write_csv):
    data = "name,address\n,x\n".encode() + "Café,3\n".encode("cp1252")
    assert read_error(write_csv(data=data)) == "line 2: name is empty"


def test_normal_run_keeps_lenient_parsing_of_an_unclosed_quote(write_csv):
    path = write_csv('name,address\nA,1 Main\nB,"2 Main\nC,3 Main\n')
    assert read_places(path) == [
        {"poi_name": "A", "address": "1 Main"},
        {"poi_name": "B", "address": "2 Main\nC,3 Main"},
    ]
    assert check_places(path) == (1, [{"line": 3, "message": UNCLOSED}])


def test_text_after_closing_quote_reads_as_before_but_fails_the_dry_run(write_csv):
    path = write_csv('name,address\n"Joe" Pizza,1 Main\n')
    assert read_places(path) == [{"poi_name": "Joe Pizza", "address": "1 Main"}]
    assert check_places(path) == (0, [{"line": 2, "message": "',' expected after '\"'"}])


def test_quotes_inside_an_unquoted_field_are_kept(write_csv):
    assert read_places(write_csv('name\nJoe\'s "Famous" Pizza\n')) == [{"poi_name": 'Joe\'s "Famous" Pizza'}]


def test_not_utf8_header(write_csv):
    assert read_error(write_csv(data="Café,name\nA,B\n".encode("cp1252"))) == f"line 1: {NOT_UTF8}"


TOO_LONG = "a field here is too long for a CSV; check for a quote that is never closed"


def test_line_number_after_an_empty_line(write_csv):
    path = write_csv("name,address\nA,1\n\n,2\n")
    assert check_places(path) == (2, [{"line": 4, "message": "name is empty"}])
    assert read_error(path) == "line 4: name is empty"


def test_bad_byte_after_an_empty_line(write_csv):
    data = b"name,address\nA,1\n\n" + "Café,3\n".encode("cp1252")
    assert check_places(write_csv(data=data)) == (1, [{"line": 4, "message": NOT_UTF8}])


def test_unclosed_quote_after_an_empty_line(write_csv):
    assert check_places(write_csv('name,address\nA,1\n\nB,"2 Main\n')) == (1, [{"line": 4, "message": UNCLOSED}])


def test_multiline_bad_record_reported_at_its_last_line(write_csv):
    path = write_csv('name,address\n,"1 Main\nSuite 2"\n')
    assert read_error(path) == "line 3: name is empty"
    assert check_places(path) == (1, [{"line": 3, "message": "name is empty"}])


def test_unclosed_quote_in_a_big_file(write_csv):
    path = write_csv('name,address\nA,"1 Main\n' + "B,2\n" * 40_000)
    assert read_error(path) == f"line 2: {TOO_LONG}"


def test_field_over_the_csv_limit(write_csv):
    assert read_error(write_csv("name\nA\n" + "x" * 200_000 + "\n")) == f"line 3: {TOO_LONG}"


def test_row_with_only_extra_cells_is_blank(write_csv):
    path = write_csv("name,address\nBlue Bottle,1 Main\n,,called them on Monday\n")
    assert read_places(path) == [{"poi_name": "Blue Bottle", "address": "1 Main"}]
    assert check_places(path) == (1, [])


def test_bad_byte_in_an_extra_cell_is_still_refused(write_csv):
    data = b"name\nA,x," + "Caf\xe9".encode("latin-1") + b"\n"
    assert check_places(write_csv(data=data)) == (0, [{"line": 2, "message": csv_input.NOT_UTF8}])


def test_utf16_file_is_not_utf8(write_csv):
    assert check_places(write_csv(data="name\nA\n".encode("utf-16"))) == (0, [{"line": 1, "message": csv_input.NOT_UTF8}])


def test_nul_csv_error_reads_as_not_utf8():
    # Python 3.10's csv module raises this for a UTF-16 file; 3.11+ does not.
    assert csv_input._csv_error(csv.Error("line contains NUL")) == csv_input.NOT_UTF8


def test_unclosed_quote_after_a_multiline_cell_names_the_record(write_csv):
    # The quote opens on line 3, inside the record that starts on line 2.
    assert check_places(write_csv('name,address\n"A\nB","1 Main\n')) == (0, [{"line": 2, "message": UNCLOSED}])


def test_blank_row_judged_after_mapping_repeated_unknown_columns(write_csv):
    # The last "notes" cell wins, as in csv.DictReader, so ",old," is blank.
    path = write_csv("name,notes,notes\nCafe,,\n,old,\n")
    assert read_places(path) == [{"poi_name": "Cafe"}]
    assert check_places(path) == (1, [])


def test_bad_byte_reported_on_its_physical_line(write_csv):
    data = b'name,address\nA,"first\n' + "Caf\xe9".encode("latin-1") + b'"\n'
    assert read_error(write_csv(data=data)) == f"line 3: {NOT_UTF8}"
    assert check_places(write_csv(data=data)) == (0, [{"line": 3, "message": NOT_UTF8}])


def test_bad_byte_line_with_lone_cr_line_endings(write_csv):
    data = b"name\rA\r" + "Caf\xe9".encode("latin-1") + b"\r"
    assert check_places(write_csv(data=data)) == (1, [{"line": 3, "message": NOT_UTF8}])


@pytest.mark.parametrize("header,cells", [
    (["name", "notes", "notes"], ["", "old"]),
    (["name", "notes", "notes"], ["", "old", ""]),
    (["name", "address"], ["A"]),
    (["name", "address"], ["A", "1", "extra"]),
    (["name"], ["", ""]),
    (["a", "a", "a"], ["1"]),
    (["name", "address"], ["A", "1"]),
])
def test_row_mapping_matches_dictreader(header, cells):
    # Normal runs used csv.DictReader; the scanner must map every row shape the same way.
    text = io.StringIO()
    csv.writer(text).writerows([header, cells])
    expected = next(csv.DictReader(io.StringIO(text.getvalue())))
    expected = {key: value or "" for key, value in expected.items() if key is not None}
    assert csv_input._row(header, cells) == expected


def test_short_row_under_repeated_headers_is_blank(write_csv):
    path = write_csv("name,notes,notes\nCafe,,\n,old\n")
    assert read_places(path) == [{"poi_name": "Cafe"}]
    assert check_places(path) == (1, [])


def test_bad_byte_line_counts_breaks_cell_by_cell(write_csv):
    # The name ends in CR and the address starts with LF: two line breaks, not one CRLF.
    data = b'name,address\n"A\r","\n' + "Caf\xe9".encode("latin-1") + b'"\n'
    assert read_error(write_csv(data=data)) == f"line 4: {NOT_UTF8}"
    assert check_places(write_csv(data=data)) == (0, [{"line": 4, "message": NOT_UTF8}])
