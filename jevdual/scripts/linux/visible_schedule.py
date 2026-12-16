"""Print the registered order of the 40 visible-pacing attempts."""


def schedule():
    def wave(arms, first):
        return [f"{arms[i % 5]}_{('harbor', 'folio')[(first+i) % 2]}" for i in range(10)]

    a = wave(["flow", "verify", "early", "mixed", "discard"], 0)
    b = wave(["verify", "flow", "discard", "mixed", "early"], 1)
    return a + b + a[::-1] + b[::-1]


if __name__ == "__main__":
    print(*schedule())
