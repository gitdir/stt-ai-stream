import json
import os
import secrets
import string
from pathlib import Path

import requests


class ApiClient:
    def __init__(self, server_url: str):
        self.server_url = server_url.rstrip("/")
        self.client_key = self._load_or_create_client_key()

    def _get_config_dir(self) -> Path:
        """
        프로그램 업데이트/재설치와 관계없이 유지되도록
        Windows 사용자 LocalAppData 영역을 사용한다.
        """
        local_app_data = os.environ.get("LOCALAPPDATA")

        if local_app_data:
            config_dir = Path(local_app_data) / "HanumulSTT"
        else:
            # LOCALAPPDATA를 찾을 수 없는 예외적인 환경의 fallback
            config_dir = Path.home() / ".hanumul-stt"

        config_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        return config_dir

    def _generate_client_key(self, length: int = 12) -> str:
        """
        A-Z / a-z / 0-9 조합의 랜덤 client_key를 생성한다.
        """
        alphabet = (
            string.ascii_letters
            + string.digits
        )

        return "".join(
            secrets.choice(alphabet)
            for _ in range(length)
        )

    def _load_or_create_client_key(self) -> str:
        """
        최초 실행 시 client_key를 생성하고 client.json에 저장한다.
        이후 실행부터는 같은 client_key를 계속 사용한다.
        """
        config_path = (
            self._get_config_dir()
            / "client.json"
        )

        if config_path.exists():
            try:
                with open(
                    config_path,
                    "r",
                    encoding="utf-8",
                ) as file:
                    data = json.load(file)

                client_key = str(
                    data.get(
                        "client_key",
                        "",
                    )
                ).strip()

                if client_key:
                    return client_key

            except (
                OSError,
                json.JSONDecodeError,
            ):
                pass

        client_key = self._generate_client_key()

        temp_path = config_path.with_suffix(
            ".json.tmp"
        )

        with open(
            temp_path,
            "w",
            encoding="utf-8",
        ) as file:
            json.dump(
                {
                    "client_key": client_key,
                },
                file,
                ensure_ascii=False,
                indent=2,
            )

        temp_path.replace(config_path)

        return client_key

    def health(self):
        response = requests.get(
            f"{self.server_url}/health",
            timeout=10,
        )
        response.raise_for_status()

        return response.json()

    def upload_files(self, file_paths):
        files = []
        opened_files = []

        try:
            for file_path in file_paths:
                path = Path(file_path)

                file_handle = open(
                    path,
                    "rb",
                )
                opened_files.append(
                    file_handle
                )

                files.append(
                    (
                        "files",
                        (
                            path.name,
                            file_handle,
                            "application/octet-stream",
                        ),
                    )
                )

            response = requests.post(
                f"{self.server_url}/upload",
                data={
                    "client_key":
                        self.client_key,
                },
                files=files,
                timeout=600,
            )

            response.raise_for_status()

            return response.json()

        finally:
            for file_handle in opened_files:
                file_handle.close()

    def start_analysis(self):
        response = requests.post(
            f"{self.server_url}/analyze",
            params={
                "client_key":
                    self.client_key,
            },
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def get_all_status(self):
        response = requests.get(
            f"{self.server_url}/status",
            params={
                "client_key":
                    self.client_key,
            },
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def get_status(
        self,
        customer_key: str,
    ):
        response = requests.get(
            f"{self.server_url}/status/{customer_key}",
            params={
                "client_key":
                    self.client_key,
            },
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def get_result(
        self,
        customer_key: str,
    ):
        response = requests.get(
            f"{self.server_url}/result/{customer_key}",
            params={
                "client_key":
                    self.client_key,
            },
            timeout=10,
        )

        response.raise_for_status()

        return response.json()

    def retry_analysis(
        self,
        customer_key: str,
    ):
        response = requests.post(
            f"{self.server_url}/retry/{customer_key}",
            params={
                "client_key":
                    self.client_key,
            },
            timeout=30,
        )

        response.raise_for_status()

        return response.json()

    def delete_files(
        self,
        customer_keys,
    ):
        response = requests.delete(
            f"{self.server_url}/files",
            json={
                "client_key":
                    self.client_key,

                "customer_keys":
                    customer_keys,
            },
            timeout=30,
        )

        response.raise_for_status()

        result = response.json()

        if result.get("failed"):
            messages = [
                (
                    f"{item.get('customer_key')}: "
                    f"{item.get('message')}"
                )
                for item in result["failed"]
            ]

            raise RuntimeError(
                "\n".join(messages)
            )

        return result
