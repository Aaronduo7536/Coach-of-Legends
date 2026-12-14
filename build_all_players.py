"""
build_all_players.py

Builds one features database per tracked account (data/features/<folder>.db) so the Classifier can show each one.
For each account: build_features.py <folder>  then  analyze_features.py   (output path comes from FEATURES_DB).
Usage:  python build_all_players.py [folder ...]      (no folders = every tracked account)
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYERS_DIR = os.path.join(HERE, "data", "players")
OUT_DIR = os.path.join(HERE, "data", "features")


def tracked_folders():
    names = []
    for name in sorted(os.listdir(PLAYERS_DIR)):
        if os.path.isdir(os.path.join(PLAYERS_DIR, name)):
            names.append(name)
    return names


def build_one(folder):
    out_path = "data/features/" + folder + ".db"
    env = dict(os.environ)
    env["FEATURES_DB"] = out_path
    start = time.time()
    print("[build_all] %s: build_features ..." % folder)
    subprocess.run([sys.executable, "build_features.py", folder], cwd=HERE, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    print("[build_all] %s: analyze_features ..." % folder)
    subprocess.run([sys.executable, "analyze_features.py"], cwd=HERE, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    print("[build_all] %s done in %.0f s" % (folder, time.time() - start))


if __name__ == "__main__":
    os.makedirs(OUT_DIR, exist_ok=True)
    wanted = sys.argv[1:] if len(sys.argv) > 1 else tracked_folders()
    for folder in wanted:
        build_one(folder)
