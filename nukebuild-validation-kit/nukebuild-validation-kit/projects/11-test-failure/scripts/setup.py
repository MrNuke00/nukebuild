from pathlib import Path
Path(__file__).resolve().parents[1].joinpath("failure.marker").write_text("created", encoding="utf-8")
