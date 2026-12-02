"""STT-Stream API: 녹취 서버 복사본 수신, 순차 분석 요청, 결과 조회."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from threading import Lock
from uuid import uuid4
from datetime import datetime, timezone
import hmac
import logging
from urllib.parse import quote

import requests
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from config.settings import BASE_DIR, QUEUE_DIR, SUPPORTED_AUDIO_EXTENSIONS, get_client_dirs
from app.streaming.recording_client import download_recording, get_recording_filename

app = FastAPI(title="STT-Stream Server", version="2.0.0")
RECORD_API_URL = os.getenv("RECORD_API_URL", "http://192.168.22.230:8100/api/v2/record-player")
RECORD_DOWNLOAD_BASE_URL = os.getenv("RECORD_DOWNLOAD_BASE_URL", "http://192.168.22.230:8070/rec_play")
RECORD_FILE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,180}$")
CUSTOMER_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,180}$")
QUEUE_LOCK = Lock()
logger = logging.getLogger("uvicorn.error")

class RecordingsRequest(BaseModel):
    client_key: str
    record_files: list[str] = Field(min_length=1)


class AnalysisJobsRequest(BaseModel):
    """Windows 클라이언트가 선택한 녹취 식별자 목록."""
    record_files: list[str] = Field(min_length=1, max_length=100)


class DeleteFilesRequest(BaseModel):
    client_key: str
    customer_keys: list[str]


def get_dirs(client_key: str) -> dict:
    try:
        return get_client_dirs(client_key)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def checked_key(value: str) -> str:
    if not isinstance(value, str) or not CUSTOMER_KEY_PATTERN.fullmatch(value):
        raise HTTPException(status_code=400, detail="customer_key 형식이 올바르지 않습니다.")
    return value


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError("JSON 객체가 아닙니다.")
    return data


def write_json(path: Path, data: dict) -> None:
    """임시 파일로 작성한 뒤 교체하여 상태 JSON 손상을 줄인다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def set_status(dirs: dict, client_key: str, key: str, filename: str, status: str, message: str, **extra) -> None:
    path = dirs["status"] / f"{key}.json"
    try:
        data = read_json(path) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    data.update({"client_key": client_key, "customer_key": key, "filename": filename,
                 "status": status, "message": message, **extra})
    write_json(path, data)


def get_status_value(dirs: dict, key: str) -> str:
    try:
        return str(read_json(dirs["status"] / f"{key}.json").get("status", ""))
    except (OSError, ValueError):
        return ""


def find_audio(directory: Path, key: str) -> Path | None:
    for ext in sorted(SUPPORTED_AUDIO_EXTENSIONS):
        path = directory / f"{key}{ext}"
        if path.is_file():
            return path
    return None


def enqueue_analysis(client_key: str) -> Path:
    """동일 client_key의 중복 큐 등록을 프로세스 내부에서 방지한다."""
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    with QUEUE_LOCK:
        for path in QUEUE_DIR.glob("*.json"):
            try:
                if read_json(path).get("client_key") == client_key:
                    return path
            except (OSError, ValueError):
                continue
        created = time.time_ns()
        path = QUEUE_DIR / f"{created}_{client_key}.json"
        with path.open("x", encoding="utf-8") as file:
            json.dump({"client_key": client_key, "created_at_ns": created}, file)
        return path


def launch_queue_runner() -> bool:
    """runner는 flock으로 중복 실행을 방지하므로 별도 pgrep를 사용하지 않는다."""
    log_path = BASE_DIR / "queue_runner.log"
    with log_path.open("a", encoding="utf-8") as log_file:
        subprocess.Popen([sys.executable, "-u", "-m", "app.workers.queue_runner"],
                         cwd=str(BASE_DIR), stdout=log_file, stderr=subprocess.STDOUT,
                         start_new_session=True)
    return True


def queue_client(client_key: str) -> dict:
    path = enqueue_analysis(client_key)
    launched = launch_queue_runner()
    return {"success": True, "client_key": client_key, "queued": True,
            "runner_started": launched, "queue_id": path.stem,
            "message": "분석 요청이 대기열에 등록되었습니다."}


