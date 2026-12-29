"""Schedule and run hourly PNCP collection on macOS with launchd."""
import argparse
import fcntl
import json
import os
import plistlib
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

DEFAULT_LABEL = "com.edital-aberto.collect"
DEFAULT_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def read_token(path: Path) -> str:
    st = path.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"token file is not a regular file: {path}")
    if st.st_mode & 0o077:
        raise PermissionError(f"token file must not be accessible to group or others (chmod 600): {path}")
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError(f"token file is empty: {path}")
    return token


def build_plist(
    *,
    label: str,
    python: Path,
    script: Path,
    store: str,
    token_file: Path,
    lock_file: Path,
    log_dir: Path,
    minute: int = 17,
    tessdata: Path | None = None,
    seconds: int | None = None,
) -> dict:
    if not 0 <= minute <= 59:
        raise ValueError(f"minute must be between 0 and 59, got {minute}")
    argv = [
        str(python),
        str(script),
        "run",
        "--store",
        store,
        "--token-file",
        str(token_file),
        "--lock-file",
        str(lock_file),
    ]
    if tessdata is not None:
        argv.extend(["--tessdata", str(tessdata)])
    if seconds is not None:
        argv.extend(["--seconds", str(seconds)])
    return {
        "Label": label,
        "ProgramArguments": argv,
        "StartCalendarInterval": {"Minute": minute},
        "RunAtLoad": False,
        "EnvironmentVariables": {"PATH": DEFAULT_PATH},
        "StandardOutPath": str(log_dir / "stdout.log"),
        "StandardErrorPath": str(log_dir / "stderr.log"),
    }


def run_once(
    *,
    store: str,
    token_file: Path,
    lock_file: Path,
    python: Path = Path(sys.executable),
    tessdata: Path | None = None,
    seconds: int | None = None,
    work_root: Path | None = None,
) -> int:
    token = read_token(token_file)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with lock_file.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"skipped": "already running"}), flush=True)
            return 0
        env = os.environ | {"HF_TOKEN": token}
        if tessdata is not None:
            env["TESSDATA_PREFIX"] = str(tessdata)
        if work_root is not None:
            work_root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="edital-aberto-", dir=work_root) as work:
            cmd = [str(python), "-m", "edital_aberto.daily", work, "--store", store]
            if seconds is not None:
                cmd.extend(["--seconds", str(seconds)])
            return subprocess.run(cmd, env=env, check=False).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="run one locked collection cycle reading HF_TOKEN from a 0600 file")
    run_p.add_argument("--store", required=True, help="hf:CONTA, or a local folder")
    run_p.add_argument("--token-file", type=Path, required=True, help="0600 file containing HF_TOKEN")
    run_p.add_argument("--lock-file", type=Path, required=True, help="lock file preventing overlapping local runs")
    run_p.add_argument("--python", type=Path, default=Path(sys.executable), help="Python interpreter to invoke")
    run_p.add_argument("--tessdata", type=Path, help="directory containing Tesseract language data")
    run_p.add_argument("--seconds", type=int, help="override collection time budget in seconds")
    run_p.add_argument("--work-root", type=Path, help="parent directory for temporary work folders")

    plist_p = sub.add_parser("plist", help="render a macOS launchd LaunchAgent plist")
    plist_p.add_argument("--label", default=DEFAULT_LABEL, help="launchd agent label")
    plist_p.add_argument("--python", type=Path, required=True, help="Python interpreter with edital-aberto[daily]")
    plist_p.add_argument("--script", type=Path, default=Path(__file__).resolve(), help="path to macos_schedule.py")
    plist_p.add_argument("--store", required=True, help="hf:CONTA, or a local folder")
    plist_p.add_argument("--token-file", type=Path, required=True, help="0600 file containing HF_TOKEN")
    plist_p.add_argument("--lock-file", type=Path, required=True, help="lock file path")
    plist_p.add_argument("--log-dir", type=Path, required=True, help="directory for stdout.log and stderr.log")
    plist_p.add_argument("--minute", type=int, default=17, help="minute of each hour to start (0-59)")
    plist_p.add_argument("--tessdata", type=Path, help="directory containing Tesseract language data")
    plist_p.add_argument("--seconds", type=int, help="override collection time budget in seconds")
    plist_p.add_argument("--output", type=Path, help="write XML plist to this file instead of stdout")

    args = parser.parse_args(argv)
    if args.command == "run":
        return run_once(
            store=args.store,
            token_file=args.token_file,
            lock_file=args.lock_file,
            python=args.python,
            tessdata=args.tessdata,
            seconds=args.seconds,
            work_root=args.work_root,
        )
    payload = build_plist(
        label=args.label,
        python=args.python,
        script=args.script,
        store=args.store,
        token_file=args.token_file,
        lock_file=args.lock_file,
        log_dir=args.log_dir,
        minute=args.minute,
        tessdata=args.tessdata,
        seconds=args.seconds,
    )
    rendered = plistlib.dumps(payload)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(rendered)
    else:
        sys.stdout.buffer.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
