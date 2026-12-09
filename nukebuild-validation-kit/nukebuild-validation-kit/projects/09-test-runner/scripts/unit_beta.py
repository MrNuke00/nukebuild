from pathlib import Path
assert Path(__file__).resolve().parents[1].joinpath("fixture.marker").exists()
