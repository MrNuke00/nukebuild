from pathlib import Path
assert Path(__file__).resolve().parents[1].joinpath("fixture.marker").read_text(encoding="utf-8") == "ready"
