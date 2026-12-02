#!/usr/bin/env python3
# coding: utf-8
"""Mixtape Maker

Find the optimal combination of music tracks to fit on your mixtape size.
Designed for use with the CR-669 Portable Cassette Player and Recorder AKA Phillips TAR5109.

Copyright 2026 Wilbur Jaywright

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

S.D.G."""

import argparse
from bisect import bisect
from datetime import timedelta
import glob
import itertools
import os
from os import path as op
import shutil
import sys
from typing import Sequence
import av
from pydub import AudioSegment

parser = argparse.ArgumentParser(
    description="""
Find the optimal combination of tracks to fit on your mixtape.
Designed for use with the CR-669 Portable Cassette Player and Recorder AKA
Phillips TAR5109.""",
    epilog="S.D.G.",
    formatter_class=argparse.ArgumentDefaultsHelpFormatter,
)

parser.add_argument(
    "-t", "--tape-size", type=int, default=60, help="Tape cassette size (in minutes)"
)
parser.add_argument(
    "-g", "--gap", type=int, default=3, help="Gap (in seconds) between tracks"
)
parser.add_argument(
    "-e",
    "--end-margin",
    type=int,
    default=5 * 60,
    help="Margin of silence (in seconds) at the end to prevent looping",
)
parser.add_argument(
    "-u",
    "--unlock-formats",
    action="store_true",
    help="Allow ANY file with an audio stream, not just CR-669 supported ones",
)
parser.add_argument(
    "-m",
    "--max-power",
    action="store_true",
    help="Search through all combinations at once for best fit, rather than N-tracks sets at a time. Heavier, but may achieve closer to full tape use.",
)
parser.add_argument(
    "-p",
    "--print-only",
    action="store_true",
    help="Only print generated ordering, do not create output folders",
)
parser.add_argument(
    "input_folder",
    nargs="?",
    default="./music",
    help="What folder to search for track options",
)
parser.add_argument(
    "output_folder",
    nargs="?",
    default=".",
    help="Where to place the generated A and B folders",
)

args = parser.parse_args()

EXTENSIONS = "mp3", "wma", "wav"
"""Filename extensions supported by that cassette recorder"""

TAPE_SIDE_SECONDS: int = args.tape_size * 30
"""Size of one tape side in seconds"""

GAP_SEG = AudioSegment.silent(args.gap * 1000)
"""Segment of silence to go between tracks"""

assert shutil.which("ffmpeg"), "This program relies on FFmpeg being on PATH"


def get_duration(filename: str) -> float | None:
    """Determine the audio duration of a media file via FFmpeg, None if no audio"""
    try:
        with av.open(filename) as container:
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                return None
            return float(audio_streams[0].duration * audio_streams[0].time_base)

    except av.error.FFmpegError:
        # FFmpeg could not read this file as media at all
        return None


# Search out files

# One recursive glob over the input folder.
# "**" also returns directories (including the input folder itself),
# and av.open raises on a directory, so keep regular files only.
files = [
    f
    for f in glob.glob(op.join(args.input_folder, "**"), recursive=True)
    if op.isfile(f)
]

# Limit file search to formats supported by the CR-669.
# Match the extension in any letter case, so "Song.Mp3" is included.
# With --unlock-formats, find any files and filter to audio only later.
if not args.unlock_formats:
    files = [f for f in files if op.splitext(f)[1][1:].lower() in EXTENSIONS]

assert files, "No files in allowed formats found"

print("Getting file durations...")
durations_sec = {}
for f in files.copy():
    durations_sec[f] = get_duration(f)

# Remove files of duration zero or without audio
for f, d in durations_sec.copy().items():
    if not d:
        files.remove(f)
        del durations_sec[f]

        # Had an audio stream, but of zero duration
        if d is not None:
            print("Ignoring", f, "because its audio stream is empty.")

totaltime_sec = sum(durations_sec.values())


def get_list_duration(filelist: Sequence[str]) -> float:
    """Calculate the duration of a track file list, with gaps"""
    # The durations of all the files,
    # plus the durations of the gaps between them
    if not filelist:
        return 0
    return sum(durations_sec[f] for f in filelist) + args.gap * (len(filelist) - 1)


print(
    f"Found {len(files)} files, {str(timedelta(seconds=totaltime_sec))} of audio total."
)

print(f"Found {len(files)} files, {timedelta(seconds=totaltime_sec)} of audio total.")
assert durations_sec, "No readable audio files found in the input folder"

