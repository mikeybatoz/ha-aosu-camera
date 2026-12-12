"""Bridge Frigate face-recognition updates into the AOSU panel gallery."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from aiohttp import ClientTimeout
from homeassistant.components.http import HomeAssistantView

from .const import DOMAIN, LOGGER

if TYPE_CHECKING:
    from collections.abc import Callable

    from aiohttp import ClientSession
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.storage import Store

_MQTT_TOPIC = "frigate/tracked_object_update"
_MAX_FACES = 60
_GALLERY_LIMIT = 24
_STORE_VERSION = 1
_IMAGE_CACHE_SECONDS = 300
_MISSING_IMAGE_CACHE_SECONDS = 5
_MAX_PERSON_NAME_LENGTH = 64
_MAX_EVENT_ID_LENGTH = 128
_HTTP_UNAUTHORIZED = 401
_HTTP_SUCCESS = 200
_HTTP_REDIRECT = 300
_FACE_BOX_COORDINATE_COUNT = 4
_THUMBNAIL_EDGE = 192
_WEBP_QUALITY = 78
_WEBP_METHOD = 4


@dataclass(frozen=True, slots=True)
class FrigateFaceConfig:
    """Persistent per-camera Frigate settings used by the face gallery."""

    device_id: str
    camera_id: str
    base_url: str
    username: str = ""
    password: str = ""


class FrigateFaceManager:
    """Keep recent face recognition attempts and delegate enrollment to Frigate."""

    def __init__(
        self,
        hass: HomeAssistant,
        session: ClientSession,
        config: FrigateFaceConfig,
        *,
        store: Store[dict[str, object]] | None = None,
    ) -> None:
        """Create a face manager for one AOSU device and its Frigate camera."""
        self._hass = hass
        self._session = session
        self.device_id = config.device_id
        self.camera_id = config.camera_id
        self._base_url = config.base_url.rstrip("/")
        self._username = config.username
        self._password = config.password
        self._store = store
        self._faces: OrderedDict[str, dict[str, object]] = OrderedDict()
        self._listeners: list[Callable[[], None]] = []
        self._unsubscribe: Callable[[], None] | None = None
        self._cookie = ""
        self._auth_checked = False
        self._image_cache: dict[str, tuple[float, str | None]] = {}
        self._config_cache: dict[str, Any] | None = None
        self._config_cache_until = 0.0
        self._closed = False
        self._subscription_error: str | None = None
        self._auth_lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        """Whether Frigate integration settings are sufficient for this gallery."""
        return bool(self._base_url and self.camera_id)

    @property
    def recent_faces(self) -> list[dict[str, object]]:
        """Return bounded face-recognition metadata without embedding image data."""
        return list(reversed(self._faces.values()))[:_GALLERY_LIMIT]

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register a callback for face gallery updates."""
        self._listeners.append(listener)

        def remove() -> None:
            with suppress(ValueError):
                self._listeners.remove(listener)

        return remove

    async def async_start(self) -> None:
        """Restore prior face updates and subscribe to Frigate's MQTT metadata."""
        await self._async_restore()
        if not self.configured or self._closed:
            return
        if not self._hass.config_entries.async_entries("mqtt"):
            self._subscription_error = (
                "Home Assistant MQTT integration is not configured"
            )
            LOGGER.debug("Frigate face gallery disabled: MQTT is not configured")
            return
        try:
            from homeassistant.components.mqtt import async_subscribe

            self._unsubscribe = await async_subscribe(
                self._hass,
                _MQTT_TOPIC,
                self._handle_mqtt_message,
                qos=0,
            )
            self._subscription_error = None
        except Exception as exception:  # noqa: BLE001
            self._subscription_error = "Could not subscribe to Frigate MQTT updates"
            LOGGER.debug(
                "Could not subscribe to Frigate face updates (%s)",
                type(exception).__name__,
            )

    async def async_close(self) -> None:
        """Unsubscribe during integration unload."""
        self._closed = True
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def async_gallery(self) -> dict[str, object]:
        """Return recent face crops and the registered Frigate face names."""
        if not self.configured:
            return {"configured": False, "faces": [], "people": []}

        records = self.recent_faces
        semaphore = asyncio.Semaphore(4)

        async def with_image(record: dict[str, object]) -> dict[str, object]:
            event_id = str(record["event_id"])
            async with semaphore:
                image = await self._async_face_image(event_id)
            return {**record, "image": image}

        faces = await asyncio.gather(*(with_image(record) for record in records))
        people: list[str] = []
        error = self._subscription_error
        try:
            registered = await self._async_request_json("GET", "/api/faces")
            if isinstance(registered, dict):
                people = sorted(
                    str(name)
                    for name in registered
                    if isinstance(name, str) and name not in {"train", "unknown"}
                )
        except FrigateFaceError as exception:
            error = str(exception)

        return {
            "configured": True,
            "camera_id": self.camera_id,
            "faces": faces,
            "people": people,
            "error": error,
        }

    async def async_identify_face(self, event_id: str, name: str) -> None:
        """Create the Frigate face name if needed and train it from this event."""
        clean_name = " ".join(name.split()).strip()
        if not clean_name or len(clean_name) > _MAX_PERSON_NAME_LENGTH:
            raise FrigateFaceError("Enter a name between 1 and 64 characters")
        if clean_name in {".", ".."} or any(char in clean_name for char in "/\\\0"):
            raise FrigateFaceError("The person name contains an invalid character")
        if not event_id or len(event_id) > _MAX_EVENT_ID_LENGTH:
            raise FrigateFaceError("The selected face event is invalid")
        if event_id not in self._faces:
            raise FrigateFaceError("That face is no longer in the recent gallery")

        encoded_name = quote(clean_name, safe="")
        await self._async_request_json("POST", f"/api/faces/{encoded_name}/create")
        result = await self._async_request_json(
            "POST",
            f"/api/faces/train/{encoded_name}/classify",
            json_body={"event_id": event_id},
        )
        if isinstance(result, dict) and result.get("success") is False:
            raise FrigateFaceError(
                str(result.get("message") or "Frigate could not enroll this face")
            )

        record = self._faces.get(event_id)
        if record is not None:
            record["name"] = clean_name
            self._faces.move_to_end(event_id)
            await self._async_save()
            self._notify()

    def _handle_mqtt_message(self, message: Any) -> None:
        """Validate one metadata-only Frigate face update without logging payloads."""
        if self._closed:
            return
        try:
            payload = json.loads(message.payload)
        except (TypeError, ValueError) as _exception:
            return
        if not isinstance(payload, dict) or payload.get("type") != "face":
            return
        event_id = payload.get("id")
        camera = payload.get("camera")
        if not isinstance(event_id, str) or not event_id or camera != self.camera_id:
            return
        timestamp = payload.get("timestamp")
        if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
            timestamp = time.time()
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            name = None
        score = payload.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            score = None
        else:
            score = min(1.0, max(0.0, float(score)))

        self._faces[event_id] = {
            "event_id": event_id,
            "camera": camera,
            "name": name,
            "score": score,
            "timestamp": float(timestamp),
        }
        self._faces.move_to_end(event_id)
        while len(self._faces) > _MAX_FACES:
            oldest = next(iter(self._faces))
            self._faces.pop(oldest)
            self._image_cache.pop(oldest, None)
        self._hass.async_create_task(self._async_save())
        self._notify()

    async def _async_face_image(self, event_id: str) -> str | None:
        """Return a face-box crop as a data URL for the circular panel gallery."""
        cached = self._image_cache.get(event_id)
        if cached is not None and cached[0] > time.monotonic():
            return cached[1]

        try:
            event = await self._async_request_json(
                "GET", f"/api/events/{quote(event_id, safe='')}"
            )
            if not isinstance(event, dict):
                raise FrigateFaceError("Frigate returned an invalid event")
            camera = event.get("camera")
            data = event.get("data")
            attributes = data.get("attributes", []) if isinstance(data, dict) else []
            face_attribute = next(
                (
                    attribute
                    for attribute in attributes
                    if isinstance(attribute, dict)
                    and attribute.get("label") == "face"
                    and isinstance(attribute.get("box"), list)
                ),
                None,
            )
            if face_attribute is None and isinstance(attributes, list) and attributes:
                candidate = attributes[0]
                if isinstance(candidate, dict) and isinstance(
                    candidate.get("box"), list
                ):
                    face_attribute = candidate

            image_bytes: bytes | None
            try:
                image_bytes = await self._async_request_bytes(
                    "GET",
                    f"/api/events/{quote(event_id, safe='')}/snapshot-clean.webp",
                )
            except FrigateFaceError:
                # Frigate may have a thumbnail even when clean snapshots are off.
                image_bytes = None

            if face_attribute is not None and image_bytes is not None:
                box = face_attribute["box"]
                try:
                    detect_width, detect_height = await self._async_detect_size(
                        str(camera or self.camera_id)
                    )
                    image_bytes = await self._hass.async_add_executor_job(
                        _crop_face_webp,
                        image_bytes,
                        box,
                        detect_width,
                        detect_height,
                    )
                except (FrigateFaceError, OSError, ValueError, TypeError) as _exception:
                    # Keep the gallery useful if old event metadata lacks a crop box.
                    image_bytes = None

            if image_bytes is None:
                thumbnail = await self._async_request_bytes(
                    "GET",
                    f"/api/events/{quote(event_id, safe='')}/thumbnail.jpg",
                )
                image_bytes = await self._hass.async_add_executor_job(
                    _image_to_webp, thumbnail
                )
            data_url = "data:image/webp;base64," + base64.b64encode(image_bytes).decode(
                "ascii"
            )
        except (FrigateFaceError, OSError, ValueError, TypeError) as exception:
            LOGGER.debug(
                "Could not load a Frigate face thumbnail (%s)",
                type(exception).__name__,
            )
            data_url = None

        self._image_cache[event_id] = (
            time.monotonic()
            + (
                _IMAGE_CACHE_SECONDS
                if data_url is not None
                else _MISSING_IMAGE_CACHE_SECONDS
            ),
            data_url,
        )
        return data_url

    async def _async_detect_size(self, camera: str) -> tuple[int, int]:
        """Read Frigate's configured detection dimensions for exact face cropping."""
        if self._config_cache is None or time.monotonic() >= self._config_cache_until:
            result = await self._async_request_json("GET", "/api/config")
            self._config_cache = result if isinstance(result, dict) else {}
            self._config_cache_until = time.monotonic() + 300
        cameras = self._config_cache.get("cameras", {})
        camera_config = cameras.get(camera, {}) if isinstance(cameras, dict) else {}
        detect = (
            camera_config.get("detect", {}) if isinstance(camera_config, dict) else {}
        )
        width = detect.get("width") if isinstance(detect, dict) else None
        height = detect.get("height") if isinstance(detect, dict) else None
        if not isinstance(width, int) or not isinstance(height, int):
            raise FrigateFaceError("Frigate did not report face image dimensions")
        return width, height

    async def _async_restore(self) -> None:
        """Restore bounded face metadata from Home Assistant storage."""
        if self._store is None:
            return
        try:
            data = await self._store.async_load()
        except Exception as exception:  # noqa: BLE001
            LOGGER.debug(
                "Could not restore face gallery (%s)", type(exception).__name__
            )
            return
        if not isinstance(data, dict):
            return
        faces = data.get("faces")
        if not isinstance(faces, list):
            return
        for item in faces:
            if not isinstance(item, dict):
                continue
            event_id = item.get("event_id")
            if (
                not isinstance(event_id, str)
                or not event_id
                or item.get("camera") != self.camera_id
                or not isinstance(item.get("timestamp"), (int, float))
            ):
                continue
            person = item.get("name")
            score = item.get("score")
            self._faces[event_id] = {
                "event_id": event_id,
                "camera": self.camera_id,
                "name": person if isinstance(person, str) else None,
                "score": score if isinstance(score, (int, float)) else None,
                "timestamp": float(item["timestamp"]),
            }
        while len(self._faces) > _MAX_FACES:
            self._faces.popitem(last=False)

    async def _async_save(self) -> None:
        """Persist only bounded event metadata; image bytes remain in Frigate."""
        if self._store is None:
            return
        try:
            await self._store.async_save({"faces": list(self._faces.values())})
        except Exception as exception:  # noqa: BLE001
            LOGGER.debug(
                "Could not persist face gallery (%s)", type(exception).__name__
            )

    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            try:
                listener()
            except Exception as exception:  # noqa: BLE001
                LOGGER.debug(
                    "Face gallery listener failed (%s)", type(exception).__name__
                )

    async def _async_request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, object] | None = None,
    ) -> object:
        """Call one Frigate API endpoint, logging no body or authentication data."""
        body = await self._async_request_bytes(method, path, json_body=json_body)
        try:
            return json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exception:
            raise FrigateFaceError("Frigate returned invalid JSON") from exception

    async def _async_request_bytes(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, object] | None = None,
    ) -> bytes:
        """Send a Frigate request and retry once after an authentication refresh."""
        if self._username and self._password and not self._auth_checked:
            async with self._auth_lock:
                if not self._auth_checked:
                    await self._async_login()
        for attempt in range(2):
            cookie = self._cookie
            headers = {"Cookie": cookie} if cookie else {}
            try:
                async with self._session.request(
                    method,
                    f"{self._base_url}{path}",
                    json=json_body,
                    headers=headers,
                    timeout=ClientTimeout(total=20),
                ) as response:
                    payload = await response.read()
                    status = response.status
            except Exception as exception:
                raise FrigateFaceError("Could not reach the Frigate API") from exception
            if status == _HTTP_UNAUTHORIZED and attempt == 0:
                async with self._auth_lock:
                    if cookie == self._cookie:
                        await self._async_login(force=True)
                continue
            if status < _HTTP_SUCCESS or status >= _HTTP_REDIRECT:
                raise FrigateFaceError(f"Frigate API returned HTTP {status}")
            return payload
        raise FrigateFaceError("Frigate authentication failed")

    async def _async_login(self, *, force: bool = False) -> None:
        """Exchange configured Frigate credentials for its short-lived auth cookie."""
        if self._auth_checked and not force:
            return
        if not self._username or not self._password:
            self._auth_checked = True
            return
        try:
            async with self._session.post(
                f"{self._base_url}/api/login",
                json={"username": self._username, "password": self._password},
                timeout=ClientTimeout(total=20),
            ) as response:
                await response.read()
                status = response.status
                token = response.cookies.get("frigate_token")
        except Exception as exception:
            raise FrigateFaceError("Could not log in to Frigate") from exception
        if status < _HTTP_SUCCESS or status >= _HTTP_REDIRECT:
            raise FrigateFaceError(f"Frigate login returned HTTP {status}")
        if token is not None:
            self._cookie = f"frigate_token={token.value}"
        self._auth_checked = True