def download_record_file(record_file: str, dirs: dict, client_key: str) -> dict:
    """녹취 서버 원본은 읽기 요청만 수행하고 DGX에 별도 MP3 복사본을 생성한다."""
    if not RECORD_FILE_PATTERN.fullmatch(record_file):
        raise ValueError("record_file 형식이 올바르지 않습니다.")
    key = record_file
    result_path = dirs["completed"] / f"{key}.json"
    if result_path.exists():
        raise FileExistsError("이미 분석 결과가 존재합니다.")
    status = get_status_value(dirs, key)
    if status in {"WAITING", "STT_PROCESSING", "STT_DONE", "DIARIZATION_PROCESSING",
                  "DIARIZATION_DONE", "LLM_PROCESSING", "COMPLETED"}:
        raise FileExistsError(f"이미 등록되었거나 처리 중입니다. ({status})")
    if (any(find_audio(dirs[folder], key) for folder in ("ready", "processing", "failed"))
            or (dirs["work"] / f"{key}.json").exists()):
        raise FileExistsError("DGX에 기존 작업 파일이 있습니다. 재분석 API를 사용하세요.")

    # 검증된 공통 함수로 실제 파일명을 조회한다. 녹취 서버 원본은 읽기만 한다.
    remote_name = get_recording_filename(record_file)
    if Path(remote_name).suffix.lower() != ".mp3":
        raise ValueError("현재 분석 대기열은 MP3 녹취파일만 받습니다.")

    incoming_path = dirs["incoming"] / f"{key}.mp3.{uuid4().hex}.part"
    ready_path = dirs["ready"] / f"{key}.mp3"
    if ready_path.exists():
        raise FileExistsError("동일한 MP3가 이미 존재합니다.")
    try:
        url = f"{RECORD_DOWNLOAD_BASE_URL.rstrip('/')}/{quote(remote_name)}"
        with requests.get(url, stream=True, timeout=(10, 120)) as download:
            download.raise_for_status()
            with incoming_path.open("xb") as output:
                for chunk in download.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        output.write(chunk)
        if incoming_path.stat().st_size == 0:
            raise RuntimeError("다운로드한 MP3가 비어 있습니다.")
        # 준비가 끝난 복사본만 ready에 노출한다.
        # 다른 요청이 같은 파일을 등록한 경우 기존 파일을 덮어쓰지 않는다.
        os.link(incoming_path, ready_path)
        incoming_path.unlink()
        set_status(dirs, client_key, key, ready_path.name, "WAITING", "분석 대기 중입니다.",
                   record_file=record_file, remote_filename=remote_name)
        return {"record_file": record_file, "customer_key": key,
                "filename": ready_path.name, "success": True, "message": "다운로드 완료"}
    finally:
        incoming_path.unlink(missing_ok=True)


@app.get("/health")
def health():
    return {"status": "ok", "service": "stt-stream"}


