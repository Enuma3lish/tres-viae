"""One user-owned spreadsheet. Batch related writes and never parse input as formulas."""

import json
import os
import random
import re
import time
from datetime import UTC, datetime
from uuid import UUID

import google.auth
from fastmcp.exceptions import ToolError
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from pydantic import TypeAdapter, ValidationError
from requests import RequestException

from .calibration import Ledger, State
from .continuity import score_at
from .local_google import local_sheets_credentials
from .market import exchange_zone, symbol_for
from .models import (
    CONTEXT_VERSION,
    DAILY_CONCLUSION_MIN,
    MIN_PERIOD_SOURCES,
    NEXT_DAY_MIN,
    PERIOD_MIN,
    PRIORITY_MIN,
    Analysis,
    Personality,
    Result,
)

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
HEADERS = {
    "Settings": ["key", "value"],
    "Watchlist": ["symbol", "added_at"],
    "AnalysisHistory": [
        "id",
        "symbol",
        "created_at",
        "quoted_at",
        "currency",
        "personality",
        "business",
        "risks",
        "forecasts",
        "daily_conclusion",
        "change_summary",
        "next_check",
        "previous_analysis_id",
        "context_version",
        "model",
        "price",
        "support_20",
        "support_60",
        "support_as_of",
        "profitability",
        "profitability_summary",
    ],
    "ConfidenceHistory": [
        "analysis_id",
        "symbol",
        "days",
        "fundamentals",
        "trend",
        "completeness",
        "confidence_index",
        "weight_fundamentals",
        "weight_trend",
        "weight_completeness",
        "version",
        "equal_score",
        "eligible",
        "as_of",
        "evidence_change",
        "weight_change",
        "experiment",
        "estimates",
        "feedback_ids",
    ],
    "PredictionResults": list(Result.model_fields),
    "CalibrationHistory": [
        "decision_id",
        "checked_utc",
        "market",
        "days",
        "model",
        "context_version",
        "decision",
        "eligible",
        "blocks",
        "weight_fundamentals",
        "weight_trend",
        "weight_completeness",
        "version",
        "effective_at",
        "candidate",
        "state_json",
    ],
}
LEGACY_HEADER = HEADERS["AnalysisHistory"][:9]
OLD_WIDTHS = {"AnalysisHistory": (9, 15), "ConfidenceHistory": (7,), "PredictionResults": (11,)}


def row_data(values: list) -> dict:
    cells = []
    for value in values:
        if value is None:
            cells.append({})
            continue
        if isinstance(value, bool):
            cell = {"boolValue": value}
        elif isinstance(value, int | float):
            cell = {"numberValue": value}
        else:
            cell = {"stringValue": str(value)}
        cells.append({"userEnteredValue": cell})
    return {"values": cells}


def confidence_label(score: float) -> str:
    if score >= PRIORITY_MIN:
        return "極高"
    if score >= DAILY_CONCLUSION_MIN:
        return "高"
    return "中等" if score >= 70 else "低"


def conclusion_note(analysis: Analysis) -> str:
    score = score_at(analysis, 7)
    if score >= DAILY_CONCLUSION_MIN:
        decision = "可供隔日及週分析參考"
        if score >= PRIORITY_MIN:
            decision += "，優先檢驗"
    elif score >= NEXT_DAY_MIN:
        decision = "隔日只檢驗風險與待查條件，不納入週摘要"
    else:
        decision = "未達隔日延續門檻"
    lines = [f"本日結論｜7 天信心指數 {score:.2f}（{confidence_label(score)}），{decision}"]
    for f in analysis.forecasts:
        if f.days == 7:
            continue
        label = "上週" if f.days == 30 else "上月"
        note = f.period_conclusion
        if note:
            priority = "，優先檢驗" if note.confidence_index >= PRIORITY_MIN else ""
            lines.append(
                f"{label}結論｜{note.start} 至 {note.end}（{len(note.source_dates)} 筆來源）\n"
                f"期末 {f.days} 天信心指數 {note.confidence_index:.2f}"
                f"（{confidence_label(note.confidence_index)}）{priority}\n{note.summary}"
            )
        else:
            unit = "日" if f.days == 30 else "週"
            lines.append(
                f"{label}無合格摘要｜需至少 {MIN_PERIOD_SOURCES} 個合格{unit}，"
                f"期末 {f.days} 天信心指數 ≥ {PERIOD_MIN[f.days]}"
            )
    return "\n\n".join(lines)


