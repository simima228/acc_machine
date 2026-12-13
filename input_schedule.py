from collections import deque


def checked_schedule(events):
    if isinstance(events, (str, bytes, dict)) or not hasattr(events, "__iter__"):
        raise ValueError("expected an input schedule of [tick, byte] pairs")
    schedule = deque[tuple[int, int]]()
    min_tick = 1
    for index, event in enumerate(events):
        if not isinstance(event, (list, tuple)) or len(event) != 2:
            raise ValueError(f"input[{index}]: expected [tick, byte]")
        tick, byte = event
        if type(tick) is not int or tick < min_tick:
            raise ValueError(f"input[{index}]: tick must be an integer >= {min_tick}")
        if type(byte) is not int or not 0 <= byte <= 255:
            raise ValueError(f"input[{index}]: byte must be an integer in 0..255")
        schedule.append((tick, byte))
        min_tick = tick + 1
    return schedule
