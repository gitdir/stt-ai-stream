"""STT-Stream 상담 녹취 분석 실행 진입점."""

import subprocess
import sys
import time

from config.settings import BASE_DIR, validate_client_key


OLLAMA_MODEL = "qwen3.5:35b"


def stop_qwen() -> None:
    """Whisper 실행 전 Ollama의 Qwen 모델을 내려 GPU 메모리를 확보한다."""
    print("\n" + "=" * 60)
    print("[MAIN] Qwen GPU 메모리 해제")
    print("=" * 60)

    try:
        result = subprocess.run(
            ["ollama", "stop", OLLAMA_MODEL],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        print(f"[MAIN] Qwen 종료 명령 실행 실패: {error}")
        return

    if result.returncode != 0:
        print(f"[MAIN] Qwen 종료 명령 실패: {result.stderr.strip()}")
    else:
        print("[MAIN] Qwen 종료 요청 완료")

    time.sleep(2)


def run_worker(module_name: str, client_key: str) -> None:
    """각 분석 단계를 별도 프로세스로 실행해 종료 시 GPU 메모리를 반환한다."""
    print("\n" + "=" * 60)
    print(f"[MAIN] {module_name} 시작")
    print(f"[MAIN] client_key: {client_key}")
    print("=" * 60)

    subprocess.run(
        [sys.executable, "-m", module_name, client_key],
        cwd=str(BASE_DIR),
        check=True,
    )

    print(f"\n[MAIN] {module_name} 종료")


def main() -> None:
    if len(sys.argv) != 2:
        print("[MAIN] 사용법: python /opt/stt-stream/main.py <client_key>")
        sys.exit(1)

    try:
        client_key = validate_client_key(sys.argv[1])
    except ValueError as error:
        print(f"[MAIN] client_key 오류: {error}")
        sys.exit(1)

    print("\n" + "=" * 60)
    print(f"[MAIN] 분석 시작 (client_key={client_key})")
    print("=" * 60)

    # Whisper 실행 전 기존 Qwen 메모리 해제 흐름을 유지한다.
    stop_qwen()

    # 단계별 프로세스를 순서대로 실행한다.
    # 다운로드 MP3 및 임시 WAV의 정리는 개별 worker에서 처리한다.
    run_worker("app.workers.batch_stt_worker", client_key)
    run_worker("app.workers.batch_diarization_worker", client_key)
    run_worker("app.workers.batch_qwen_worker", client_key)

    print("\n" + "=" * 60)
    print(f"[MAIN] 전체 처리 완료 (client_key={client_key})")
    print("=" * 60)


if __name__ == "__main__":
    main()