class Sheets:
    def __init__(self):
        sheet_id = os.getenv("SPREADSHEET_ID", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sheet_id):
            raise ToolError("Set SPREADSHEET_ID to the ID of your shared spreadsheet.")
        self.url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
        self.cache_ready = False
        self.calibration_ready = False
        self._preloaded: dict[str, list[list]] = {}
        try:
            if account := os.getenv("TRES_VIAE_GCLOUD_ACCOUNT"):
                credentials = local_sheets_credentials(account, SCOPE)
            else:
                credentials, _ = google.auth.default(scopes=[SCOPE])
        except GoogleAuthError:
            raise ToolError(
                "Configure Google Application Default Credentials for Sheets."
            ) from None
        self.session = AuthorizedSession(credentials)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.session.close()

    def _request(self, path="", *, params=None, requests=None):
        try:
            if requests is None:
                # One Sheets read quota window. Keep writes single-shot: append is not idempotent.
                for attempt in range(7):
                    response = self.session.get(self.url + path, params=params, timeout=20)
                    if response.status_code != 429 or attempt == 6:
                        break
                    time.sleep(2**attempt + random.random())
            else:
                response = self.session.post(
                    self.url + ":batchUpdate", json={"requests": requests}, timeout=20
                )
            response.raise_for_status()
            return response.json()
        except (RequestException, GoogleAuthError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", "unavailable")
            if status == 429:
                raise ToolError(
                    "Sheets quota reached (429). Wait a minute before retrying."
                ) from None
            raise ToolError(
                f"Sheets request failed ({status}). Check API enablement, sheet ID and Editor access."
            ) from None

    def prepare(self, *, initialize: bool = False, preload_daily: bool = False):
        self._preloaded.clear()
        data = self._request(params={"fields": "sheets(properties(sheetId,title))"})
        ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in data["sheets"]}
        existing = [name for name in HEADERS if name in ids]
        headers = {}
        if existing:
            ranges = [f"'{name}'!1:1" for name in existing]
            if preload_daily and len(existing) == len(HEADERS):
                ranges.extend(["'AnalysisHistory'!A2:C", "'Settings'!A2:B"])
            response = self._request(
                "/values:batchGet",
                params={
                    "ranges": ranges,
                    "valueRenderOption": "FORMULA",
                },
            )
            blocks = response["valueRanges"]
            if len(ranges) > len(existing):
                self._preloaded["index"] = blocks[-2].get("values", [])
                self._preloaded["settings"] = blocks[-1].get("values", [])
                blocks = blocks[:-2]
            for name, block in zip(existing, blocks, strict=True):
                headers[name] = block.get("values", [[]])[0]
        ops = []
        # Reuse the empty default tab only when creating a brand-new workbook.
        initial_tab = next(iter(ids), None) if initialize and len(ids) == 1 else None
        if initial_tab in {"Sheet1", "工作表1", "工作表 1"} and self._empty(initial_tab):
            ids["Settings"] = ids.pop(initial_tab)
            ops.append(
                {
                    "updateSheetProperties": {
                        "properties": {"sheetId": ids["Settings"], "title": "Settings"},
                        "fields": "title",
                    }
                }
            )
        for name, expected in HEADERS.items():
            if headers.get(name) == expected:
                continue
            if any(headers.get(name) == expected[:n] for n in OLD_WIDTHS.get(name, ())):
                continue
            if name == "CalibrationHistory" and name not in ids and not initialize:
                continue
            if headers.get(name):
                raise ToolError(f"Unexpected header in {name}. No changes made.")
            if not initialize:
                raise ToolError(f"Missing {name} or its header. Run tres-viae init-sheets.")
            if name not in ids:
                ids[name] = max(ids.values(), default=0) + 1
                ops.append({"addSheet": {"properties": {"sheetId": ids[name], "title": name}}})
            elif name in existing and not self._empty(name):
                raise ToolError(f"Refusing to initialize a nonempty {name} tab.")
            rows = [row_data(expected)]
            if name == "Settings":
                rows.append(row_data(["default_personality", "中性"]))
            ops.append(
                {
                    "updateCells": {
                        "start": {"sheetId": ids[name], "rowIndex": 0, "columnIndex": 0},
                        "rows": rows,
                        "fields": "userEnteredValue",
                    }
                }
            )
        if ops:
            self._request(requests=ops)
        self.ids = ids
        self.headers = headers
        self.cache_ready = headers.get("AnalysisHistory") != LEGACY_HEADER
        self.calibration_ready = all(
            headers.get(name) == cols or (initialize and not headers.get(name))
            for name, cols in HEADERS.items()
        )

    def migrate_cache(self) -> bool:
        """Only extend a recognized header. Never rewrite or backfill historical rows."""
        self.prepare()
        if self.cache_ready:
            return False
        occupied = self._request(
            "/values/'AnalysisHistory'!J:U", params={"valueRenderOption": "FORMULA"}
        ).get("values")
        if occupied:
            raise ToolError("AnalysisHistory J:O is occupied. No changes made.")
        self._request(
            requests=[
                {
                    "updateCells": {
                        "start": {
                            "sheetId": self.ids["AnalysisHistory"],
                            "rowIndex": 0,
                            "columnIndex": len(LEGACY_HEADER),
                        },
                        "rows": [row_data(HEADERS["AnalysisHistory"][len(LEGACY_HEADER) :])],
                        "fields": "userEnteredValue",
                    }
                }
            ]
        )
        self.prepare()
        if not self.cache_ready:
            raise ToolError("Could not verify the extended AnalysisHistory header.")
        return True

    def migrate_calibration(self) -> bool:
        """Atomically append headers only. No existing data, formulas or formatting are replaced."""
        self.prepare()
        if self.calibration_ready:
            return False
        ids = self.ids.copy()
        ops = []
        for name in (*OLD_WIDTHS, "CalibrationHistory"):
            start = len(self.headers.get(name, []))
            cols = HEADERS[name]
            if start == len(cols):
                continue
            if name not in ids:
                ids[name] = max(ids.values()) + 1
                ops.append(
                    {
                        "addSheet": {
                            "properties": {
                                "sheetId": ids[name],
                                "title": name,
                                "gridProperties": {"frozenRowCount": 1, "hideGridlines": True},
                            }
                        }
                    }
                )
            else:
                a, b = chr(65 + start), chr(64 + len(cols))
                if self._request(
                    f"/values/'{name}'!{a}:{b}", params={"valueRenderOption": "FORMULA"}
                ).get("values"):
                    raise ToolError(f"Occupied {name} {a}:{b}. No changes made.")
            ops.append(
                {
                    "updateCells": {
                        "start": {"sheetId": ids[name], "rowIndex": 0, "columnIndex": start},
                        "rows": [row_data(cols[start:])],
                        "fields": "userEnteredValue",
                    }
                }
            )
        self._request(requests=ops)
        self.prepare()
        if not self.calibration_ready:
            raise ToolError("Calibration headers could not be verified.")
        return True

    def _empty(self, name: str) -> bool:
        return not self._request(f"/values/'{name}'", params={"valueRenderOption": "FORMULA"}).get(
            "values"
        )

    def _rows(self, name: str) -> list[list]:
        return self._request(
            f"/values/'{name}'!A2:Z", params={"valueRenderOption": "UNFORMATTED_VALUE"}
        ).get("values", [])

    def _append(self, *, conclusion_note: str | None = None, **tables):
        ops = []
        for name, rows in tables.items():
            if not rows:
                continue
            append = {
                "sheetId": self.ids[name],
                "rows": [row_data(row) for row in rows],
                "fields": "userEnteredValue",
            }
            if name == "AnalysisHistory" and conclusion_note:
                column = HEADERS[name].index("daily_conclusion")
                append["rows"][0]["values"][column]["note"] = conclusion_note
                append["fields"] = "userEnteredValue,note"
            ops.append({"appendCells": append})
        if ops:
            self._request(requests=ops)

    def default_personality(self) -> Personality:
        rows = self._preloaded.pop("settings", None)
        if rows is None:
            rows = self._rows("Settings")
        settings = {row[0]: row[1] for row in rows if len(row) >= 2}
        return TypeAdapter(Personality).validate_python(settings.get("default_personality", "中性"))

    def watchlist(self, action: str, symbol: str | None) -> list[str]:
        items = {
            symbol_for(str(row[0])): i for i, row in enumerate(self._rows("Watchlist"), 1) if row
        }
        if action == "add" and symbol and symbol not in items:
            self._append(Watchlist=[[symbol, datetime.now(UTC).isoformat()]])
            items[symbol] = len(items) + 1
        if action == "remove" and symbol in items:
            i = items.pop(symbol)
            self._request(
                requests=[
                    {
                        "deleteDimension": {
                            "range": {
                                "sheetId": self.ids["Watchlist"],
                                "dimension": "ROWS",
                                "startIndex": i,
                                "endIndex": i + 1,
                            }
                        }
                    }
                ]
            )
        return list(items)

    def save(self, analysis: Analysis):
        if not self.cache_ready or not analysis.has_context:
            raise ToolError("Daily analysis requires a complete conclusion and migrated sheet.")
        data = analysis.model_dump(mode="json")
        data["forecasts"] = json.dumps(data["forecasts"], ensure_ascii=False)
        if data["profitability"] is not None:
            data["profitability"] = json.dumps(data["profitability"], ensure_ascii=False)
        self._append(
            conclusion_note=conclusion_note(analysis),
            AnalysisHistory=[[data[col] for col in HEADERS["AnalysisHistory"]]],
            ConfidenceHistory=[
                [
                    analysis.id,
                    analysis.symbol,
                    f.days,
                    f.fundamentals,
                    f.trend,
                    f.completeness,
                    f.confidence_index,
                    *self._stamp_cells(f.calibration),
                ]
                for f in analysis.forecasts
            ],
        )

    @staticmethod
    def _stamp_cells(stamp):
        if not stamp:
            return []
        return [
            *stamp.weights.vector,
            stamp.version,
            stamp.equal_score,
            stamp.eligible,
            stamp.as_of.isoformat(),
            stamp.evidence_change,
            stamp.weight_change,
            stamp.experiment,
            json.dumps(stamp.estimates),
            json.dumps([str(key) for key in stamp.feedback_ids]),
        ]

    @staticmethod
    def _analysis(row: list) -> Analysis:
        columns = HEADERS["AnalysisHistory"]
        if not len(LEGACY_HEADER) <= len(row) <= len(columns):
            raise ToolError("Unexpected AnalysisHistory row width.")
        data = dict(zip(columns[: len(row)], row, strict=True))
        for col in columns[len(LEGACY_HEADER) :]:
            if data.get(col) == "":
                data[col] = None
        data["forecasts"] = json.loads(data["forecasts"])
        if data.get("profitability"):
            data["profitability"] = json.loads(data["profitability"])
        return Analysis.model_validate(data)

    def daily_rows(
        self, symbol: str, now: datetime, *, force_refresh: bool = False, recheck: bool = False
    ) -> tuple[Analysis | None, Analysis | None]:
        """Look up today's reusable analysis or the prior row needed for generation."""
        if not self.cache_ready:
            raise ToolError("Run tres-viae migrate-cache before generating a daily analysis.")
        local = exchange_zone(symbol)
        today = now.astimezone(local).date()
        # Consume the batch exactly once. A second check before append must see new writes.
        index = self._preloaded.pop("index", None)
        if index is None:
            index = self._request(
                "/values/'AnalysisHistory'!A2:C", params={"valueRenderOption": "UNFORMATTED_VALUE"}
            ).get("values", [])
        selected: dict[bool, tuple[datetime, str, int]] = {}
        for number, row in enumerate(index, start=2):
            if len(row) < 2 or row[1] != symbol:
                continue
            if len(row) != 3:
                raise ToolError("Missing analysis timestamp.")
            created = datetime.fromisoformat(row[2])
            if created.tzinfo is None:
                raise ToolError("Analysis timestamp must include the exchange offset.")
            if created > now:
                continue
            current = created.astimezone(local).date() == today
            candidate = (created, str(row[0]), number)
            if current not in selected or candidate > selected[current]:
                selected[current] = candidate

        def read(current: bool) -> Analysis | None:
            if current not in selected:
                return None
            stamp, key, n = selected[current]
            rows = self._request(
                f"/values/'AnalysisHistory'!A{n}:U{n}",
                params={"valueRenderOption": "UNFORMATTED_VALUE"},
            ).get("values", [])
            if not rows or rows[0][:2] != [key, symbol]:
                raise ToolError("AnalysisHistory changed during lookup. Retry.")
            analysis = self._analysis(rows[0])
            if analysis.created_at != stamp:
                raise ToolError("Analysis timestamp changed during lookup. Retry.")
            return analysis

        current = None if force_refresh else read(True)
        if recheck or (current and current.has_context):
            return current, None
        return current, read(False)

    def history(self, symbol: str | None = None, limit: int | None = None) -> list[Analysis]:
        items = []
        for row in reversed(self._rows("AnalysisHistory")):
            if not row or (symbol and row[1] != symbol):
                continue
            items.append(self._analysis(row))
            if len(items) == limit:
                break
        return items

    def completed(self) -> set[tuple[UUID, int]]:
        return {(UUID(row[0]), int(row[2])) for row in self._rows("PredictionResults") if row}

    def save_results(self, results: list[Result]):
        self._append(PredictionResults=[list(r.model_dump(mode="json").values()) for r in results])

    def ledger(self, model: str, now: datetime) -> Ledger:
        if not self.calibration_ready:
            raise ToolError("Run tres-viae migrate-calibration first.")
        ranges = [
            "AnalysisHistory!A2:U",
            "ConfidenceHistory!A2:S",
            "PredictionResults!A2:N",
            "CalibrationHistory!A2:P",
        ]
        data = self._request(
            "/values:batchGet", params={"ranges": ranges, "valueRenderOption": "UNFORMATTED_VALUE"}
        )
        history, scores, labels, versions = [
            block.get("values", []) for block in data["valueRanges"]
        ]
        results = []
        for row in labels:
            if len(row) != len(HEADERS["PredictionResults"]):
                continue
            try:
                results.append(
                    Result.model_validate(dict(zip(HEADERS["PredictionResults"], row, strict=True)))
                )
            except ValidationError:
                continue
        states = []
        for row in versions:
            if len(row) != len(HEADERS["CalibrationHistory"]) or row[5] != CONTEXT_VERSION:
                continue
            try:
                state = State.model_validate_json(row[-1])
            except ValidationError:
                continue
            if state.key == row[0] and state.version == row[12] and state.decision == row[6]:
                states.append(state)
        return Ledger(
            [self._analysis(row) for row in history if row], scores, results, states, model, now
        )

    def save_reviews(self, states: list[State]):
        if not states:
            return
        existing = {row[0] for row in self._rows("CalibrationHistory") if row}
        self._append(
            CalibrationHistory=[
                [
                    s.key,
                    s.checked.isoformat(),
                    s.market,
                    s.days,
                    s.model,
                    CONTEXT_VERSION,
                    s.decision,
                    s.eligible,
                    s.blocks,
                    *s.weights.vector,
                    s.version,
                    s.effective_at.isoformat() if s.effective_at else None,
                    s.trial.candidate.weights.model_dump_json() if s.trial else None,
                    s.model_dump_json(),
                ]
                for s in states
                if s.key not in existing
            ]
        )
