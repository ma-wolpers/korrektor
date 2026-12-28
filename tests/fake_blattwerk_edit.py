"""A Blattwerk stand-in for editing expectations: same contract, no process, synthetic exam only.

The "`.kbw`" is a JSON file ``{"manifest", "targets"}``, so the tests see real
bytes on disk change. Text is taken over as `plain`; sums are not checked
(that is Blattwerk's job, see the contract test with the real one).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from korrektor.core.domain.blattwerk_edit_contract import EDIT_SCHEMA
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkBridge, BlattwerkUnavailable
from tests.blattwerk_fixtures import manifest

_VALUES = ("points", "path", "cap", "kind")


def kbw_bytes(raw_manifest: dict | None = None) -> bytes:
    """Content of the stand-in `.kbw` for ``raw_manifest`` (default: the synthetic exam)."""
    raw = raw_manifest or manifest()
    targets = [
        {"code": task["code"], "notes": False, "entries": [{"text": e["plain"], **{key: e[key] for key in _VALUES}} for e in task["expectations"]]}
        for task in raw["tasks"]
    ]
    targets.insert(0, {"code": "1", "notes": True, "entries": []})
    return json.dumps({"manifest": raw, "targets": targets}, ensure_ascii=False).encode("utf-8")


class FakeBlattwerk:
    """Replaces the edit calls of `BlattwerkBridge`; records requests and backups."""

    def __init__(self, monkeypatch) -> None:
        self.requests: list[dict] = []
        self.backups: list[str] = []
        self.backup_on = False
        self.backup_fails = False
        self.refusal: dict | None = None
        self.warnings: list[str] = []
        monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, kbw: self._load(kbw)["manifest"])
        monkeypatch.setattr(BlattwerkBridge, "read_expectations", lambda _bridge, kbw: self._view(kbw))
        monkeypatch.setattr(BlattwerkBridge, "edit_expectations", lambda _bridge, kbw, request: self._edit(kbw, request))
        monkeypatch.setattr(BlattwerkBridge, "backup", lambda _bridge, kbw: self._backup(kbw))

    @staticmethod
    def _load(kbw) -> dict:
        return json.loads(Path(kbw).read_bytes())

    @staticmethod
    def _answer(**fields) -> dict:
        return {"schema": EDIT_SCHEMA, "version": 1, "errors": [], **fields}

    def _view(self, kbw) -> dict:
        kinds = [{"key": "formales", "label": "Formales", "symbol": "✏", "deduction_only": False}]
        digest = hashlib.sha256(Path(kbw).read_bytes()).hexdigest()
        return self._answer(digest=digest, kinds=kinds, backup=self.backup_on, **self._load(kbw))

    def _edit(self, kbw, request: dict) -> dict:
        self.requests.append(request)
        if self.refusal is not None:
            return self._answer(errors=[self.refusal])
        raw = self._load(kbw)["manifest"]
        for edit in request["edits"]:
            if edit["notes"]:
                continue
            task = next(task for task in raw["tasks"] if task["code"] == edit["code"])
            task["expectations"] = [
                {"index": position, "label": None, "plain": item["text"], "runs": [{"kind": "text", "text": item["text"], "bold": False, "italic": False}], "deduction": (item["points"] or "").startswith("-"),
                 "kind_symbol": None, "kind_label": None, **{key: item[key] for key in _VALUES}}
                for position, item in enumerate(edit["items"])
            ]
        return self._answer(text=kbw_bytes(raw).decode("utf-8"), manifest=raw, warnings=self.warnings)

    def _backup(self, kbw) -> str:
        if self.backup_fails:
            raise BlattwerkUnavailable("kein Platz")
        self.backups.append(Path(kbw).read_text(encoding="utf-8"))
        return "sicherung.kbw"
