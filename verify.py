"""Offline checks for recorded DYP-C01B UART frames."""
import csv
from pathlib import Path
from statistics import mean
from locator import decode
from receiver import parse

DATA = Path(__file__).parent / "data"


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def check():
    frames = read(DATA / "sync.csv")
    valid = 0
    for row in frames:
        packet = bytes.fromhex(row["response_hex"])
        assert len(packet) == 13 and sum(packet[:-1]) % 256 == packet[-1]
        try:
            result = decode(packet, 30, "mm")
        except ValueError:
            assert abs(int.from_bytes(packet[4:6], "big") -
                       int.from_bytes(packet[6:8], "big")) > 300
        else:
            assert abs(result[-1] - float(row["center_cm"])) < 0.0001
            valid += 1
    print("Sync positions:", valid, "/", len(frames))
    assert valid == 25 and len(frames) == 30

    for row in read(DATA / "bidirectional.csv"):
        tx = bytes.fromhex(row["TX"])
        rx = bytes.fromhex(row["COM4" if row["sender"] == "3" else "COM3"])
        assert list(parse(bytearray(rx))) == [("單位元組", rx)]
        assert tx[-2] == rx[-2]
        print("Matched payload:", tx[-2])

    for ref, stamp in zip(read(DATA / "spacing_compare.csv"),
                          ["202826", "204454", "205236"], strict=True):
        rows = read(next(DATA.glob(f"fixed*_{stamp}_*.csv")))
        span = int(ref["span_cm"])
        packets = [bytes.fromhex(r["response_hex"]) for r in rows]
        results = [decode(p, span, "mm") for p in packets]
        distance = mean(r[-1] for r in results)
        assert len(results) == 10
        assert abs(distance - float(ref["center_cm"])) < 0.0001
        assert len(set(packets)) == int(ref["distinct_packets"])
        print(f"{span} cm: mean range {distance:.2f} cm, {len(set(packets))} unique frames")


if __name__ == "__main__":
    check()
