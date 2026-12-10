import mimetypes
from dataclasses import replace
from pathlib import Path

from playwright.sync_api import Error, FilePayload, Page

from .browser import (
    NavigationGuard,
    frame_visible,
    has_application_barrier,
    origin_or_none,
)
from .config import ConfigError, LoadedProfile
from .extractor import MAX_OPTIONS, Descriptor, describe, describe_options
from .mapper import normalized
from .schemas import Status
from .validator import (
    Action,
    Operation,
    Rejected,
    WidgetSelection,
    choice_indices,
    eligibility,
    required_origins,
)

RADIOS = """el => el.name ? Array.from(el.form?.elements || document.querySelectorAll('input[type=radio]'))
    .filter(node => node.type === 'radio' && node.name === el.name && node.form === el.form) : [el]"""
ACTION_TIMEOUT_MS = 1_500


def _read_current(
    page: Page, action: Action, approved: set[str], navigation: NavigationGuard
) -> Descriptor:
    if navigation.blocked or has_application_barrier(page):
        raise Rejected(
            "Blocked navigation or browser challenge requires review", Status.REVIEW
        )
    field = action.field
    if not required_origins(field) <= approved:
        raise Rejected("An origin is not authorized", Status.REVIEW)
    frame = field.control.owner_frame()
    if (
        frame is None
        or origin_or_none(page.url) != field.top_origin
        or origin_or_none(frame.url) != field.frame_origin
        or frame != field.frame
        or not frame_visible(frame)
    ):
        raise Rejected(
            "Field, options, or destination changed after inspection", Status.REVIEW
        )
    live = describe(field.control)
    if not live["connected"] or navigation.blocked:
        raise Rejected("Field is no longer available for writing", Status.REVIEW)
    return live


def _ensure_current(
    page: Page, action: Action, approved: set[str], navigation: NavigationGuard
) -> None:
    if _read_current(page, action, approved, navigation) != action.field.descriptor:
        raise Rejected(
            "Field, options, or destination changed after inspection", Status.REVIEW
        )


POPUP_READY = """([el, id]) => {
    if (el.getAttribute('aria-controls')?.trim() !== id) return true;
    const list = el.ownerDocument.getElementById(id);
    return el.getAttribute('aria-expanded') === 'true' && list?.getClientRects().length &&
        !!list.querySelector('[role=option]');
}"""
SELECTED = """(el, id) => {
    const list = el.ownerDocument.getElementById(id);
    return Array.from(list?.querySelectorAll('[role=option][aria-selected=true]') || [])
        .filter(option => option.closest('[role=listbox]') === list).map(option => option.id);
}"""
OPTION_ELEMENT = """(el, [listId, optionId]) => {
    const list = el.ownerDocument.getElementById(listId);
    const option = el.ownerDocument.getElementById(optionId);
    if (el.getAttribute('aria-controls')?.trim() !== listId || !option ||
        option.closest('[role=listbox]') !== list || option.getAttribute('role') !== 'option') return null;
    return option;
}"""


def _execute_combobox(
    page: Page,
    action: Action,
    selection: WidgetSelection,
    approved: set[str],
    navigation: NavigationGuard,
) -> bool:
    field = action.field
    el = field.control
    original = field.descriptor
    initial = original["widget"]
    if initial is None:
        raise Rejected("Combobox binding is not available", Status.REVIEW)
    listbox = initial["listbox"]

    def current_widget() -> Descriptor:
        live = _read_current(page, action, approved, navigation)
        widget = live["widget"]
        if (
            widget is None
            or {**widget, "open": initial["open"]} != initial
            or {**live, "widget": initial, "options": original["options"]} != original
            or len(live["options"]) > MAX_OPTIONS
        ):
            raise Rejected("Combobox binding or destination changed", Status.REVIEW)
        eligibility(replace(field, descriptor=live))
        return live

    _ensure_current(page, action, approved, navigation)
    if initial["mode"] == "search":
        if not isinstance(selection.value, str):
            raise Rejected("Autocomplete requires one local search value")
        el.fill(selection.value, timeout=ACTION_TIMEOUT_MS)
    elif not initial["open"]:
        # Validated HTML button[type=button] controlling exactly this listbox.
        el.press("Space", timeout=ACTION_TIMEOUT_MS)
    field.frame.wait_for_function(
        POPUP_READY, arg=[el, listbox], timeout=ACTION_TIMEOUT_MS
    ).dispose()
    live = current_widget()
    if selection.indices is None:
        meta = field.metadata.model_copy(
            update={"options": describe_options(field.metadata.id, live)}
        )
        indices = choice_indices(
            replace(field, metadata=meta, descriptor=live), selection.value, ()
        )
    else:
        indices = selection.indices
        if live["options"] != original["options"]:
            raise Rejected("Dropdown options changed after inspection", Status.REVIEW)
    options = live["options"]
    ids = {options[index]["value"] for index in indices}
    selected = set(el.evaluate(SELECTED, listbox))
    if initial["multiple"] and selected - ids:
        raise Rejected(
            "Combobox already has other selections; review manually", Status.REVIEW
        )
    for index in indices:
        option_id = options[index]["value"]
        if option_id in selected and initial["mode"] != "search":
            continue
        live = current_widget()
        if (
            not live["widget"]
            or not live["widget"]["open"]
            or live["options"] != options
        ):
            raise Rejected("Combobox options changed during selection", Status.REVIEW)
        handle = el.evaluate_handle(OPTION_ELEMENT, [listbox, option_id])
        try:
            option = handle.as_element()
            if option is None or not option.is_visible():
                raise Rejected("Approved option is no longer visible", Status.REVIEW)
            option.click(timeout=ACTION_TIMEOUT_MS)
        finally:
            handle.dispose()

    current_widget()
    if set(el.evaluate(SELECTED, listbox)) != ids:
        return False
    if initial["mode"] == "search":
        return normalized(el.input_value()) == normalized(options[indices[0]]["label"])
    return True


