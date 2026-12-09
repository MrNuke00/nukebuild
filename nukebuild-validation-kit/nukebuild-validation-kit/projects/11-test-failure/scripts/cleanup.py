from pathlib import Path
p = Path(__file__).resolve().parents[1] / "failure.marker"
if p.exists():
    p.unlink()
