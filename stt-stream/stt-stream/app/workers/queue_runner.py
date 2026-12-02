"""STT-Stream의 클라이언트별 분석 요청을 순차 실행한다."""

import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

from config.settings import (
    BASE_DIR,
    QUEUE_DIR,
    SUPPORTED_AUDIO_EXTENSIONS,
    get_client_dirs,
    validate_client_key,
)

MAIN_PATH = BASE_DIR / "main.py"
LOCK_PATH = QUEUE_DIR / "queue_runner.lock"
QUEUE_FILE_SUFFIX = ".json"


def get_queue_files() -> list[Path]:
    """생성 시각이 포함된 큐 파일을 오래된 순서로 반환한다."""
    return sorted(QUEUE_DIR.glob(f"*{QUEUE_FILE_SUFFIX}"))


def has_ready_files(client_key: str) -> bool:
    """실제 파일과 WAITING 상태가 모두 존재하는지 확인한다."""
    dirs = get_client_dirs(client_key)
    for audio_path in dirs["ready"].iterdir():
        if not audio_path.is_file():
            continue
        if audio_path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
            continue

        status_path = dirs["status"] / f"{audio_path.stem}.json"
        try:
            with status_path.open("r", encoding="utf-8") as file:
                status_data = json.load(file)
            if (
                status_data.get("status") == "WAITING"
                and status_data.get("client_key") == client_key
                and status_data.get("customer_key") == audio_path.stem
            ):
                return True
        except (OSError, ValueError, TypeError):
            continue
    return False


def run_analysis(client_key: str) -> bool:
    """main.py가 종료될 때까지 기다려 클라이언트별 순차 실행을 보장한다."""
    print(f"[QUEUE] 분석 시작: {client_key}", flush=True)
    try:
        result = subprocess.run(
            [sys.executable, str(MAIN_PATH), client_key],
            cwd=str(BASE_DIR),
            check=False,
        )
    except OSError as error:
        print(f"[QUEUE] 분석 실행 실패: {client_key}: {error}", flush=True)
        return False

    if result.returncode != 0:
        print(
            f"[QUEUE] 분석 실패: {client_key} "
            f"(returncode={result.returncode})",
            flush=True,
        )
        return False

    print(f"[QUEUE] 분석 완료: {client_key}", flush=True)
    return True


def process_queue_file(queue_path: Path) -> None:
    """큐 요청 하나를 처리한다. 큐 JSON만 정리하며 음성파일은 건드리지 않는다."""
    try:
        with queue_path.open("r", encoding="utf-8") as file:
            queue_data = json.load(file)
        client_key = validate_client_key(queue_data.get("client_key", ""))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"[QUEUE] 잘못된 큐 파일: {queue_path.name}: {error}", flush=True)
        queue_path.unlink(missing_ok=True)
        return

    print(f"[QUEUE] 요청 발견: {queue_path.name} / {client_key}", flush=True)

    if not has_ready_files(client_key):
        print(f"[QUEUE] WAITING 음성파일 없음: {client_key}", flush=True)
        queue_path.unlink(missing_ok=True)
        return

    success = run_analysis(client_key)
    if not success:
        print(f"[QUEUE] 요청 종료(자동 재실행 없음): {client_key}", flush=True)

    # 실제 분석 오류는 각 worker의 상태 JSON으로 확인한다.
    # 같은 큐 요청을 무한 반복하지 않도록 요청 파일만 제거한다.
    queue_path.unlink(missing_ok=True)


def run_queue() -> None:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[QUEUE] Queue Runner 시작: {QUEUE_DIR}", flush=True)

    while True:
        queue_files = get_queue_files()
        if not queue_files:
            print("[QUEUE] 대기 중인 요청이 없습니다.", flush=True)
            break

        process_queue_file(queue_files[0])
        time.sleep(1)

    print("[QUEUE] Queue Runner 종료", flush=True)


def main() -> None:
    """flock으로 동시에 실행된 runner 중 하나만 큐를 처리한다."""
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    # 잠금 파일은 지우거나 매번 초기화하지 않는다.
    with LOCK_PATH.open("a", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("[QUEUE] 다른 Queue Runner가 이미 실행 중입니다.", flush=True)
            return

        run_queue()


if __name__ == "__main__":
    main()
