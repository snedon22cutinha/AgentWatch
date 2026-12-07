import json

from sqlalchemy import select

from app import cli
from app.models import ModelPricing


async def test_load_pricing_file_creates_global_entries(tmp_path, db, monkeypatch):
    f = tmp_path / "p.json"
    f.write_text(
        json.dumps(
            [
                {
                    "provider": "OpenAI",
                    "model": "cli-model",
                    "input_price_per_mtok": "1",
                    "output_price_per_mtok": "2",
                    "effective_from": "2026-01-01T00:00:00Z",
                }
            ]
        )
    )
    from app.db import session as dbs

    async def run() -> int:
        return await cli._load_pricing(f)

    assert await run() == 1
    row = (await db.scalars(select(ModelPricing))).one()
    assert row.project_id is None and row.provider == "openai" and row.version == 1
    await dbs.dispose_engine()


def test_cli_rejects_bad_file(tmp_path, capsys):
    f = tmp_path / "bad.json"
    f.write_text('[{"provider": "x"}]')
    assert cli.main(["load-pricing", str(f)]) == 1
    assert "error" in capsys.readouterr().err
    assert cli.main(["load-pricing", str(tmp_path / "missing.json")]) == 1
