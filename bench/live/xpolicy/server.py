"""Local, single-evaluator WebSocket endpoint for the full RUA agent."""

import argparse
import asyncio
import os
from pathlib import Path

from .bridge import Endpoint


async def serve(args):
    from client_server.ws.model_server import PolicyServer, PolicyServerConfig

    if args.platform == "robodojo":
        from ..robodojo.policy import make_rua_policy
    else:
        from ..robotwin.policy import make_rua_policy
    run = Path(os.environ["RUA_RUN_DIR"])
    run.mkdir(exist_ok=True, parents=True)
    policy = make_rua_policy(
        root=args.root,
        side=args.side,
        horizon=args.horizon,
        allow_rgb_estimate=args.allow_rgb_estimate,
        **({"allow_unobserved_start": True} if args.allow_unobserved_start else {}),
    )
    endpoint = Endpoint(policy, run / "commands.jsonl")
    server = PolicyServer(
        endpoint, PolicyServerConfig(host="127.0.0.1", port=args.port)
    )
    await server.start()
    try:
        print(server.url, flush=True)
        await asyncio.Event().wait()
    finally:
        await server.stop()
        endpoint.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("robodojo", "robotwin"), required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--side", choices=("left", "right"), required=True)
    parser.add_argument("--port", type=int, default=19274)
    parser.add_argument("--horizon", type=int, required=True)
    parser.add_argument("--allow-rgb-estimate", action="store_true")
    parser.add_argument("--allow-unobserved-start", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.horizon < 1:
        parser.error("invalid port or horizon")
    if args.allow_unobserved_start and (
        args.platform != "robotwin" or not args.allow_rgb_estimate
    ):
        parser.error("unobserved start requires RoboTwin with --allow-rgb-estimate")
    asyncio.run(serve(args))


if __name__ == "__main__":
    main()
