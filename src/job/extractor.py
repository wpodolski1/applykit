import unicodedata
from dataclasses import dataclass
from typing import Literal, TypedDict, cast
from uuid import uuid4

from playwright.sync_api import ElementHandle, Error, Frame, Page

from .browser import origin_or_none
from .schemas import FieldMetadata, Kind, Option

# Shared with execution for live revalidation. References, URLs and native option
# values in this descriptor are browser-local, never model or report metadata.
DESCRIBE = r"""
el => {
    const cap = (text, size = 240) => (text || '').trim().slice(0, size);
    const shown = node => !!node.getClientRects().length &&
        !node.closest('[hidden], [inert], [aria-hidden=true]') &&
        getComputedStyle(node).visibility === 'visible';
    const text = node => {
        if (!node) return '';
        const excluded = 'input,select,textarea,button,[role=combobox],[hidden],[aria-hidden=true]';
        if (!node.querySelector(excluded)) return node.innerText || '';
        const copy = node.cloneNode(true);
        copy.querySelectorAll(excluded).forEach(child => child.remove());
        return copy.textContent || '';
    };
    const nativeName = node => cap(Array.from(node.labels || [], text).join(' '));
    const name = node => {
        const refs = (node.getAttribute('aria-labelledby') || '').trim().split(/\s+/, 8);
        const labelled = refs.map(id => text(document.getElementById(id))).join(' ').trim();
        return cap(labelled || node.getAttribute('aria-label') ||
            nativeName(node) ||
            node.getAttribute('title'));
    };
    const form = el.form || el.closest('form');
    const group = el.closest('fieldset');
    const legend = cap(group?.querySelector(':scope > legend')?.innerText);
    const radio = el.type === 'radio' && el.tagName === 'INPUT';
    const radios = radio && el.name ? Array.from(form?.elements || document.querySelectorAll('input[type=radio]'))
        .filter(node => node.type === 'radio' && node.name === el.name && node.form === el.form) : [el];
    const role = el.getAttribute('role');
    const kind = role === 'combobox' ? 'combobox' : role ? 'unsupported' :
        el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'SELECT' ?
        (el.multiple ? 'multi-select' : 'select') : el.tagName === 'INPUT' ? el.type : 'unsupported';
    let widget = null;
    let options = kind === 'radio' ? radios : el.options || [];
    if (kind === 'combobox') {
        const id = (el.getAttribute('aria-controls') || '').trim();
        const list = id && !/\s/.test(id) ? document.getElementById(id) : null;
        const mode = el.tagName === 'BUTTON' && el.type === 'button' ? 'button' :
            el.tagName === 'INPUT' && ['text', 'search'].includes(el.type) &&
            el.getAttribute('aria-autocomplete') === 'list' ? 'search' : null;
        if (mode && list?.getAttribute('role') === 'listbox' &&
            document.querySelectorAll(`#${CSS.escape(id)}`).length === 1 &&
            Array.from(document.querySelectorAll('[role=combobox][aria-controls]'))
                .filter(node => node.getAttribute('aria-controls').trim() === id).length === 1 &&
            (!list.closest('form') || list.closest('form') === form) &&
            !list.closest('button,a[href],label,[contenteditable=true]')) {
            const multiple = list.getAttribute('aria-multiselectable') === 'true';
            const expanded = el.getAttribute('aria-expanded');
            if ((mode === 'button' || !multiple) && ['true', 'false'].includes(expanded)) {
                widget = {mode, listbox: id, multiple, open: expanded === 'true' && shown(list)};
                options = Array.from(list.querySelectorAll('[role=option]'))
                    .filter(node => node.closest('[role=listbox]') === list);
            }
        }
    }
    const alternates = form ? Array.from(document.querySelectorAll('button[formaction],input[formaction]'))
        .filter(node => node.form === form && ['submit', 'image'].includes(node.type))
        .slice(0, 41).map(node => node.formAction) : [];
    const description = (el.getAttribute('aria-describedby') || '').trim().split(/\s+/, 8)
        .map(id => document.getElementById(id)?.innerText || '').join(' ');
    return {
        connected: el.isConnected, primary: !radio || radios[0] === el,
        label: (radio ? legend : '') || name(el), context: cap(`${legend} ${description}`),
        nativeLabel: nativeName(el),
        name: el.getAttribute('name'), elementId: el.id, effectiveOrigin: self.origin,
        placeholder: cap(el.getAttribute('placeholder')),
        kind, required: radios.some(node => node.required) || el.getAttribute('aria-required') === 'true',
        disabled: el.matches(':disabled,[aria-disabled=true],[readonly]'), visible: shown(el),
        destination: form?.action || null, alternates, widget,
        options: Array.from(options).slice(0, 41).map(node => ({
            label: radio ? name(node) : widget ? cap(node.getAttribute('aria-label') || node.innerText) : cap(node.label),
            disabled: node.matches(':disabled,[aria-disabled=true]') || (radio && !shown(node)) ||
                (!!widget && (!node.id || document.querySelectorAll(`#${CSS.escape(node.id)}`).length !== 1 ||
                    !node.matches('div,li,span,button[type=button]') ||
                    !!node.closest('a[href],label,[contenteditable=true],button:not([type=button])') ||
                    !!node.querySelector('a,button,input,select,textarea,[contenteditable]') ||
                    !['true', 'false'].includes(node.getAttribute('aria-selected')))),
            value: widget ? node.id : node.value
        }))
    };
}
"""

