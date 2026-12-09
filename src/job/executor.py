import mimetypes
from pathlib import Path

from playwright.sync_api import Error, FilePayload, Page

from .browser import origin_or_none
from .config import ConfigError, LoadedProfile
from .extractor import describe
from .schemas import Status
from .validator import Action, Operation, Rejected, required_origins

RADIOS = """el => el.name ? Array.from(el.form?.elements || document.querySelectorAll('input[type=radio]'))
    .filter(node => node.type === 'radio' && node.name === el.name && node.form === el.form) : [el]"""
ACTION_TIMEOUT_MS = 1_500


def ensure_current(page: Page, action: Action, approved: set[str]) -> None:
    field = action.field
    if not required_origins(field) <= approved:
        raise Rejected("An origin is not authorized", Status.REVIEW)
    frame = field.control.owner_frame()
    if (
        frame is None
        or origin_or_none(page.url) != field.top_origin
        or origin_or_none(frame.url) != field.frame_origin
        or describe(field.control) != field.descriptor
    ):
        raise Rejected(
            "Field, options, or destination changed after inspection", Status.REVIEW
        )


def execute(
    page: Page, action: Action, profile: LoadedProfile, approved: set[str]
) -> tuple[Status, str]:
    field, operation, value = action.field, action.operation, action.value
    el = field.control
    try:
        if operation == Operation.UPLOAD and isinstance(value, Path):
            if profile.cv_for_upload() != value:
                raise Rejected("The approved CV target changed after validation")
            buffer = value.read_bytes()
            payload: FilePayload = {
                "name": value.name,
                "mimeType": mimetypes.guess_type(value.name)[0]
                or "application/octet-stream",
                "buffer": buffer,
            }
            ensure_current(page, action, approved)
            el.set_input_files(payload, timeout=ACTION_TIMEOUT_MS)
            verified = el.evaluate(
                "el => [...el.files].map(file => [file.name, file.size])"
            ) == [[value.name, len(buffer)]]
        elif operation == Operation.FILL and isinstance(value, str):
            ensure_current(page, action, approved)
            el.fill(value, timeout=ACTION_TIMEOUT_MS)
            verified = el.input_value(timeout=ACTION_TIMEOUT_MS) == value
        elif operation == Operation.SELECT and isinstance(value, tuple):
            ensure_current(page, action, approved)
            el.select_option(index=list(value), timeout=ACTION_TIMEOUT_MS)
            verified = el.evaluate(
                "el => [...el.selectedOptions].map(option => option.index)"
            ) == list(value)
        elif operation == Operation.CHECK and isinstance(value, bool):
            ensure_current(page, action, approved)
            el.set_checked(value, timeout=ACTION_TIMEOUT_MS)
            verified = el.is_checked() == value
        elif (
            operation == Operation.CHECK
            and isinstance(value, tuple)
            and len(value) == 1
        ):
            ensure_current(page, action, approved)
            radio = el.evaluate_handle(
                f"(el, index) => ({RADIOS})(el)[index]", value[0]
            )
            try:
                option = radio.as_element()
                if option is None:
                    raise Rejected("Radio option is no longer available", Status.REVIEW)
                option.check(timeout=ACTION_TIMEOUT_MS)
                verified = (
                    el.evaluate(f"el => ({RADIOS})(el).findIndex(node => node.checked)")
                    == value[0]
                )
            finally:
                radio.dispose()
        else:
            raise Rejected("Incompatible local operation")
    except Rejected as error:
        return error.status, str(error)
    except (OSError, ConfigError):
        return Status.FAILED, "Approved CV is no longer readable or valid"
    except Error:
        return Status.UNVERIFIED, "Browser operation or read-back failed"
    return (
        (Status.VERIFIED, "")
        if verified
        else (Status.UNVERIFIED, "Read-back differs from the intended value")
    )