assert min(durations_sec.values()) < TAPE_SIDE_SECONDS, (
    "No tracks will fit on tape side"
)

# Ends up being files we didn't use for one, then either side
remaining_files = files.copy()

# Fill each side of the tape to max
print("Finding maximum side packing...")
sides = {"A": [], "B": []}

if args.max_power:
    print(
        "Max search power enabled, finding all combination durations at once per side..."
    )

for side_name in sides:
    # No music left to add
    if not remaining_files:
        break

    if args.max_power:
        # List of all combos must be ordered for bisect search to work
        combos = sorted(
            # Chain the track count lists into one
            itertools.chain.from_iterable(
                # Find all combinations for all track counts
                itertools.combinations(remaining_files, filecount)
                for filecount in range(len(remaining_files), 0, -1)
            ),
            key=get_list_duration,
        )

        # None of the remaining possible combos will work,
        # stop trying to fill whatever sides remain
        if get_list_duration(combos[0]) > TAPE_SIDE_SECONDS:
            break

        # Search the global combo list once, and that's our track list.
        # This subtraction should be safe, because the only way the bisect result
        # could equal 0 is if the bottom of the list were longer than TAPE_SIDE_SECONDS,
        # which we check for above.
        sides[side_name] = combos[
            bisect(combos, TAPE_SIDE_SECONDS, key=get_list_duration) - 1
        ]

    else:
        # Count down from max number of tracks to just one
        for filecount in range(len(remaining_files), 0, -1):
            # Find all the possible combos of X songs, and sort them by length, shortest first
            combos = sorted(
                itertools.combinations(remaining_files, filecount),
                key=get_list_duration,
            )

            # None of these combos will work, skip this file count
            if get_list_duration(combos[0]) > TAPE_SIDE_SECONDS:
                continue

            # At least one combo is short enough, find the longest working one.
            # This subtraction should be safe, because the only way the bisect result
            # could equal 0 is if the bottom of the list were longer than TAPE_SIDE_SECONDS,
            # which we check for above.
            sides[side_name] = combos[
                bisect(combos, TAPE_SIDE_SECONDS, key=get_list_duration) - 1
            ]
            break

    # While we're iterating through the side to remove the files we used,
    # we might as well do the telling the user what's on there
    dur = get_list_duration(sides[side_name])
    print(
        f"Side {side_name}, duration {timedelta(seconds=dur)} seconds, {dur / TAPE_SIDE_SECONDS * 100:.2f}% full:"
    )

    position = 0  # Time progress in the tape, to show position of each track relative to stape start
    for f in sides[side_name]:
        print("\t", timedelta(seconds=position), f)
        position += durations_sec[f] + args.gap
        remaining_files.remove(f)  # Do not use the files from one side on the other

if remaining_files:
    print("Some files could not fit:")
    for f in remaining_files:
        print("\t", f)
else:
    print("All files fit on tape.")

if args.print_only:
    print("Flagged to only print list, no folder generation.")
    sys.exit(0)

for side_name, side in sides.items():
    # Should only happen when the second side is empty
    if not side:
        print("No files for side", side_name, "so not copying.")
        continue

    print(f"Generating folder for side {side_name}...")

    # Folder for this side
    folder = op.join(args.output_folder, side_name)
    os.makedirs(folder, exist_ok=False)

    # Number of tracks on this side
    track_count = len(side)

    # Number of digits the last gap track, and thus all the tracks will need
    digits = len(str(track_count * 2))

    # Copy over the tracks, with numbering to put them in order, and gaps in between
    i = 0
    for i, f in enumerate(side):
        # Tracks are filename numbered 1, 3, 5 and so on
        shutil.copy(f, op.join(folder, f"{i * 2 + 1:0{digits}} {op.basename(f)}"))

        # We are not on the last track, so add a gap
        if i + 1 != track_count:
            # Gaps are filename numbered 2, 4, 6 and so on
            GAP_SEG.export(op.join(folder, f"{i * 2 + 2:0{digits}} blank gap.mp3"))

    # Replace the last gap with one long enough to fill the cassette and then some
    AudioSegment.silent(
        (TAPE_SIDE_SECONDS - get_list_duration(side) + args.end_margin) * 1000
    ).export(op.join(folder, f"{i * 2 + 2:0{digits}} blank loopstop.mp3"))

print("Done.")
