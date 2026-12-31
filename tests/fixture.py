"""Deterministic million-call local fixture. Pass a new, empty benchmark directory."""

import json
from pathlib import Path
import sys
from datetime import datetime, timezone, timedelta
import zstandard


def create(target):
    if target.exists() and any(target.iterdir()):
        raise SystemExit("The benchmark directory must be empty")
    target.mkdir(parents=True, exist_ok=True)
    root = target / "codex"
    folder = root / "sessions"
    archive = root / "archived_sessions"
    archive.mkdir(parents=True)
    folder.mkdir()
    base = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(
        seconds=30 * 1000000 + 60
    )
    z = zstandard.ZstdCompressor(level=1)
    for j in range(1000):
        b = bytearray()

        def event(t, k, p):
            b.extend(
                json.dumps(
                    {"timestamp": t.isoformat(), "type": k, "payload": p},
                    separators=(",", ":"),
                ).encode()
            )
            b.extend(b"\n")

        t = base + timedelta(seconds=30000 * j)
        event(
            t,
            "session_meta",
            dict(
                id=f"bench-{j}",
                cwd=f"C:/demo/project-{j % 50:02}",
                model_provider="openai",
                creator_account_id=f"sample-{j % 2}",
                auth_mode="chatgpt",
            ),
        )
        for i in range(1000):
            n = j * 1000 + i
            if i % 250 == 0:
                event(
                    t,
                    "turn_context",
                    dict(
                        model=[
                            "gpt-6.3-astra",
                            "gpt-6.1-terra",
                            "gpt-6-luna",
                            "gpt-6.2-sol",
                        ][(j + i // 250) % 4],
                        effort=["high", "medium", "low"][j % 3],
                        turn_id=f"turn-{n}",
                    ),
                )
            data = dict(
                type="token_count",
                info=dict(
                    last_token_usage={
                        "input_tokens": 1000 + n % 3000,
                        "cached_input_tokens": n % 700,
                        "output_tokens": 100 + n % 50,
                        "reasoning_output_tokens": 10,
                    }
                ),
            )
            if n % 50 == 0:
                data["rate_limits"] = dict(
                    limit_id="codex",
                    plan_type="pro",
                    primary=dict(
                        window_minutes=10080,
                        used_percent=round((n % 20160) / 20160 * 87, 1),
                        resets_at=int(base.timestamp()) + (n // 20160 + 1) * 604800,
                    ),
                )
            event(t, "event_msg", data)
            t += timedelta(seconds=30)
        if j < 800:
            (archive / f"demo-{j}.jsonl.zst").write_bytes(z.compress(b))
        else:
            (folder / f"demo-{j}.jsonl").write_bytes(b)
    (target / "fixture.json").write_text(
        json.dumps(
            dict(
                start=base.isoformat(),
                records=1000000,
                total=sum(1100 + i % 3000 + i % 50 for i in range(1000000)),
            )
        )
    )
    print("Created 1,000,000 calls in 1,000 files including 800 compressed logs.")


if __name__ == "__main__":
    create(Path(sys.argv[1]).resolve())
