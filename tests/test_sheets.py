from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastmcp.exceptions import ToolError
from requests import HTTPError

from tres_viae import server
from tres_viae.calibration import Ledger
from tres_viae.research import analyze, score
from tres_viae.sheets import HEADERS, LEGACY_HEADER, Sheets


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("SPREADSHEET_ID", "example")
    monkeypatch.setattr("tres_viae.sheets.google.auth.default", lambda **kw: (Mock(), None))
    sheets = Sheets()
    sheets._request = Mock()
    sheets.ids = {name: i for i, name in enumerate(HEADERS)}
    sheets.cache_ready = True
    return sheets


def values(row):
    return [next(iter(cell["userEnteredValue"].values())) if cell else "" for cell in row["values"]]


def test_read_quota_retries_without_replaying_writes(monkeypatch):
    monkeypatch.setenv("SPREADSHEET_ID", "example")
    monkeypatch.setattr("tres_viae.sheets.google.auth.default", lambda **kw: (Mock(), None))
    monkeypatch.setattr("tres_viae.sheets.random.random", lambda: 0.25)
    waits = []
    monkeypatch.setattr("tres_viae.sheets.time.sleep", waits.append)
    limited = Mock(status_code=429)
    limited.raise_for_status.side_effect = HTTPError(response=limited)
    ok = Mock(status_code=200)
    ok.json.return_value = {"values": [["ok"]]}
    with Sheets() as sheet:
        sheet.session = Mock()
        sheet.session.get.side_effect = [limited, limited, ok]
        assert sheet._rows("Settings") == [["ok"]]
        assert waits == [1.25, 2.25]
        sheet.session.post.return_value = limited
        with pytest.raises(ToolError, match="quota"):
            sheet._request(requests=[{"appendCells": {}}])
        sheet.session.post.assert_called_once()
        assert len(waits) == 2
        sheet.session.get.side_effect = [limited] * 7
        with pytest.raises(ToolError, match="quota"):
            sheet._rows("Settings")
        assert len(waits) == 8


def test_init_and_no_overwrite(store):
    existing = {"sheets": [{"properties": {"sheetId": 0, "title": "Settings"}}]}
    store._request.side_effect = [existing, {"valueRanges": [{}]}, {}, {}]
    store.prepare(initialize=True)
    ops = store._request.call_args.kwargs["requests"]
    assert [r["addSheet"]["properties"]["title"] for r in ops if "addSheet" in r] == list(HEADERS)[
        1:
    ]
    assert values(ops[0]["updateCells"]["rows"][1]) == ["default_personality", "中性"]
    store._request.side_effect = [existing, {"valueRanges": [{"values": [["unrelated"]]}]}]
    with pytest.raises(ToolError, match="header"):
        store.prepare(initialize=True)
    store._request.side_effect = [existing, {"valueRanges": [{}]}, {"values": [[], ["important"]]}]
    with pytest.raises(ToolError, match="nonempty"):
        store.prepare(initialize=True)


def test_initialization_can_be_repeated(store):
    store._request.side_effect = [
        {
            "sheets": [
                {"properties": {"sheetId": i, "title": name}} for name, i in store.ids.items()
            ]
        },
        {"valueRanges": [{"values": [header]} for header in HEADERS.values()]},
    ]
    store.prepare(initialize=True)
    assert store._request.call_count == 2


def test_save_and_read_analysis(store, analysis):
    store.save(analysis)
    store._request.assert_called_once()
    history, confidence = [r["appendCells"] for r in store._request.call_args.kwargs["requests"]]
    assert history["sheetId"] == store.ids["AnalysisHistory"]
    row = history["rows"][0]
    assert row["values"][6]["userEnteredValue"] == {"stringValue": "=untrusted input"}
    assert [values(row)[2] for row in confidence["rows"]] == [7, 30, 90]
    store._request.return_value = {"values": [values(row)]}
    assert store.history() == [analysis]
    assert store.history("AAPL") == []
    store.save_results([score(analysis, analysis.forecasts[0], date(2026, 1, 12), 115)])
    result = store._request.call_args.kwargs["requests"][0]["appendCells"]["rows"][0]
    store._request.return_value = {"values": [values(result)]}
    assert store.completed() == {(analysis.id, 7)}