@app.post("/api/v1/analysis/jobs")
def receive_analysis_jobs(request: AnalysisJobsRequest, x_api_key: str | None = Header(default=None)):
    """Windows 녹취 ID → DGX 복사본 저장 → 기존 순차 분석 큐 등록.

    녹취 서버 원본은 조회/다운로드만 한다. 분석용 복사본은 기존 워커가 관리한다.
    """
    expected_key = os.getenv("DGX_API_KEY", "")
    if not expected_key:
        raise HTTPException(status_code=503, detail="DGX_API_KEY가 설정되지 않았습니다.")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected_key):
        raise HTTPException(status_code=401, detail="DGX API 인증에 실패했습니다.")

    # 기존 Windows 연동의 내부 작업 영역을 고정해 사용한다. API 키와는 별개다.
    client_key = "windows_client"
    dirs = get_dirs(client_key)

    record_files = list(dict.fromkeys(request.record_files))
    for record_file in record_files:
        if not isinstance(record_file, str) or not RECORD_FILE_PATTERN.fullmatch(record_file):
            raise HTTPException(status_code=422, detail="잘못된 record_file 값이 포함되어 있습니다.")

    request_id = str(uuid4())
    logger.info("녹취 분석 요청 시작 request_id=%s count=%d client_key=%s", request_id, len(record_files), client_key)
    results = []
    for record_file in record_files:
        try:
            # 기존 로직이 ready/*.mp3와 WAITING 상태 JSON을 함께 생성한다.
            item = download_record_file(record_file, dirs, client_key)
            results.append(item)
            logger.info("녹취 분석 대기파일 등록 request_id=%s record_file=%s filename=%s", request_id, record_file, item["filename"])
        except (requests.RequestException, ValueError, RuntimeError, OSError, FileExistsError) as error:
            logger.warning("녹취 파일 준비 실패 request_id=%s record_file=%s: %s", request_id, record_file, error)
            results.append({"record_file": record_file, "success": False, "message": str(error)})

    succeeded = sum(item["success"] for item in results)
    failed = len(results) - succeeded
    queued = False
    queue_error = None
    if succeeded:
        try:
            queue_client(client_key)  # 기존 queue_runner → main.py 분석 파이프라인 시작
            queued = True
            logger.info("분석 큐 등록 완료 request_id=%s success=%d failed=%d", request_id, succeeded, failed)
        except Exception as error:
            # 이 경우 MP3와 WAITING 상태는 보존된다. /analyze로 재시도할 수 있다.
            queue_error = str(error)
            logger.exception("분석 큐 실행 실패 request_id=%s", request_id)

    message = f"{len(record_files)}건 수신, 분석 대기파일 {succeeded}건 준비, {failed}건 실패"
    if queued:
        message += ", 기존 분석 큐 등록 완료"
    elif queue_error:
        message += f", 큐 실행 실패: {queue_error}"
    else:
        message += ", 큐 등록 없음"

    return {
        "success": failed == 0 and queued,
        "received": True,
        "client_key": client_key,
        "request_id": request_id,
        "received_count": len(record_files),
        "prepared_count": succeeded,
        "failed_count": failed,
        "files": results,
        "queued": queued,
        "message": message,
        "received_at": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/recordings")
def register_recordings(request: RecordingsRequest):
    """Windows에서 record_file 목록을 보내면 다운로드 후 순차 분석 큐에 등록한다."""
    dirs = get_dirs(request.client_key)
    results = []
    for record_file in dict.fromkeys(request.record_files):
        try:
            results.append(download_record_file(record_file, dirs, request.client_key))
        except (requests.RequestException, ValueError, RuntimeError, OSError, FileExistsError) as error:
            results.append({"record_file": record_file, "success": False, "message": str(error)})
    if any(item["success"] for item in results):
        try:
            queue_info = queue_client(request.client_key)
        except Exception as error:
            raise HTTPException(status_code=500, detail=f"다운로드 완료, 큐 등록 실패: {error}") from error
    else:
        queue_info = {"queued": False, "runner_started": False}
    return {"client_key": request.client_key, "count": len(results), "files": results, **queue_info}


@app.post("/upload")
def upload_audio(client_key: str = Form(...), files: list[UploadFile] = File(...)):
    """기존 PC 직접 업로드 API도 호환 목적으로 유지한다."""
    dirs = get_dirs(client_key)
    results = []
    for uploaded in files:
        name = Path(uploaded.filename or "").name
        key = Path(name).stem
        ext = Path(name).suffix.lower()
        temp = dirs["incoming"] / f"{key}.{uuid4().hex}.part"
        try:
            if not CUSTOMER_KEY_PATTERN.fullmatch(key) or ext not in SUPPORTED_AUDIO_EXTENSIONS:
                raise ValueError("지원하지 않는 파일명 또는 확장자입니다.")
            if (any(find_audio(dirs[folder], key) for folder in ("ready", "processing", "failed"))
                    or (dirs["work"] / f"{key}.json").exists()
                    or (dirs["completed"] / f"{key}.json").exists()
                    or get_status_value(dirs, key) not in ("", "FAILED")):
                raise FileExistsError("이미 등록된 작업입니다.")
            if get_status_value(dirs, key) == "FAILED":
                raise FileExistsError("이미 등록된 작업입니다.")
            target = dirs["ready"] / name
            with temp.open("xb") as output:
                shutil.copyfileobj(uploaded.file, output, length=1024 * 1024)
            if temp.stat().st_size == 0:
                raise ValueError("빈 파일입니다.")
            # 동시 업로드 시에도 기존 ready 파일을 덮어쓰지 않는다.
            os.link(temp, target)
            temp.unlink()
            set_status(dirs, client_key, key, name, "WAITING", "분석 대기 중입니다.")
            results.append({"filename": name, "success": True, "message": "업로드 완료"})
        except (OSError, ValueError) as error:
            results.append({"filename": name, "success": False, "message": str(error)})
        finally:
            temp.unlink(missing_ok=True)
            uploaded.file.close()
    return {"client_key": client_key, "count": len(results), "files": results}


@app.post("/analyze")
def start_analysis(client_key: str = Query(...)):
    dirs = get_dirs(client_key)
    waiting = any(path.is_file() and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
                  and get_status_value(dirs, path.stem) == "WAITING"
                  for path in dirs["ready"].iterdir())
    if not waiting:
        return {"success": False, "client_key": client_key, "message": "분석 대기 중인 음성파일이 없습니다."}
    return queue_client(client_key)


@app.post("/retry/{customer_key}")
def retry_analysis(customer_key: str, client_key: str = Query(...)):
    """실패한 DGX 복사본으로 재시도한다. 녹취 서버 원본은 수정하지 않는다."""
    key = checked_key(customer_key)
    dirs = get_dirs(client_key)
    status = get_status_value(dirs, key)
    if status != "FAILED":
        raise HTTPException(status_code=409, detail="FAILED 상태인 작업만 재분석할 수 있습니다.")
    source = find_audio(dirs["ready"], key) or find_audio(dirs["failed"], key)
    if source is None:
        # 로컬 복사본이 없는 경우에는 record_file을 통해 재다운로드해야 한다.
        raise HTTPException(status_code=404, detail="DGX 음성 복사본이 없습니다. /recordings로 다시 요청하세요.")
    target = dirs["ready"] / source.name
    if source != target and target.exists():
        raise HTTPException(status_code=409, detail="ready에 동일한 파일이 존재합니다.")
    # 기존 성공 결과는 덮어쓰거나 삭제하지 않는다.
    if (dirs["completed"] / f"{key}.json").exists():
        raise HTTPException(status_code=409, detail="완료 결과가 존재합니다.")
    # 실패한 분석의 중간 산출물은 재시도 전에도 보존한다.
    # 실제 워커가 재처리할 때 필요한 파일만 갱신하도록 한다.
    if source != target:
        shutil.move(str(source), str(target))
    set_status(dirs, client_key, key, target.name, "WAITING", "재분석 대기 중입니다.")
    return {"customer_key": key, **queue_client(client_key)}


@app.delete("/files")
def delete_files(request: DeleteFilesRequest):
    """DGX 로컬 복사본 및 결과만 삭제한다. 처리 중인 작업은 삭제 불가."""
    dirs = get_dirs(request.client_key)
    deleted, failed = [], []
    for raw_key in request.customer_keys:
        try:
            key = checked_key(raw_key)
            status = get_status_value(dirs, key)
            if status not in {"FAILED", "COMPLETED", ""}:
                raise ValueError("대기 중이거나 처리 중인 작업은 삭제할 수 없습니다.")
            for folder in ("ready", "processing", "failed", "completed"):
                for ext in SUPPORTED_AUDIO_EXTENSIONS:
                    (dirs[folder] / f"{key}{ext}").unlink(missing_ok=True)
            for folder in ("work", "completed", "status"):
                (dirs[folder] / f"{key}.json").unlink(missing_ok=True)
            (dirs["work"] / f"{key}.wav").unlink(missing_ok=True)
            deleted.append(key)
        except (OSError, ValueError, HTTPException) as error:
            failed.append({"customer_key": raw_key, "message": str(error)})
    return {"success": not failed, "client_key": request.client_key,
            "deleted": deleted, "failed": failed}


def check_analysis_api_key(x_api_key: str | None) -> None:
    """Windows에서 상태·결과 조회 시에도 기존 API 키를 검증한다."""
    expected_key = os.getenv("DGX_API_KEY", "")
    if not expected_key:
        raise HTTPException(status_code=503, detail="DGX_API_KEY가 설정되지 않았습니다.")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected_key):
        raise HTTPException(status_code=401, detail="DGX API 인증에 실패했습니다.")