CONTROLS = (
    "input:not([type=hidden i],[type=submit i],[type=button i],[type=reset i],[type=image i]),"
    "textarea, select, [role=combobox], [role=checkbox], [role=switch], "
    "[role=radio], [role=spinbutton], [contenteditable=true]"
)
MAX_FIELDS = 80
MAX_OPTIONS = 40
MAX_FRAMES = 8


class RawOption(TypedDict):
    label: str
    disabled: bool
    value: str


class Widget(TypedDict):
    mode: Literal["button", "search"]
    listbox: str
    multiple: bool
    open: bool


class Descriptor(TypedDict):
    connected: bool
    primary: bool
    label: str
    context: str
    nativeLabel: str
    name: str | None
    elementId: str
    effectiveOrigin: str
    placeholder: str
    kind: str
    required: bool
    disabled: bool
    visible: bool
    destination: str | None
    alternates: list[str]
    options: list[RawOption]
    widget: Widget | None


@dataclass(frozen=True)
class Field:
    metadata: FieldMetadata
    control: ElementHandle
    frame: Frame
    top_origin: str | None
    frame_origin: str | None
    descriptor: Descriptor

    @property
    def identity(self) -> tuple[Frame, str, Kind]:
        data = self.descriptor
        name = data["elementId"] or data["name"] or self.metadata.label
        return (self.frame, name, self.metadata.kind)


@dataclass(frozen=True)
class Snapshot:
    fields: tuple[Field, ...]
    limited: bool


def clean_text(value: str) -> str:
    return " ".join(
        "".join(
            " " if unicodedata.category(char).startswith("C") else char
            for char in value
        ).split()
    )[:160]


def describe(control: ElementHandle) -> Descriptor:
    return cast(Descriptor, control.evaluate(DESCRIBE))


def describe_options(field_id: str, data: Descriptor) -> tuple[Option, ...]:
    return tuple(
        Option(
            id=f"{field_id}:{i}",
            label=clean_text(option["label"]),
            disabled=option["disabled"],
        )
        for i, option in enumerate(data["options"][:MAX_OPTIONS])
    )


def _controls(page_or_frame: Frame) -> list[ElementHandle]:
    array = page_or_frame.evaluate_handle(
        "([selector, limit]) => Array.from(document.querySelectorAll(selector)).slice(0, limit)",
        [CONTROLS, MAX_FIELDS + 1],
    )
    try:
        return [
            element
            for prop in array.get_properties().values()
            if (element := prop.as_element())
        ]
    finally:
        array.dispose()


def extract(page: Page) -> Snapshot:
    prefix = uuid4().hex[:12]
    top = origin_or_none(page.url)
    fields: list[Field] = []
    limited = len(page.frames) > MAX_FRAMES
    for frame in page.frames[:MAX_FRAMES]:
        try:
            origin = origin_or_none(frame.url)
            controls = _controls(frame)
            limited |= len(controls) > MAX_FIELDS
            for control in controls[:MAX_FIELDS]:
                if len(fields) == MAX_FIELDS:
                    return Snapshot(tuple(fields), limited=True)
                data = describe(control)
                if not data["primary"] or not data["connected"] or not data["visible"]:
                    continue
                kind = (
                    Kind(data["kind"])
                    if data["kind"] in Kind._value2member_map_
                    else Kind.UNSUPPORTED
                )
                if len(data["options"]) > MAX_OPTIONS:
                    kind = Kind.UNSUPPORTED
                field_id = f"{prefix}:{len(fields) + 1}"
                options = describe_options(field_id, data)
                metadata = FieldMetadata(
                    id=field_id,
                    label=clean_text(data["label"]),
                    placeholder=clean_text(data["placeholder"]),
                    context=clean_text(data["context"]),
                    kind=kind,
                    required=data["required"],
                    options=options,
                )
                fields.append(Field(metadata, control, frame, top, origin, data))
        except Error:
            # Frames may disappear or navigate while metadata is being read.
            limited = True
    return Snapshot(tuple(fields), limited)