def test_calendar_rollover_through_mcp_backend_and_sheet_rows(store, market, gemini, monkeypatch):
    sunday = datetime(2026, 5, 31, 6, tzinfo=UTC)
    for s in gemini.research.return_value.scenarios:
        s.fundamentals, s.trend = 95, 90
    records, rows = [], []
    gemini.research.return_value.weekly_conclusion = "前週摘要"
    for offset in (10, 9, 6, 0):
        now = sunday - timedelta(days=offset)
        market.price.return_value.quoted_at = now
        context = Ledger(records, [], [], [], gemini.model, now).context("2330.TW")
        previous = analyze(market, gemini, "2330.TW", "中性", now=now, calibration=context)
        records.append(previous)
        store.save(previous)
        rows.append(
            values(store._request.call_args.kwargs["requests"][0]["appendCells"]["rows"][0])
        )
    gemini.reset_mock()
    gemini.research.return_value.weekly_conclusion = "週摘要"
    gemini.research.return_value.monthly_conclusion = "月摘要"
    monkeypatch.setattr(server, "Sheets", lambda: nullcontext(store))
    monkeypatch.setattr(server, "market", market)
    monkeypatch.setattr(server, "gemini", gemini)

    def load(rows, *, reuse=False):
        meta, batch = headers(store)
        index = {"values": [r[:3] for r in rows]}
        batch["valueRanges"].extend([index, {}])
        responses = [meta, batch, {"values": [rows[-1]]}]
        if not reuse:
            responses.extend([{"valueRanges": [{"values": rows}, {}, {}, {}]}, index, {}])
        store._request.side_effect = responses

    load(rows)
    monday = sunday + timedelta(days=1)
    result = server.daily_analysis("2330.TW", now=monday)
    assert not result.reused and result.previous_analysis_id == previous.id
    history, scores = [op["appendCells"] for op in store._request.call_args.kwargs["requests"]]
    assert len(scores["rows"]) == 3 and history["fields"] == "userEnteredValue,note"
    note = history["rows"][0]["values"][9]["note"]
    assert "週摘要" in note and "月摘要" in note and "期末 90 天信心指數 95.00" in note
    second = values(history["rows"][0])
    assert len(second) == len(HEADERS["AnalysisHistory"]) == 21
    load([*rows, second], reuse=True)
    hit = server.daily_analysis("2330.TW", now=monday + timedelta(hours=1))
    assert hit.reused and hit.forecasts == result.forecasts
    gemini.research.assert_called_once()
    load([*rows, second])
    gemini.research.return_value.weekly_conclusion = None
    gemini.research.return_value.monthly_conclusion = None
    later = server.daily_analysis("2330.TW", now=monday + timedelta(days=1))
    prompt = gemini.research.call_args.args[0]
    assert prompt["previous_week"]["summary"] == "週摘要"
    assert prompt["previous_month"]["summary"] == "月摘要"
    assert later.forecasts[2].period_conclusion == result.forecasts[2].period_conclusion
    assert gemini.research.call_count == 2


def headers(store, legacy=False):
    columns = dict(HEADERS)
    if legacy:
        columns["AnalysisHistory"] = LEGACY_HEADER
    return [
        {
            "sheets": [
                {"properties": {"sheetId": i, "title": name}} for name, i in store.ids.items()
            ]
        },
        {"valueRanges": [{"values": [cols]} for cols in columns.values()]},
    ]


def test_daily_preload_is_consumed_once_before_rechecking_index(store):
    metadata, blocks = headers(store)
    blocks["valueRanges"].extend([{}, {"values": [["default_personality", "樂觀"]]}])
    store._request.side_effect = [metadata, blocks, {}]
    store.prepare(preload_daily=True)
    assert store.default_personality() == "樂觀"
    assert store.daily_rows("2330.TW", datetime.now(UTC)) == (None, None)
    assert store._request.call_count == 2
    assert store.daily_rows("2330.TW", datetime.now(UTC)) == (None, None)
    assert store._request.call_count == 3
    assert "A2:C" in store._request.call_args.args[0]


def test_legacy_migration_only_extends_header_and_can_repeat(store):
    store._request.side_effect = [*headers(store, True), {}, {}, *headers(store), *headers(store)]
    assert store.migrate_cache()
    assert not store.migrate_cache()
    writes = [
        call.kwargs["requests"]
        for call in store._request.call_args_list
        if "requests" in call.kwargs
    ]
    [[op]] = writes
    update = op["updateCells"]
    assert update["start"] == {
        "sheetId": store.ids["AnalysisHistory"],
        "rowIndex": 0,
        "columnIndex": 9,
    }
    assert values(update["rows"][0]) == HEADERS["AnalysisHistory"][9:]


def test_calibration_migration_preserves_old_columns_and_is_idempotent(store):
    complete = headers(store)
    meta, blocks = headers(store)
    meta["sheets"].pop()
    blocks["valueRanges"].pop()
    for idx, size in ((2, 15), (3, 7), (4, 11)):
        rows = blocks["valueRanges"][idx]["values"]
        rows[0] = rows[0][:size]
    store._request.side_effect = [meta, blocks, {}, {"values": [[], ['=""']]}]
    with pytest.raises(ToolError, match="Occupied"):
        store.migrate_calibration()
    assert not any("requests" in call.kwargs for call in store._request.call_args_list)
    store._request.side_effect = [meta, blocks, {}, {}, {}, {}, *complete, *complete]
    assert store.migrate_calibration()
    assert not store.migrate_calibration()
    [ops] = [
        call.kwargs["requests"]
        for call in store._request.call_args_list
        if "requests" in call.kwargs
    ]
    updates = [op["updateCells"] for op in ops if "updateCells" in op]
    assert [op["start"]["columnIndex"] for op in updates] == [15, 7, 11, 0]
    assert all(op["start"]["rowIndex"] == 0 and len(op["rows"]) == 1 for op in updates)


