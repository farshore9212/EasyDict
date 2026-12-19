"""Tencent Cloud Machine Translation (TMT) with TC3-HMAC-SHA256 signing."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

from ..i18n import N_, tr
from .base import (
    AsyncQueryContext,
    BaseService,
    ConfigField,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    araise_for_status,
    builtin_sync_query,
    raise_for_status,
)

_MAP = {
    "zh-Hans": "zh", "zh-Hant": "zh-TW", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "hi": "hi",
}
_REVERSE = {v: k for k, v in _MAP.items()}

HOST = "tmt.tencentcloudapi.com"
SERVICE = "tmt"


def tc3_headers(secret_id: str, secret_key: str, action: str, version: str, region: str,
                payload: str, timestamp: int | None = None) -> dict[str, str]:
    ts = int(timestamp if timestamp is not None else time.time())
    date = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
    ct = "application/json; charset=utf-8"
    canonical_headers = f"content-type:{ct}\nhost:{HOST}\nx-tc-action:{action.lower()}\n"
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_request = f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    scope = f"{date}/{SERVICE}/tc3_request"
    string_to_sign = (f"TC3-HMAC-SHA256\n{ts}\n{scope}\n"
                      f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}")

    def _hmac(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    secret_date = _hmac(("TC3" + secret_key).encode("utf-8"), date)
    secret_signing = _hmac(_hmac(secret_date, SERVICE), "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth = (f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}")
    return {
        "Authorization": auth, "Content-Type": ct, "Host": HOST, "X-TC-Action": action,
        "X-TC-Timestamp": str(ts), "X-TC-Version": version, "X-TC-Region": region,
    }


class TencentService(BaseService):
    id = "tencent"
    name = N_("腾讯翻译君")
    description = N_("腾讯云机器翻译 TMT，需要 SecretId / SecretKey。")
    language_map = _MAP
    config_fields = [
        ConfigField("secret_id", "SecretId", required=True),
        ConfigField("secret_key", "SecretKey", kind="secret", required=True),
        ConfigField("region", N_("地域"), default="ap-guangzhou"),
    ]

    def _prepare(self, req: QueryRequest) -> tuple[bytes, dict[str, str]]:
        payload = json.dumps({
            "SourceText": req.text, "Source": self.lang(req.source), "Target": self.lang(req.target),
            "ProjectId": 0,
        }, ensure_ascii=False)
        headers = tc3_headers(self.option("secret_id"), self.option("secret_key"), "TextTranslate",
                              "2018-03-21", self.option("region") or "ap-guangzhou", payload)
        return payload.encode("utf-8"), headers

    def _parse(self, data: dict) -> QueryResult:
        js = data["Response"]
        if "Error" in js:
            raise ServiceError(tr("腾讯翻译错误：{code} {message}").format(
                code=js["Error"].get("Code"), message=js["Error"].get("Message")))
        return QueryResult(self.id, translation=js["TargetText"], detected_source=_REVERSE.get(js.get("Source", "")))

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        content, headers = self._prepare(req)
        resp = ctx.http.post(f"https://{HOST}", content=content, headers=headers)
        raise_for_status(resp)
        return self._parse(resp.json())

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        content, headers = self._prepare(req)
        resp = await ctx.http.post(f"https://{HOST}", content=content, headers=headers)
        await araise_for_status(resp)
        return self._parse(resp.json())