class FrigateFaceError(Exception):
    """A safe-to-display Frigate face API error."""


def _crop_face_webp(
    image_bytes: bytes,
    box: list[object],
    detect_width: int,
    detect_height: int,
) -> bytes:
    """Crop and resize one normalized Frigate face box to a compact square image."""
    from io import BytesIO

    from PIL import Image

    if len(box) < _FACE_BOX_COORDINATE_COUNT:
        raise ValueError("Frigate face box is incomplete")
    coordinates: list[float] = []
    for value in box[:_FACE_BOX_COORDINATE_COUNT]:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise TypeError("Frigate face box contains a non-numeric coordinate")
        coordinates.append(float(value))
    x, y, width, height = coordinates
    left = int(x * detect_width) + 2
    top = int(y * detect_height) + 2
    right = left + int(width * detect_width) - 4
    bottom = top + int(height * detect_height) - 4
    with Image.open(BytesIO(image_bytes)) as source:
        source.load()
        scale_x = source.width / detect_width
        scale_y = source.height / detect_height
        crop = source.crop(
            (
                max(0, int(left * scale_x)),
                max(0, int(top * scale_y)),
                min(source.width, int(right * scale_x)),
                min(source.height, int(bottom * scale_y)),
            )
        )
        if crop.width <= 0 or crop.height <= 0:
            raise ValueError("Frigate face box is outside the event snapshot")
        crop.thumbnail((_THUMBNAIL_EDGE, _THUMBNAIL_EDGE), Image.Resampling.LANCZOS)
        output = BytesIO()
        crop.save(output, format="WEBP", quality=_WEBP_QUALITY, method=_WEBP_METHOD)
        return output.getvalue()


