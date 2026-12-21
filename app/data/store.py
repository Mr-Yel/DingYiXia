"""本机配置与备份文件的读写。"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from app.core import Security, Settings

MAX_BACKUP = 8 * 1024 * 1024
LAYOUTS = ("full", "line", "mini")
SURFACES = ("glass", "light", "dark", "clear")
ALERT_MODES = ("tray", "popup", "flash")


def default_look() -> dict:
    return {"layout": "full", "surface": "glass", "scale": 100, "opacity": 100, "white": False}


def discreet_look() -> dict:
    return {"layout": "mini", "surface": "clear", "scale": 70, "opacity": 45, "white": False}


def valid_look(look: object) -> bool:
    if not isinstance(look, dict):
        return False
    scale, opacity = look.get("scale"), look.get("opacity")
    return (
        look.get("layout") in LAYOUTS
        and look.get("surface") in SURFACES
        and isinstance(scale, (int, float)) and not isinstance(scale, bool) and 55 <= scale <= 150
        and isinstance(opacity, (int, float)) and not isinstance(opacity, bool) and 10 <= opacity <= 100
        and isinstance(look.get("white", False), bool)
    )


def normalize_look(look: dict) -> dict:
    return {
        "layout": look["layout"], "surface": look["surface"],
        "scale": int(round(look["scale"])), "opacity": int(round(look["opacity"])),
        "white": bool(look.get("white", False)),
    }


APP_DIR_NAME = "DingYiXia"
LEGACY_DIR_NAME = "PeekPy"
HOME_ENV = "DINGYIXIA_HOME"


def _local_app_data() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local)


def data_dir() -> Path:
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override)
    return _local_app_data() / APP_DIR_NAME


def settings_path() -> Path:
    return data_dir() / "settings.json"


def legacy_settings_path() -> Path | None:
    """旧版（PeekPy 目录）配置文件路径；设置了 DINGYIXIA_HOME 时不参与迁移。"""
    if os.environ.get(HOME_ENV):
        return None
    return _local_app_data() / LEGACY_DIR_NAME / "settings.json"


def migrate_legacy_settings(path: Path) -> bool:
    """新配置不存在而旧版配置存在时复制一份过去（旧文件保留不删）。"""
    legacy = legacy_settings_path()
    if path.exists() or legacy is None or not legacy.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.write_bytes(legacy.read_bytes())
    except OSError:
        return False
    return True


def default_prefs() -> dict:
    return {
        "current": None,
        "watch": [],
        "names": {},
        "holdings": {},
        "alerts": {},
        "alertMode": "tray",
        "look": default_look(),
        "previous": None,
        "showProfit": True,
        "showReturn": True,
        "shortcut": True,
        "unread": False,
        "latest": "",
        "x": None,
        "y": None,
    }


def settings_from_json(raw: object) -> Settings:
    if not isinstance(raw, dict):
        raise ValueError("持仓记录格式有误。")
    entries, rate, minimum = raw.get("entries"), raw.get("rate"), raw.get("minimum")
    same_day = raw.get("sameDay")
    if not isinstance(entries, str) or not isinstance(rate, str) or not isinstance(minimum, str):
        raise ValueError("持仓记录字段不完整。")
    if same_day is not None and not isinstance(same_day, bool):
        raise ValueError("持仓记录字段类型有误。")
    return Settings(entries=entries, rate=rate, minimum=minimum, same_day=same_day)


def settings_to_json(s: Settings) -> dict:
    out = {"entries": s.entries, "rate": s.rate, "minimum": s.minimum}
    if s.same_day is not None:
        out["sameDay"] = s.same_day
    return out


def _validate_holdings(items: object, now: datetime) -> dict[str, Settings]:
    if not isinstance(items, dict):
        raise ValueError("持仓记录格式有误。")
    result: dict[str, Settings] = {}
    for key, raw in items.items():
        s = Security.parse(key)
        if s is None or s.id != key:
            raise ValueError(f"持仓记录含无效代码：{key}")
        settings = settings_from_json(raw)
        settings.parse(now, s)
        result[key] = settings
    return result


def load_prefs(path: Path, now: datetime) -> dict:
    if not path.exists():
        return default_prefs()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"本地配置无法解析：{exc}") from None
    if not isinstance(data, dict):
        raise ValueError("本地配置格式有误。")
    prefs = default_prefs()

    watch_raw = data.get("watch", [])
    if not isinstance(watch_raw, list):
        raise ValueError("本地配置格式有误。")
    watch: list[str] = []
    for item in watch_raw:
        s = Security.parse(item) if isinstance(item, str) else None
        if s is None or s.id != item:
            raise ValueError(f"自选列表含无效代码：{item}")
        if item not in watch:
            watch.append(item)
    prefs["watch"] = watch[:12]

    current = data.get("current")
    if current is not None:
        s = Security.parse(current) if isinstance(current, str) else None
        if s is None or s.id != current:
            raise ValueError("本地配置的当前代码无效。")
        prefs["current"] = current if current in watch else (watch[0] if watch else None)
    elif watch:
        prefs["current"] = watch[0]

    names = data.get("names", {})
    if isinstance(names, dict):
        prefs["names"] = {str(k): str(v) for k, v in names.items() if isinstance(v, str)}
    prefs["holdings"] = {
        k: settings_to_json(v) for k, v in _validate_holdings(data.get("holdings", {}), now).items()
    }

    alerts = data.get("alerts", {})
    if isinstance(alerts, dict):
        clean = {}
        for key, raw in alerts.items():
            if not isinstance(raw, dict):
                continue
            s = Security.parse(key)
            if s is None or s.id != key:
                continue
            out = {}
            for side in ("high", "low"):
                v = raw.get(side)
                if isinstance(v, str) and v:
                    out[side] = v
            if out:
                clean[key] = out
        prefs["alerts"] = clean

    if "ui" in data and isinstance(data["ui"], dict):
        # 旧版（上一版自选界面）配置迁移
        ui = data["ui"]
        opacity = ui.get("opacity", 100)
        prefs["look"] = normalize_look({
            "layout": "mini" if ui.get("mini") else "full",
            "surface": "dark" if ui.get("theme") == "dark" else "light",
            "scale": 100,
            "opacity": int(opacity) if isinstance(opacity, (int, float)) and 10 <= opacity <= 100 else 100,
            "white": False,
        })
        prefs["x"] = ui.get("x") if isinstance(ui.get("x"), int) else None
        prefs["y"] = ui.get("y") if isinstance(ui.get("y"), int) else None
    else:
        look = data.get("look", default_look())
        prefs["look"] = normalize_look(look) if valid_look(look) else default_look()
        previous = data.get("previous")
        prefs["previous"] = normalize_look(previous) if valid_look(previous) else None
        prefs["showProfit"] = bool(data.get("showProfit", True))
        prefs["showReturn"] = bool(data.get("showReturn", True))
        prefs["x"] = data.get("x") if isinstance(data.get("x"), int) else None
        prefs["y"] = data.get("y") if isinstance(data.get("y"), int) else None

    mode = data.get("alertMode")
    prefs["alertMode"] = mode if mode in ALERT_MODES else "tray"
    prefs["shortcut"] = bool(data.get("shortcut", True))
    prefs["unread"] = bool(data.get("unread", False))
    latest = data.get("latest", "")
    prefs["latest"] = latest if isinstance(latest, str) else ""
    return prefs


def save_prefs(path: Path, prefs: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(prefs, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def export_backup(prefs: dict, path: Path) -> int:
    holdings: dict[str, dict] = {}
    for key, raw in prefs.get("holdings", {}).items():
        s = settings_from_json(raw)
        if s.entries.strip() or s.rate or s.minimum or s.same_day is not None:
            holdings[key] = settings_to_json(s)
    if not holdings:
        raise ValueError("暂时没有可导出的持仓设置。")
    path.write_text(json.dumps({"format": 1, "holdings": holdings}, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(holdings)


def import_backup(path: Path, now: datetime) -> dict[str, Settings]:
    if path.stat().st_size > MAX_BACKUP:
        raise ValueError("备份超过 8 MB。")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("无法识别备份文件。") from None
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("holdings"), dict):
        raise ValueError("无法识别备份格式。")
    items = data["holdings"]
    if not 1 <= len(items) <= 1000:
        raise ValueError("备份需包含 1–1000 个代码。")
    return _validate_holdings(items, now)
