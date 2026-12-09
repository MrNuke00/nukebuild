from pathlib import Path
Path(__file__).resolve().parents[1].joinpath("fixture.marker").write_text("ready", encoding="utf-8")
