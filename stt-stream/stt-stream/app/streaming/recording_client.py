"""녹취 서버의 원본을 변경하지 않고 DGX 분석용 음성 복사본을 내려받는다."""

import os
import re
from pathlib import Path
from urllib.parse import quote

import requests


RECORD_API_URL = os.getenv(
    "RECORD_API_URL",
    "http://192.168.22.230:8100/api/v2/record-player",
)
RECORD_DOWNLOAD_BASE = os.getenv(
    "RECORD_DOWNLOAD_BASE",
    os.getenv("RECORD_DOWNLOAD_BASE_URL", "http://192.168.22.230:8070/rec_play"),
)
RECORD_FILE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,180}$")
RECORD_FILENAME_PATTERN = re.compile(
    r"^[A-Za-z0-9_-]+\.(?:mp3|wav|m4a|flac|ogg|aac)$", re.IGNORECASE
)


def get_recording_filename(record_file: str) -> str:
    """녹취 서버 API에서 분석용 복사본의 다운로드 파일명을 조회한다."""
    if not isinstance(record_file, str) or not RECORD_FILE_PATTERN.fullmatch(record_file):
        raise ValueError("올바르지 않은 record_file입니다.")

    # 녹취 서버에는 원본 변경·삭제 요청을 보내지 않는다.
    response = requests.post(
        RECORD_API_URL,
        json={
            "record_file": record_file,
            "host_name": f"/api/v2/record-player/{record_file}",
            "download_yn": True,
        },
        timeout=(10, 60),
    )
    response.raise_for_status()
    result = response.json()

    if not isinstance(result, dict) or str(result.get("code")) != "200":
        raise RuntimeError("녹취파일 조회에 실패했습니다.")

    # 응답이 파일명 또는 경로여도 JavaScript의 split("/").pop()과 같은 방식으로
    # 마지막 파일명만 추출한다. 경로/쿼리 문자열이 저장 경로에 섞이지 않게 검증한다.
    data = result.get("data")
    if not isinstance(data, str) or not data.strip():
        raise ValueError("녹취 서버 응답 파일명이 비어 있거나 올바르지 않습니다.")

    filename = data.replace("\\", "/").split("/")[-1]
    if not RECORD_FILENAME_PATTERN.fullmatch(filename):
        raise ValueError("녹취 서버 응답 파일명이 올바르지 않습니다.")

    return filename


def download_recording(record_file: str, destination_dir: Path) -> Path:
    """녹취 원본을 읽어 DGX 로컬에 복사하며 기존 파일은 덮어쓰지 않는다.

    다운로드 도중 실패한 .part 파일은 진단과 재시도를 위해 보존한다.
    정상 분석이 끝난 뒤 로컬 복사본 정리는 상위 작업자가 담당한다.
    """
    filename = get_recording_filename(record_file)
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)

    destination = destination_dir / f"{record_file}{Path(filename).suffix.lower()}"
    if destination.exists():
        if destination.is_file() and destination.stat().st_size > 0:
            return destination
        raise RuntimeError("기존 파일이 비정상적이므로 덮어쓰지 않습니다.")

    partial = destination.with_name(destination.name + ".part")
    if partial.exists():
        raise RuntimeError(
            "이전 다운로드의 부분 파일이 존재합니다. "
            "자동 삭제·덮어쓰기를 하지 않습니다."
        )

    url = f"{RECORD_DOWNLOAD_BASE.rstrip('/')}/{quote(filename, safe='')}"
    # 실패 시 partial을 남겨 원인 확인이 가능하도록 한다.
    with requests.get(url, stream=True, timeout=(10, 120)) as response:
        response.raise_for_status()
        with partial.open("xb") as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    output.write(chunk)

    if partial.stat().st_size == 0:
        raise RuntimeError("수신한 녹취파일이 비어 있습니다.")

    # rename/os.replace는 경쟁 상황에서 기존 파일을 덮어쓸 수 있다.
    # 같은 파일시스템의 하드링크로 최종 파일을 배타적으로 등록한다.
    try:
        os.link(partial, destination)
    except FileExistsError as error:
        raise RuntimeError("최종 파일이 이미 존재합니다.") from error

    partial.unlink()
    return destination
