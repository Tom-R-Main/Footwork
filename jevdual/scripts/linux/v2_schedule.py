"""Print the registered balanced 24-run order for the v2 persistent-pacing series."""

ARMS = ("flow", "pflow", "pmixed")
LAYOUTS = ("harbor", "folio")


def schedule() -> list[str]:
    """Return 24 runs: 3 arms x 2 layouts x 4 blocks ``[A, B, rev(A), rev(B)]``."""
    def block(arms: tuple[str, ...], first: int) -> list[str]:
        return [f"{arms[i % 3]}_{LAYOUTS[(first + i) % 2]}" for i in range(6)]

    a = block(("flow", "pflow", "pmixed"), 0)
    b = block(("flow", "pmixed", "pflow"), 1)
    return a + b + a[::-1] + b[::-1]


if __name__ == "__main__":
    print(*schedule())