def test_occupied_extension_is_never_overwritten(store):
    store._request.side_effect = [*headers(store, True), {"values": [[], ['=""']]}]
    with pytest.raises(ToolError, match="occupied"):
        store.migrate_cache()
    assert not any("requests" in call.kwargs for call in store._request.call_args_list)
    assert store._request.call_args.kwargs["params"]["valueRenderOption"] == "FORMULA"
    with pytest.raises(ToolError, match="migrate-cache"):
        store.daily_rows("AAPL", datetime.now(UTC))


def test_legacy_and_new_rows_roundtrip_and_score(store, analysis):
    store.save(analysis)
    saved = store._request.call_args.kwargs["requests"][0]["appendCells"]["rows"][0]
    row = values(saved)
    assert row[12] == ""
    store._request.return_value = {"values": [row[:9], row]}
    current, legacy = store.history()
    assert current == analysis and current.has_context
    assert not legacy.has_context and legacy.daily_conclusion is None
    assert legacy.id == current.id
    assert score(legacy, legacy.forecasts[0], date(2026, 1, 12), 110).days == 7


def test_daily_index_picks_latest_refresh_and_prior_ignoring_future_and_other_tickers(
    store, analysis
):
    today = analysis.created_at
    yesterday = today - timedelta(days=1)
    prior = analysis.model_copy(deep=True)
    prior.id = uuid4()
    prior.created_at = yesterday
    for f in prior.forecasts:
        f.due_date -= timedelta(days=1)
        f.calibration.as_of -= timedelta(days=1)

    def row_for(item):
        store.save(item)
        return values(store._request.call_args.kwargs["requests"][0]["appendCells"]["rows"][0])

    a, b = row_for(analysis), row_for(prior)
    index = [
        a[:3],
        b[:3],
        ["wrong", "AAPL", today.isoformat()],
        ["future", analysis.symbol, (today + timedelta(hours=1)).isoformat()],
        ["earlier", analysis.symbol, (today - timedelta(minutes=10)).isoformat()],
    ]
    store._request.side_effect = [{"values": index}, {"values": [a]}]
    assert store.daily_rows(analysis.symbol, today.astimezone(UTC)) == (analysis, None)
    assert store._request.call_args.args[0].endswith("!A2:U2")
    store._request.side_effect = [{"values": index}, {"values": [b]}]
    assert store.daily_rows(analysis.symbol, today, force_refresh=True) == (None, prior)
    assert store._request.call_args.args[0].endswith("!A3:U3")
    store._request.side_effect = [{"values": [b[:3]]}, {"values": [b]}]
    assert store.daily_rows(analysis.symbol, today) == (None, prior)
    # A write recheck only needs to know about today's competing entry.
    store._request.side_effect = [{"values": [b[:3]]}]
    assert store.daily_rows(analysis.symbol, today, recheck=True) == (None, None)
    # A legacy entry from today must not prevent use of yesterday's conclusion.
    store._request.side_effect = [{"values": index}, {"values": [a[:9]]}, {"values": [b]}]
    legacy, previous = store.daily_rows(analysis.symbol, today)
    assert not legacy.has_context and previous == prior
    store._request.side_effect = [{"values": [a[:3]]}, {"values": [b]}]
    with pytest.raises(ToolError, match="changed"):
        store.daily_rows(analysis.symbol, today)


def test_watchlist_idempotent_and_preserves_leading_zeros(store):
    store._request.return_value = {"values": [["AAPL"]]}
    assert store.watchlist("add", "0050.TW") == ["AAPL", "0050.TW"]
    append = store._request.call_args.kwargs["requests"][0]["appendCells"]
    assert values(append["rows"][0])[0] == "0050.TW"
    store._request.reset_mock()
    store._request.return_value = {"values": [["AAPL"], [], ["0050.TW"]]}
    assert store.watchlist("add", "0050.TW") == ["AAPL", "0050.TW"]
    assert store.watchlist("remove", "MSFT") == ["AAPL", "0050.TW"]
    assert store._request.call_count == 2
    assert store.watchlist("remove", "0050.TW") == ["AAPL"]
    delete = store._request.call_args.kwargs["requests"][0]["deleteDimension"]
    assert delete["range"]["startIndex"] == 3


@pytest.mark.parametrize("tab", ["Sheet1", "工作表1", "工作表 1"])
def test_reuse_only_empty_default_tab(store, tab):
    original = {"sheets": [{"properties": {"sheetId": 0, "title": tab}}]}
    store._request.side_effect = [original, {}, {}]
    store.prepare(initialize=True)
    assert set(store.ids) == set(HEADERS)
    ops = store._request.call_args.kwargs["requests"]
    assert ops[0]["updateSheetProperties"]["properties"] == {"sheetId": 0, "title": "Settings"}
    store._request.side_effect = [original, {"values": [["keep"]]}, {}]
    store.prepare(initialize=True)
    assert store.ids[tab] == 0 and store.ids["Settings"] != 0
    assert not any(
        "updateSheetProperties" in op for op in store._request.call_args.kwargs["requests"]
    )
