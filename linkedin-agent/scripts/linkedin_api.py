"""A small client for authorized LinkedIn APIs. No browser cookies or passwords."""

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


PERSON_URN = re.compile(r"urn:li:person:[A-Za-z0-9_-]+")
POST_URN = re.compile(r"urn:li:(?:share|ugcPost):\d+")
INVITATION_URN = re.compile(r"urn:li:invitation:\d+")
CAPABILITIES = {"post": "posts", "contact": "invitations"}


class APIError(ValueError):
    def __init__(self, message, rejected=False):
        super().__init__(message)
        self.rejected = rejected


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def settings(config, kind):
    api = config.get("linkedin_api") or {}
    if not isinstance(api, dict):
        raise ValueError("linkedin_api должен быть объектом настроек.")
    capabilities = api.get("capabilities", [])
    if not isinstance(capabilities, list) or CAPABILITIES[kind] not in capabilities:
        raise ValueError(f"Нет подключённого доступа к LinkedIn {CAPABILITIES[kind]} API.")
    member = api.get("member_urn", "")
    if not isinstance(member, str) or not PERSON_URN.fullmatch(member):
        raise ValueError("Укажите подтверждённый member_urn владельца в linkedin_api.")
    token_env = api.get("access_token_env", "")
    if not isinstance(token_env, str) or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", token_env):
        raise ValueError("Укажите имя переменной окружения access_token_env для этого профиля.")
    version = api.get("version", "")
    if kind == "post" and (not isinstance(version, str) or not re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])", version)):
        raise ValueError("Для Posts API укажите действующую версию LinkedIn в формате YYYYMM.")
    return api


def target_urn(kind, row):
    target = row.get("api_urn") or (row["id"] if kind == "post" else "")
    pattern = POST_URN if kind == "post" else PERSON_URN
    if not pattern.fullmatch(target):
        raise ValueError("Укажите api_urn, сопоставленный с оригиналом или контактом через разрешённый API.")
    return target


def create_request(kind, row, config):
    api = settings(config, kind)
    target = target_urn(kind, row)
    if kind == "post":
        languages = json.loads(row["languages"])
        drafts = json.loads(row["drafts"])
        commentary = "\n\n".join(drafts[language] for language in languages)
        payload = {
            "author": api["member_urn"],
            "commentary": commentary,
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
            "reshareContext": {"parent": target},
        }
        return {"path": "/rest/posts", "version": api["version"], "body": payload}
    if target == api["member_urn"]:
        raise ValueError("Нельзя приглашать собственный аккаунт.")
    return {"path": "/v2/invitations", "body": {"invitee": target,
            "message": {"com.linkedin.invitations.InvitationMessage": {"body": row["note"]}}}}


class LinkedInAPI:
    def __init__(self, config, kind):
        self.api = settings(config, kind)
        self.token = os.environ.get(self.api["access_token_env"], "").strip()
        if not self.token:
            raise ValueError("Для выбранного профиля OAuth-токен не подключён.")
        self.opener = build_opener(NoRedirect())

    def request(self, method, path, body=None, version=None):
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json",
                   "X-Restli-Protocol-Version": "2.0.0"}
        if version:
            headers["LinkedIn-Version"] = version
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request("https://api.linkedin.com" + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read() if method == "GET" else b""
                return response.status, response.headers, json.loads(raw) if raw else {}
        except HTTPError as exc:
            code = exc.code
            exc.close()
            raise APIError(f"LinkedIn API вернул HTTP {code}.",
                           rejected=code in {400, 401, 403, 404, 405, 422, 429}) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise APIError("Ответ LinkedIn API не удалось подтвердить.") from None

    def verify_account(self):
        _, _, profile = self.request("GET", "/v2/userinfo")
        if not isinstance(profile, dict) or profile.get("sub") != self.api["member_urn"].removeprefix("urn:li:person:"):
            raise ValueError("OAuth-токен принадлежит другому LinkedIn-аккаунту.")

    def invitations(self, person, direction):
        field = "invitees" if direction == "inviter" else "inviters"
        query = urlencode({"q": direction, field: f"List({person})"}, safe="(),")
        _, _, data = self.request("GET", "/v2/invitations?" + query)
        elements = data.get("elements") if isinstance(data, dict) else None
        if not isinstance(elements, list) or any(not isinstance(item, dict) for item in elements):
            raise ValueError("Нельзя подтвердить историю приглашений через API.")
        return elements

    def preflight(self, kind, row):
        self.verify_account()
        if kind == "contact":
            target = target_urn(kind, row)
            outgoing = self.invitations(target, "inviter")
            incoming = self.invitations(target, "invitee")
            if outgoing or any(item.get("state") in {"PENDING", "ACCEPTED"} for item in incoming):
                raise ValueError("В LinkedIn уже есть история или входящее приглашение для этого контакта.")

    def create(self, kind, request):
        status, headers, _ = self.request("POST", request["path"], request["body"], request.get("version"))
        if kind == "post":
            identifier = headers.get("X-RestLi-Id", "")
            valid = status == 201 and POST_URN.fullmatch(identifier)
        else:
            identifier = headers.get("x-linkedin-id", "")
            valid = status in {200, 201} and INVITATION_URN.fullmatch(identifier)
        if not valid:
            raise APIError("LinkedIn не вернул подтверждённый идентификатор результата.")
        return identifier
