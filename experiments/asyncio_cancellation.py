"""What gather and TaskGroup do with sibling tasks; the evidence for decision 0003.

Run: `uv run python experiments/asyncio_cancellation.py`. Output on CPython 3.13.11, 2026-12-21:

    outer cancel, gather: {'a': 'cancelled', 'b': 'cancelled'}
    child error, gather: sibling c = still running
    child error, TaskGroup: sibling d = cancelled
"""

import asyncio
import contextlib

state: dict[str, str] = {}


async def hang(name: str) -> None:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        state[name] = "cancelled"
        raise


async def boom() -> None:
    await asyncio.sleep(0.01)
    raise RuntimeError


async def outer_gather() -> None:
    _ = await asyncio.gather(hang("a"), hang("b"))


async def main() -> None:
    task = asyncio.create_task(outer_gather())
    await asyncio.sleep(0.05)
    _ = task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    print("outer cancel, gather:", state)

    state.clear()
    sibling = asyncio.ensure_future(hang("c"))
    with contextlib.suppress(RuntimeError):
        _ = await asyncio.gather(sibling, boom())
    await asyncio.sleep(0.05)
    print("child error, gather: sibling c =", state.get("c", "still running"))
    _ = sibling.cancel()

    state.clear()
    try:
        async with asyncio.TaskGroup() as group:
            _ = group.create_task(hang("d"))
            _ = group.create_task(boom())
    except* RuntimeError:
        pass
    print("child error, TaskGroup: sibling d =", state.get("d"))


if __name__ == "__main__":
    asyncio.run(main())