@app.get("/api/v1/analysis/status/{record_file}")
def get_analysis_status(record_file: str, x_api_key: str | None = Header(default=None)):
    """분석 요청과 동일한 windows_client 영역의 진행 상태를 반환한다."""
    check_analysis_api_key(x_api_key)
    if not RECORD_FILE_PATTERN.fullmatch(record_file):
        raise HTTPException(status_code=422, detail="잘못된 record_file 값입니다.")
    dirs = get_dirs("windows_client")
    path = dirs["status"] / f"{record_file}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="분석 상태가 아직 없습니다.")
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail="분석 상태를 읽을 수 없습니다.") from error


@app.get("/api/v1/analysis/results/{record_file}")
def get_analysis_result(record_file: str, x_api_key: str | None = Header(default=None)):
    """분석 완료된 결과 JSON을 기존 API 키 인증 후 반환한다."""
    check_analysis_api_key(x_api_key)
    if not RECORD_FILE_PATTERN.fullmatch(record_file):
        raise HTTPException(status_code=422, detail="잘못된 record_file 값입니다.")
    dirs = get_dirs("windows_client")
    # 상태가 COMPLETED인 경우에만 완료 산출물을 노출한다.
    if get_status_value(dirs, record_file) != "COMPLETED":
        raise HTTPException(status_code=404, detail="분석이 아직 완료되지 않았습니다.")
    path = dirs["completed"] / f"{record_file}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="분석 결과 파일이 없습니다.")
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail="분석 결과를 읽을 수 없습니다.") from error


@app.get("/status")
def get_all_status(client_key: str = Query(...)):
    dirs = get_dirs(client_key)
    items = []
    for path in sorted(dirs["status"].glob("*.json")):
        try:
            items.append(read_json(path))
        except (OSError, ValueError) as error:
            items.append({"client_key": client_key, "customer_key": path.stem,
                          "filename": "", "status": "ERROR", "message": str(error)})
    return {"client_key": client_key, "count": len(items), "items": items}


@app.get("/status/{customer_key}")
def get_status(customer_key: str, client_key: str = Query(...)):
    dirs = get_dirs(client_key)
    path = dirs["status"] / f"{checked_key(customer_key)}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="작업 상태를 찾을 수 없습니다.")
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.get("/result/{customer_key}")
def get_result(customer_key: str, client_key: str = Query(...)):
    dirs = get_dirs(client_key)
    path = dirs["completed"] / f"{checked_key(customer_key)}.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="분석 결과를 찾을 수 없습니다.")
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
