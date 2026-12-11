#!/usr/bin/env python3
"""Which roads and barriers a car may use (build_data.car_allowed / barrier_blocks).

    python3 -I build/test_rules.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_data import barrier_blocks, car_allowed  # noqa: E402

ROADS = [
    ({}, True),
    ({'access': 'no'}, False),
    ({'access': 'private'}, False),
    ({'access': 'destination'}, True),
    ({'access': 'customers'}, True),
    ({'access': 'no', 'motor_vehicle': 'yes'}, True),          # the most specific key wins
    ({'access': 'yes', 'motorcar': 'no'}, False),
    ({'vehicle': 'no'}, False),
    ({'motor_vehicle': 'agricultural'}, False),
    ({'motor_vehicle': 'agricultural;forestry'}, False),
    ({'access': 'permit'}, False),
    ({'motor_vehicle': 'destination'}, True),
    ({'abandoned': 'yes'}, False),
    ({'disused': 'yes'}, False),
    ({'area': 'yes'}, False),
    ({'construction': 'widening'}, True),                     # open road with roadworks nearby
    ({'motor_vehicle:conditional': 'no @ (Mo-Fr 06:30-08:00)'}, True),   # time-limited: not modelled
]

BARRIERS = [
    ({}, False),
    ({'barrier': 'gate'}, False),
    ({'barrier': 'lift_gate'}, False),
    ({'barrier': 'cattle_grid'}, False),
    ({'barrier': 'gate', 'access': 'private'}, True),
    ({'barrier': 'gate', 'access': 'no'}, True),
    ({'barrier': 'bollard'}, True),
    ({'barrier': 'block'}, True),
    ({'barrier': 'jersey_barrier'}, True),
    ({'barrier': 'chain'}, True),
    ({'barrier': 'yes'}, True),
    ({'barrier': 'coupure'}, False),                           # opening in a flood wall
    ({'barrier': 'bollard', 'motor_vehicle': 'yes'}, False),  # removable bollard open to cars
    ({'barrier': 'gate', 'access': 'no', 'motor_vehicle': 'yes'}, False),
]


def main():
    bad = 0
    for tags, want in ROADS:
        if car_allowed(tags) != want:
            print('road', tags, 'expected', want); bad += 1
    for tags, want in BARRIERS:
        if barrier_blocks(tags) != want:
            print('barrier', tags, 'expected blocks =', want); bad += 1
    print(f'rules: {len(ROADS) + len(BARRIERS) - bad}/{len(ROADS) + len(BARRIERS)} ok')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
