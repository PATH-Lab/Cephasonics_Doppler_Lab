#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from cusdk_io import find_pwd_dump_files, load_channel_capture, load_pwd, load_pwd_dump


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folders", nargs="+", type=Path)
    p.add_argument(
        "--pwi-parameters",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "pwi_parameters.json",
    )
    args = p.parse_args()
    pwi_parameters = json.loads(args.pwi_parameters.read_text(encoding="utf-8"))
    for folder in args.folders:
        if list(folder.glob("STAGE1_*.dat")):
            data, loaded_parameters = load_channel_capture(folder, pwi_parameters)
            print(
                f"PASS {folder}: PWI shape={data.shape}, dtype={data.dtype}, "
                f"format={loaded_parameters['data_file_format']}"
            )
        elif (folder / "acquisition_manifest.json").is_file():
            data, _ = load_pwd(folder)
            print(f"PASS {folder}: PWD shape={data.shape}, dtype={data.dtype}")
        elif find_pwd_dump_files(folder):
            data, manifest = load_pwd_dump(folder)
            print(
                f"PASS {folder}: manual PWD shape={data.shape} (ensembles x lines x pulses), "
                f"PRF={manifest.get('prf_hz')} Hz, XML={(folder / 'input.xml').is_file()}"
            )
        else:
            raise ValueError(f"No recognized PWI or PWD acquisition files in {folder}")


if __name__ == "__main__":
    main()