def execute(
    page: Page,
    action: Action,
    profile: LoadedProfile,
    approved: set[str],
    navigation: NavigationGuard | None = None,
) -> tuple[Status, str]:
    field, operation, value = action.field, action.operation, action.value
    el = field.control
    navigation = navigation if navigation is not None else NavigationGuard()
    try:
        if operation == Operation.COMBOBOX and isinstance(value, WidgetSelection):
            verified = _execute_combobox(page, action, value, approved, navigation)
        elif operation == Operation.UPLOAD and isinstance(value, Path):
            if profile.cv_for_upload() != value:
                raise Rejected("The approved CV target changed after validation")
            buffer = value.read_bytes()
            payload: FilePayload = {
                "name": value.name,
                "mimeType": mimetypes.guess_type(value.name)[0]
                or "application/octet-stream",
                "buffer": buffer,
            }
            _ensure_current(page, action, approved, navigation)
            el.set_input_files(payload, timeout=ACTION_TIMEOUT_MS)
            verified = el.evaluate(
                "el => [...el.files].map(file => [file.name, file.size])"
            ) == [[value.name, len(buffer)]]
        elif operation == Operation.FILL and isinstance(value, str):
            _ensure_current(page, action, approved, navigation)
            el.fill(value, timeout=ACTION_TIMEOUT_MS)
            verified = el.input_value(timeout=ACTION_TIMEOUT_MS) == value
        elif operation == Operation.SELECT and isinstance(value, tuple):
            _ensure_current(page, action, approved, navigation)
            el.select_option(index=list(value), timeout=ACTION_TIMEOUT_MS)
            verified = el.evaluate(
                "el => [...el.selectedOptions].map(option => option.index)"
            ) == list(value)
        elif operation == Operation.CHECK and isinstance(value, bool):
            _ensure_current(page, action, approved, navigation)
            el.set_checked(value, timeout=ACTION_TIMEOUT_MS)
            verified = el.is_checked() == value
        elif (
            operation == Operation.CHECK
            and isinstance(value, tuple)
            and len(value) == 1
        ):
            _ensure_current(page, action, approved, navigation)
            radio = el.evaluate_handle(
                f"(el, index) => ({RADIOS})(el)[index]", value[0]
            )
            try:
                option = radio.as_element()
                if option is None:
                    raise Rejected("Radio option is no longer available", Status.REVIEW)
                if option.is_visible():
                    option.check(timeout=ACTION_TIMEOUT_MS)
                elif field.descriptor["styledRadio"]:
                    label_handle = option.evaluate_handle(
                        """node => {
                            const labels = Array.from(node.labels || []);
                            if (labels.length !== 1) return null;
                            const lbl = labels[0];
                            if (lbl.control !== node ||
                                lbl.closest('a[href],button,[contenteditable=true]') ||
                                lbl.querySelector('a,button,select,textarea,[contenteditable]')) return null;
                            return lbl;
                        }"""
                    )
                    try:
                        label_el = label_handle.as_element()
                        if label_el is None or not label_el.is_visible():
                            raise Rejected(
                                "Radio option label is no longer visible", Status.REVIEW
                            )
                        label_el.click(timeout=ACTION_TIMEOUT_MS)
                    finally:
                        label_handle.dispose()
                else:
                    raise Rejected("Radio option is not visible", Status.REVIEW)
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