def _image_to_webp(image_bytes: bytes) -> bytes:
    """Convert an older Frigate JPEG thumbnail to the gallery's WebP format."""
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(image_bytes)) as image:
        image.load()
        image.thumbnail((_THUMBNAIL_EDGE, _THUMBNAIL_EDGE), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="WEBP", quality=_WEBP_QUALITY, method=_WEBP_METHOD)
        return output.getvalue()


def async_register_gallery_view(hass: HomeAssistant) -> None:
    """Register the authenticated API used by the companion panel."""
    key = f"{DOMAIN}_frigate_gallery_view_registered"
    if hass.data.get(key):
        return

    class FrigateFaceGalleryView(HomeAssistantView):
        """Read recent face crops and apply a user-selected identity."""

        requires_auth = True
        name = f"{DOMAIN}:frigate_face_gallery"
        url = "/api/tuya_ipc_p2p/faces/{device_id}"

        async def get(self, request: Any, device_id: str) -> Any:
            manager = _manager_for_device(request.app["hass"], device_id)
            if manager is None:
                return self.json({"configured": False, "faces": [], "people": []})
            try:
                return self.json(await manager.async_gallery())
            except FrigateFaceError as exception:
                return self.json({"error": str(exception)}, status_code=502)

        async def post(self, request: Any, device_id: str) -> Any:
            manager = _manager_for_device(request.app["hass"], device_id)
            if manager is None:
                return self.json(
                    {"error": "Face recognition is not configured"}, status_code=404
                )
            try:
                body = await request.json()
            except ValueError as _exception:
                return self.json({"error": "Invalid JSON request"}, status_code=400)
            if not isinstance(body, dict):
                return self.json(
                    {"error": "Invalid face identification request"}, status_code=400
                )
            event_id = body.get("event_id")
            name = body.get("name")
            if not isinstance(event_id, str) or not isinstance(name, str):
                return self.json(
                    {"error": "Enter a person name for this face"}, status_code=400
                )
            try:
                await manager.async_identify_face(event_id, name)
            except FrigateFaceError as exception:
                return self.json({"error": str(exception)}, status_code=400)
            return self.json({"success": True})

    hass.http.register_view(FrigateFaceGalleryView())
    hass.data[key] = True


def _manager_for_device(
    hass: HomeAssistant, device_id: str
) -> FrigateFaceManager | None:
    """Find the configured face manager for one AOSU device."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        runtime = getattr(entry, "runtime_data", None)
        manager = getattr(runtime, "frigate_face_managers", {}).get(device_id)
        if manager is not None:
            return manager
    return None
