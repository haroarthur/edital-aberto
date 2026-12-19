from dataclasses import dataclass

from ..pncp.client import request_url
from ..pncp.identifiers import read_json


@dataclass(frozen=True)
class Response:
    source: str
    status: int
    data: object

    @classmethod
    def from_capture(cls, capture):
        return cls(request_url(capture["_url"], capture["_params"]), capture["_status"], capture["data"])

    @classmethod
    def from_http(cls, url, status, body, params=None):
        return cls(request_url(url, params), status, read_json(body) if status == 200 else None)
