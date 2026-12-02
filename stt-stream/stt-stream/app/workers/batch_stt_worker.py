import json
import sys
import time
from pathlib import Path

from app.stt.audio_service import AudioService
from app.stt.whisper_service import WhisperService
from config.settings import SUPPORTED_AUDIO_EXTENSIONS, get_client_dirs


def update_status(
    status_dir: Path,
    client_key: str,
    customer_key: str,
    filename: str,
    status: str,
    message: str,
) -> None:
    """기존 상태 파일의 부가 정보를 유지하면서 처리 상태를 갱신한다."""
    status_path = status_dir / f"{customer_key}.json"
    data = {}
    if status_path.exists():
        try:
            with status_path.open("r", encoding="utf-8") as file:
                existing = json.load(file)
            if isinstance(existing, dict):
                data = existing
        except (OSError, ValueError):
            pass

    data.update({
        "client_key": client_key,
        "customer_key": customer_key,
        "filename": filename,
        "status": status,
        "message": message,
    })
    with status_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def is_waiting(status_dir: Path, customer_key: str) -> bool:
    """분석 대기 상태인 파일만 처리한다."""
    status_path = status_dir / f"{customer_key}.json"
    try:
        with status_path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        return isinstance(data, dict) and data.get("status") == "WAITING"
    except (OSError, ValueError):
        return False


def main() -> None:
    if len(sys.argv) < 2:
        print("[STT] 사용법: python -m app.workers.batch_stt_worker <client_key>")
        sys.exit(1)

    client_key = sys.argv[1].strip()
    try:
        dirs = get_client_dirs(client_key)
    except ValueError as error:
        print(f"[STT] client_key 오류: {error}")
        sys.exit(1)

    ready_dir = dirs["ready"]
    work_dir = dirs["work"]
    status_dir = dirs["status"]

    # 녹취 서버 원본과 무관한 DGX 다운로드 복사본만 읽는다.
    audio_files = sorted(
        path for path in ready_dir.iterdir()
        if path.is_file()
        and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
        and is_waiting(status_dir, path.stem)
    )

    if not audio_files:
        print(f"[STT] 분석 대기 파일이 없습니다. ({client_key})")
        return

    print(f"[STT] 처리 대상: {len(audio_files)}개")
    whisper = WhisperService()
    failed_count = 0

    for source_path in audio_files:
        customer_key = source_path.stem
        filename = source_path.name
        wav_path = work_dir / f"{customer_key}.wav"
        work_path = work_dir / f"{customer_key}.json"
        start_time = time.time()

        try:
            # 상태가 바뀌었다면 중복 처리하지 않는다.
            if not is_waiting(status_dir, customer_key):
                continue

            print(f"[STT] 시작: {filename}")
            if work_path.exists() or wav_path.exists():
                raise RuntimeError(
                    "기존 작업 파일이 존재합니다. 재분석 절차 없이 덮어쓰지 않습니다."
                )

            update_status(
                status_dir, client_key, customer_key, filename,
                "STT_PROCESSING", "음성을 텍스트로 변환하고 있습니다.",
            )

            # WAV는 Pyannote 단계에서도 사용하므로 여기서 삭제하지 않는다.
            AudioService.convert_to_wav(source_path, wav_path)
            stt_result = whisper.transcribe(str(wav_path))
            stt_seconds = round(time.time() - start_time, 2)

            work_data = {
                "client_key": client_key,
                "customer_key": customer_key,
                "source_file": filename,
                "audio_path": str(source_path),
                "wav_path": str(wav_path),
                "transcript": stt_result.get("text", ""),
                "segments": stt_result.get("segments", []),
                "stt_seconds": stt_seconds,
                "diarization": [],
                "dialogue": [],
            }
            with work_path.open("x", encoding="utf-8") as file:
                json.dump(work_data, file, ensure_ascii=False, indent=2)

            update_status(
                status_dir, client_key, customer_key, filename,
                "STT_DONE", "STT 처리가 완료되었습니다.",
            )
            print(f"[STT] 완료: {filename} ({stt_seconds}초)")

        except Exception as error:
            failed_count += 1
            print(f"[STT] 실패: {filename}: {error}")
            update_status(
                status_dir, client_key, customer_key, filename,
                "FAILED", str(error),
            )
            # 실패 시 DGX 복사본과 작업 파일을 남겨 재시도 및 원인 확인에 사용한다.

    if failed_count:
        print(f"[STT] 실패 건수: {failed_count}")


if __name__ == "__main__":
    main()
